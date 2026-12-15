#!/usr/bin/env python3
"""Sample the memory and process count of many git status commands at once.

    cargo build --release
    python3 bench/memory.py --count 32 --trials 5

It only samples processes that descend from the probe. Sampling can miss brief peaks and
uses CPU itself, so take timings from commands.py instead.
"""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import subprocess as sp
import sys
import tempfile
import time

import commands as bench


def tick():
    """Seconds per unit of Mach time."""
    ratio = (ctypes.c_uint32 * 2)()
    bench.libc.mach_timebase_info(ratio)
    return ratio[0] / ratio[1] / 1e9


class Tree:
    def __init__(self):
        self.peak = self.processes = self.builds = self.samples = 0
        self.max_build_bytes = 0
        self.builders = {}

    def sample(self, root, include_root=True):
        stack, seen = [root], set()
        children = (ctypes.c_int * 256)()
        raw = (ctypes.c_uint64 * 128)()
        path = ctypes.create_string_buffer(4096)
        total = builds = build_bytes = count = 0
        while stack:
            pid = stack.pop()
            if pid <= 1 or pid in seen:
                continue
            seen.add(pid)
            n = bench.libc.proc_listchildpids(pid, children, ctypes.sizeof(children))
            if n >= len(children):
                raise RuntimeError("process sample exceeds child buffer")
            if n > 0:
                stack.extend(children[:n])
            if pid == root and not include_root:
                continue
            if bench.libc.proc_pid_rusage(pid, 6, raw):
                continue  # A sampled process can exit between the two calls.
            # sys/resource.h rusage_info_v6, ri_phys_footprint and ri_proc_start_abstime.
            total += raw[9]
            count += 1
            if bench.libc.proc_pidpath(pid, path, len(path)) and path.value.endswith(b"/xcodebuild"):
                builds += 1
                build_bytes += raw[9]
                # Last sample before exit is a lower bound, per PID and start time.
                self.builders[pid, raw[10]] = (raw[2] + raw[3], raw[42])
        self.samples += 1
        self.peak = max(total, self.peak)
        self.processes = max(count, self.processes)
        self.builds = max(builds, self.builds)
        self.max_build_bytes = max(build_bytes, self.max_build_bytes)

    def report(self):
        return dict(samples=self.samples, peak_processes=self.processes,
                    peak_footprint_mib=round(self.peak / 2**20, 2),
                    xcodebuild_seen=len(self.builders), peak_xcodebuild=self.builds,
                    xcodebuild_sampled_cpu_s=round(sum(t for t, _ in self.builders.values()) * tick(), 4),
                    xcodebuild_sampled_energy_j=round(sum(e for _, e in self.builders.values()) / 1e9, 4),
                    peak_xcodebuild_mib=round(self.max_build_bytes / 2**20, 2))


def inside(base, variant, count):
    expected = [(base / f"expected-{i}-0").read_bytes() for i in range(count)]
    print(os.getpid(), flush=True)
    if input() != "start":
        raise RuntimeError("no start signal")
    print(json.dumps(bench.batch(base, bench.COMMANDS[0], variant, expected, False)), flush=True)


def observe(base, env, variant, count):
    tree = Tree()
    bench.check_headroom(5 * count + 8)
    with sp.Popen(["codex", "sandbox", "-P", ":read-only", "--", sys.executable, "-B",
                   str(Path(__file__).resolve()), "--inside", str(base), variant,
                   "--count", str(count)], cwd=base, env=env, stdin=sp.PIPE,
                  stdout=sp.PIPE, start_new_session=True) as p:
        try:
            if not select.select([p.stdout], [], [], 20)[0]:
                raise TimeoutError("sandbox not ready")
            root = int(p.stdout.readline())
            p.stdin.write(b"start\n")
            p.stdin.flush()
            deadline = time.monotonic() + 90
            while not select.select([p.stdout], [], [], .005)[0]:
                if time.monotonic() > deadline or bench.memory_critical():
                    raise RuntimeError("time or memory limit")
                tree.sample(root, include_root=False)
            row = json.loads(p.stdout.readline())
            if p.wait(timeout=10) or row["correct"] != count:
                raise RuntimeError("incomplete work")
        finally:
            if p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
    return dict(variant=variant, correct=row["correct"], launcher_errors=row["launcher_errors"],
                **tree.report())


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--count", type=int, default=16)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--inside", nargs=2, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not 1 <= args.count <= 100 or not 1 <= args.trials <= 10:
        parser.error("use 1 to 100 workers and 1 to 10 trials")
    if args.inside:
        inside(Path(args.inside[0]), args.inside[1], args.count)
        return
    with tempfile.TemporaryDirectory(prefix="sa-memory-") as tmp:
        base = Path(tmp).resolve()
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", LC_ALL="C")
        bench.setup_shells(base, env, False)
        lock = bench.lock_bench()
        bench.prepare_repos(base, args.count, env)
        runs = []
        for i in range(args.trials):
            order = ("stock", "enabled") if i % 2 == 0 else ("enabled", "stock")
            for variant in order:
                runs.append(dict(pair=i, **observe(base, env, variant, args.count)))
        print(json.dumps(dict(workers=args.count, trials=args.trials, runs=runs,
                              sha256=hashlib.sha256(bench.TOOL.read_bytes()).hexdigest(),
                              codex=sp.check_output(["codex", "--version"], text=True).strip()), indent=2))
        lock.close()


if __name__ == "__main__":
    main()
