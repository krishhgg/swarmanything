#!/usr/bin/env python3
"""Time git and python3 with and without swarmanything, inside the Codex sandbox.

    cargo build --release
    python3 bench/commands.py --count 4 --trials 7

Both sides run in temporary repositories with their own Zsh startup files. Every result
is checked. No model is called, and your own startup files are left alone.
"""
import argparse
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import select
import statistics
import subprocess as sp
import sys
import tempfile
import time

TOOL = Path(__file__).resolve().parents[1] / "target/release/swarmanything"
COMMANDS = ["git status --short", "python3 -B check.py", "git diff"]
LAUNCHER = re.compile(
    rb"^(git|python3): warning: confstr\(\) failed with code 5: couldn't get path of DARWIN_USER_TEMP_DIR; using /tmp instead\n"
    rb"\1: error: couldn't create cache file '/tmp/xcrun_db-[\w-]+' \(errno=Operation not permitted\)\n",
    re.MULTILINE)
# On some Macs the xcodebuild that the launcher starts also prints these two lines.
XCODEBUILD = re.compile(
    rb"^\d{4}-\d\d-\d\d [\d:.]+ xcodebuild\[\d+:\d+\] "
    rb"(?: DVTFilePathFSEvents: Failed to start fs event stream\."
    rb"|\[MT\] DVTDeveloperPaths: Failed to get length of DARWIN_USER_CACHE_DIR from confstr\(3\), .*)\n",
    re.MULTILINE)


def without_lookup_noise(stderr):
    """Drop what Apple's launcher prints about its own lookup. Keep everything from the tool."""
    return XCODEBUILD.sub(b"", LAUNCHER.sub(b"", stderr))


libc = ctypes.CDLL(None, use_errno=True)


def sysctl(name):
    value, size = ctypes.c_uint64(0), ctypes.c_size_t(8)
    if libc.sysctlbyname(name.encode(), ctypes.byref(value), ctypes.byref(size), None, 0):
        raise OSError(ctypes.get_errno(), f"sysctl {name}")
    return value.value


def memory_critical():
    return sysctl("kern.memorystatus_vm_pressure_level") >= 4


def check_headroom(count):
    """Refuse to start without spare memory and process slots."""
    if memory_critical():
        raise RuntimeError("memory pressure is critical")
    limit = min(resource.getrlimit(resource.RLIMIT_NPROC)[0], sysctl("kern.maxprocperuid"))
    used = len(sp.check_output(["/bin/ps", "-U", str(os.getuid()), "-o", "pid="]).splitlines())
    if used + count + 256 > limit:
        raise RuntimeError(f"the process limit {limit} is too close, {used} in use")


def lock_bench():
    """One measurement at a time. The installer takes the same lock for its own checks."""
    lock = (Path(tempfile.gettempdir()) / "swarmanything-bench.lock").open("w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return lock


def setup_shells(base, env, login):
    for variant in ("stock", "enabled"):
        (base / variant).mkdir(mode=0o700)
        # A no-op EXIT trap keeps zsh around to collect child CPU on Darwin.
        (base / variant / ".zshenv").write_text(
            "trap : EXIT\nprintf .\nIFS= read -r barrier || :\n")
        if login:
            (base / variant / ".zprofile").write_text('eval "$(/opt/homebrew/bin/brew shellenv)"\n')
    sp.run([TOOL, "install"], check=True, env=dict(env, ZDOTDIR=str(base / "enabled")),
           stdout=sp.DEVNULL)


def prepare_repos(base, count, env):
    for i in range(count):
        repo = base / str(i)
        repo.mkdir()
        (repo / "check.py").write_text(
            "from hashlib import sha256\nfrom pathlib import Path\n"
            "print(sha256(Path('value').read_bytes()).hexdigest())\n")
        (repo / "value").write_text(f"before {i}\n")

        def git(*args):
            return sp.check_output(["git", "-c", "core.hooksPath=/dev/null", "-c",
                                    "user.name=Test", "-c", "user.email=test@example.invalid",
                                    *args], cwd=repo, env=env, timeout=20)
        git("init", "--template=", "-q")
        git("add", ".")
        git("commit", "-qm", "Fixture")
        data = os.urandom(16).hex().encode() + b"\n"
        (repo / "value").write_bytes(data)
        expected = [b" M value\n", hashlib.sha256(data).hexdigest().encode() + b"\n", git("diff")]
        if b"+" + data not in expected[2]:
            raise RuntimeError("missing test diff")
        for j, output in enumerate(expected):
            (base / f"expected-{i}-{j}").write_bytes(output)


def cpu():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def batch(base, command, variant, expected, login):
    env = dict(os.environ, ZDOTDIR=str(base / variant))
    processes = []
    errors = 0
    read_fd, release_fd = os.pipe()
    start_cpu, start = cpu(), time.perf_counter()
    try:
        for i in range(len(expected)):
            processes.append(sp.Popen(["/bin/zsh", "-lc" if login else "-c", command], cwd=base / str(i), env=env,
                                      stdin=read_fd, stdout=sp.PIPE, stderr=sp.PIPE))
        for p in processes:
            if not select.select([p.stdout], [], [], 10)[0] or p.stdout.read(1) != b".":
                raise RuntimeError("a worker did not reach the start barrier")
        if any(p.poll() is not None for p in processes):
            raise RuntimeError("a worker exited before release")
        release = time.perf_counter()
        os.close(release_fd)
        release_fd = None
        replies = [p.communicate(timeout=90) for p in processes]
        end, used = time.perf_counter(), cpu() - start_cpu
        for proc, (out, err), want in zip(processes, replies, expected):
            other, count = without_lookup_noise(err), len(LAUNCHER.findall(err))
            if proc.returncode != 0 or other or out != want:
                raise RuntimeError(f"{variant} {command} failed validation, exit {proc.returncode}, "
                                   f"{len(other)} unexpected stderr bytes, stdout match {out == want}")
            errors += count
        return dict(variant=variant, command=command, wall_ms=round((end - start) * 1000, 3),
                    released_ms=round((end - release) * 1000, 3),
                    cpu_ms=round(used * 1000, 3),
                    launcher_errors=errors, correct=len(expected))
    finally:
        for p in processes:
            if p.poll() is None:
                p.kill()
                p.wait()
        os.close(read_fd)
        if release_fd is not None:
            os.close(release_fd)


def measure(base, args):
    rows = []
    groups = [(0, 2)] if args.chain else [(j,) for j in range(len(COMMANDS))]
    commands = []
    for group in groups:
        cmd = " && ".join(COMMANDS[j] for j in group)
        commands.append(cmd)
        expected = [b"".join((base / f"expected-{i}-{j}").read_bytes() for j in group)
                    for i in range(args.count)]
        for trial in range(args.trials):
            order = ["stock", "enabled"]
            if trial % 2:
                order.reverse()
            for side in order:
                rows.append(dict(pair=trial, **batch(base, cmd, side, expected, args.login)))
    summary = []
    for cmd in commands:
        for side in ["stock", "enabled"]:
            samples = [r for r in rows if r["command"] == cmd and r["variant"] == side]
            times = {}
            for field in ["wall_ms", "released_ms", "cpu_ms"]:
                values = [r[field] for r in samples]
                times[field] = dict(median=statistics.median(values), minimum=min(values), maximum=max(values))
            summary.append(dict(command=cmd, variant=side, correct=sum(r["correct"] for r in samples),
                                launcher_errors=sum(r["launcher_errors"] for r in samples), **times))
    return dict(summary=summary, runs=rows)


def with_waiters(args):
    # Sleepers wait on one pipe. Its last writer closes even if the parent exits abruptly.
    read_fd, write_fd = os.pipe()
    waiters = []
    try:
        for _ in range(args.waiters):
            waiters.append(sp.Popen(["/bin/cat"], stdin=read_fd, stdout=sp.DEVNULL))
        report = measure(args.inside, args)
        if any(p.poll() is not None for p in waiters):
            raise RuntimeError("a waiter exited early")
        return report
    finally:
        os.close(write_fd)
        os.close(read_fd)
        exits = [p.wait(timeout=10) for p in waiters]
        if any(exits):
            raise RuntimeError("a waiter failed")


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--count", type=int, default=4, help="concurrent local commands, 1 to 100")
    parser.add_argument("--waiters", type=int, default=0, help="additional blocked processes")
    parser.add_argument("--trials", type=int, choices=range(1, 21), default=5)
    parser.add_argument("--profile", choices=["read-only", "workspace"], default="read-only")
    parser.add_argument("--login", action="store_true", help="use login shells with Homebrew shellenv")
    parser.add_argument("--chain", action="store_true", help="run Git status and diff together with &&")
    parser.add_argument("--inside", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not 1 <= args.count <= 100 or not 0 <= args.waiters <= 1000 - args.count:
        parser.error("use 1 to 100 active workers and 1000 processes or fewer in total")
    if args.inside:
        print(json.dumps(with_waiters(args)))
        return
    with tempfile.TemporaryDirectory(prefix="sa-bench-") as tmp:
        check_headroom(3 * args.count + args.waiters + 4)
        base = Path(tmp).resolve()
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", LC_ALL="C")
        if args.login:
            env.update(SHELL="/bin/zsh", SWARMANYTHING_AGENT="1")
        setup_shells(base, env, args.login)
        lock = lock_bench()
        prepare_repos(base, args.count, env)
        command = ["codex", "sandbox", "-P", ":" + args.profile, "--", sys.executable, "-B",
                   str(Path(__file__).resolve()), "--inside", str(base), "--count", str(args.count),
                   "--trials", str(args.trials), "--waiters", str(args.waiters)]
        if args.login:
            command.append("--login")
        if args.chain:
            command.append("--chain")
        report = json.loads(sp.check_output(command, cwd=base, env=env,
                                            timeout=max(240, args.trials * (args.count + 20))))
        profile = json.loads((base / "enabled/.swarmanything/profile.json").read_bytes())
        report.update(login=args.login, brew=profile.get("login", {}).get("eligible", False))
        report.update(writable_chains=profile.get("chains", {}).get("eligible", False))
        report.update(profile=args.profile, workers=args.count, waiters=args.waiters, trials=args.trials,
                      sha256=hashlib.sha256(TOOL.read_bytes()).hexdigest(),
                      codex=sp.check_output(["codex", "--version"], text=True).strip())
        print(json.dumps(report, indent=2))
        lock.close()


if __name__ == "__main__":
    main()
