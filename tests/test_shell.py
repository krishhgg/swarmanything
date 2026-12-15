"""End-to-end checks of the release build in temporary startup folders. No model calls.

Needs the Codex CLI for its sandbox. Run `cargo build --release` first.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bench"))
from commands import LAUNCHER, TOOL, lock_bench, without_lookup_noise


def lookups(result):
    return without_lookup_noise(result.stderr), len(LAUNCHER.findall(result.stderr))


class Tools(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="sa zsh ' ")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.data = self.base / ".swarmanything"
        self.rc = self.base / ".zshenv"
        self.login = self.base / ".zlogin"
        self.env = dict(os.environ, ZDOTDIR=str(self.base), PATH="/usr/bin:/bin:/usr/sbin:/sbin",
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", LC_ALL="C")
        for key in ("SWARMANYTHING_DISABLE", "DEVELOPER_DIR", "TOOLCHAINS", "SDKROOT", "MANPATH",
                    "VIRTUAL_ENV", "PYTHONEXECUTABLE", "CPATH", "LIBRARY_PATH", "GIT_EXEC_PATH"):
            self.env.pop(key, None)

    def setup_tool(self, action="install", ok=True):
        r = sp.run([TOOL, action], env=self.env, cwd=self.base,
                   capture_output=True, timeout=15)
        self.assertEqual(r.returncode == 0, ok, r.stderr)
        return r.stdout

    def shell(self, script, profile="read-only", flags="-c", **overrides):
        args = ["/bin/zsh", flags, script]
        env = dict(self.env, **overrides)
        if profile:
            # Each sandbox prepends a different temp folder. Give the shells the same PATH.
            args = [shutil.which("codex"), "sandbox", "-P", ":" + profile, "--",
                    "/usr/bin/env", "PATH=" + env["PATH"]] + args
        return sp.run(args, cwd=self.base, env=env, capture_output=True,
                      input=b"one\0two\n", timeout=30)

    def test_roundtrip(self):
        original = b"# no final newline"
        self.rc.write_bytes(original)
        self.rc.chmod(0o640)
        self.setup_tool()
        self.setup_tool("status")
        self.setup_tool(ok=False)
        self.assertEqual(self.rc.read_bytes().count(b">>> swarmanything"), 1)
        self.assertEqual(self.rc.stat().st_mode & 0o777, 0o640)
        self.rc.write_bytes(self.rc.read_bytes() + b"\n# a later edit\n")
        self.setup_tool("uninstall")
        self.setup_tool("uninstall")
        self.assertEqual(self.rc.read_bytes(), original + b"\n# a later edit\n")
        self.assertEqual(self.rc.stat().st_mode & 0o777, 0o640)
        self.assertFalse(self.login.exists())
        self.assertFalse(self.data.exists())

    def test_only_one_installer_owns_the_hooks(self):
        jobs = [sp.Popen([TOOL, "install"], cwd=self.base, env=self.env,
                         stdout=sp.DEVNULL, stderr=sp.DEVNULL) for _ in range(4)]
        self.assertEqual(sorted(job.wait(timeout=15) for job in jobs), [0, 1, 1, 1])
        self.setup_tool("status")
        self.setup_tool("uninstall")
        self.assertEqual(list(self.base.iterdir()), [])

    def test_busy_meter_retains_stock_writable_and_login_commands(self):
        profile = self.base / ".zprofile"
        original = b'eval "$(/opt/homebrew/bin/brew shellenv)"\n'
        profile.write_bytes(original)
        with lock_bench():
            self.setup_tool()
        self.assertIn(b"Writable Git chains: false", self.setup_tool("status"))
        self.assertEqual(profile.read_bytes(), original)
        self.assertNotIn(" && git ", self.rc.read_text())
        command = "git rev-parse --local-env-vars && git rev-parse --local-env-vars"
        stock = self.shell(command, "workspace", SWARMANYTHING_DISABLE="1")
        fast = self.shell(command, "workspace")
        self.assertEqual((fast.returncode, fast.stdout, fast.stderr),
                         (stock.returncode, stock.stdout, stock.stderr))
        # Restricted shells still avoid the failing cache write.
        restricted = self.shell(command)
        self.assertEqual((restricted.returncode, restricted.stdout, restricted.stderr), (0, stock.stdout, b""))
        self.setup_tool("uninstall")
        self.assertEqual(profile.read_bytes(), original)

    def test_preexisting_empty_file_and_later_edits(self):
        self.login.touch()
        self.setup_tool()
        self.rc.write_bytes(self.rc.read_bytes() + b"# Keep me\n")
        self.setup_tool("uninstall")
        self.assertEqual(self.login.read_bytes(), b"")
        self.assertEqual(self.rc.read_bytes(), b"# Keep me\n")

    def test_install_cannot_grow_a_startup_file_beyond_the_undo_limit(self):
        original = b"#" + b"x" * (1024 * 1024 - 2) + b"\n"
        self.login.write_bytes(original)
        self.setup_tool(ok=False)
        self.assertEqual(self.login.read_bytes(), original)
        self.assertFalse(self.rc.exists())
        self.assertFalse(self.data.exists())

    def test_startup_metadata_and_parse_failure(self):
        original = b"# keep attributes\n"
        self.rc.write_bytes(original)
        attr = "local.swarmanything.probe"
        sp.run(["/usr/bin/xattr", "-w", attr, "kept", self.rc], check=True)
        self.login.write_bytes(b"if true; then\n")
        self.setup_tool(ok=False)
        self.assertEqual(self.rc.read_bytes(), original)
        self.assertEqual(self.login.read_bytes(), b"if true; then\n")
        self.assertFalse(self.data.exists())
        self.login.unlink()
        for action in ["install", "uninstall"]:
            self.setup_tool(action)
            self.assertEqual(sp.check_output(["/usr/bin/xattr", "-p", attr, self.rc]), b"kept\n")
        self.assertEqual(self.rc.read_bytes(), original)

    def test_unrecognized_login_profile_is_untouched(self):
        profile = self.base / ".zprofile"
        script = b'if false; then\neval "$(/opt/homebrew/bin/brew shellenv)"\nfi\n'
        profile.write_bytes(script)
        self.setup_tool()
        self.assertEqual(profile.read_bytes(), script)
        self.setup_tool("uninstall")
        self.assertEqual(profile.read_bytes(), script)

    @unittest.skipUnless(Path("/opt/homebrew/bin/brew").is_file(), "Apple Silicon Homebrew")
    def test_login_equivalence_and_fallback(self):
        profile = self.base / ".zprofile"
        script = ('export PATH="$HOME/.local/bin:$PATH"\n'
                  'eval "$(/opt/homebrew/bin/brew shellenv)"\n'
                  'export PATH="$HOME/.elan/bin:$PATH"\n')
        profile.write_text(script)
        self.env["SHELL"] = "/bin/zsh"
        for key in ("CODEX_THREAD_ID", "CLAUDECODE", "CURSOR_AGENT", "SWARMANYTHING_AGENT"):
            self.env.pop(key, None)
        inputs = [{}, {"CLAUDECODE": "1", "MANPATH": "::::"}, {"CURSOR_AGENT": "1", "INFOPATH": "docs"},
                  {"CODEX_THREAD_ID": "probe", "MANPATH": ":manual:other:"}, {"SWARMANYTHING_AGENT": "1"}]

        def variants():
            records = []
            for changes in inputs:
                r = self.shell("/usr/bin/env -0", None, "-lc", **changes)
                self.assertEqual((r.returncode, r.stderr), (0, b""))
                records.append(sorted(r.stdout.split(b"\0")))
            return records

        expected = variants()
        self.setup_tool()
        state = json.loads((self.data / "profile.json").read_bytes())
        self.assertTrue(variants() == expected, "login environment differs")
        if "login" in state:
            self.assertTrue(state["login"]["eligible"])
            self.assertIn("swarmanything login", profile.read_text())
            self.assertEqual(len(state["login"]["enabled"]["wall_ns"]), 7)
            # A later profile change must use the original command on the next launch.
            with profile.open("a") as f:
                f.write("# changed later\n")
            stamp = (self.data / "profile.json").stat().st_mtime + 2
            os.utime(profile, (stamp, stamp))
            r = self.shell('source "$ZDOTDIR/.swarmanything/login.zsh"', None, "-c",
                           SWARMANYTHING_AGENT="1")
            self.assertEqual(r.returncode, 1)
            self.assertTrue(variants() == expected, "fallback changed the login environment")
            script += "# changed later\n"
        else:
            self.assertEqual(profile.read_text(), script)
        self.setup_tool("uninstall")
        self.assertEqual(profile.read_text(), script)

    def test_foreign_files(self):
        self.rc.write_bytes(b"# user\n")
        self.login.symlink_to(self.rc)
        self.setup_tool(ok=False)
        self.assertEqual(self.rc.read_bytes(), b"# user\n")
        self.assertFalse(self.data.exists())
        self.login.unlink()
        self.data.mkdir(mode=0o700)
        (self.data / "git").write_text("mine")
        self.setup_tool(ok=False)
        self.setup_tool("uninstall", ok=False)
        self.assertEqual((self.data / "git").read_text(), "mine")

    def test_changed_hook_is_not_overwritten(self):
        self.setup_tool()
        original = self.rc.read_bytes()
        edited = self.login.read_bytes().replace(b"builtin source", b"# builtin source")
        self.login.write_bytes(edited)
        self.setup_tool("uninstall", ok=False)
        self.assertEqual(self.login.read_bytes(), edited)
        self.assertEqual(self.rc.read_bytes(), original)

    def test_new_helper_is_not_deleted(self):
        self.setup_tool()
        target = self.data / "xcode.zsh"
        target.unlink()
        target.write_text("mine")
        self.setup_tool("uninstall", ok=False)
        self.assertEqual(target.read_text(), "mine")

    def apple_tools_first(self):
        """Login shells put /usr/local/bin first, and some Macs have another python3 there."""
        (self.base / ".zprofile").write_text(f"export PATH={self.env['PATH']}\n")

    def test_selection_and_overrides(self):
        self.apple_tools_first()
        self.setup_tool()
        query = 'whence -w git python3; print -r -- "$commands[git]" "$commands[python3]"'
        stock = b"git: command\npython3: command\n/usr/bin/git /usr/bin/python3\n"
        self.assertEqual(self.shell(query).stdout, stock)
        self.assertEqual(self.shell(query, flags="-lc").stdout, stock)
        self.assertEqual(self.shell("command -v git && git --version").stdout.splitlines()[0],
                         b"/usr/bin/git")
        for flags in ["-c", "-lc"]:
            for name, label in [("git", b"git version"), ("python3", b"Python")]:
                active = self.shell(name + " --version", flags=flags)
                self.assertEqual((active.returncode, active.stderr), (0, b""))
                self.assertIn(label, active.stdout)
        self.assertEqual(self.shell(query, "workspace").stdout, stock)
        self.assertEqual(self.shell(query, None).stdout, stock)
        self.assertEqual(self.shell(query, SWARMANYTHING_DISABLE="1").stdout, stock)
        for name in ("git", "python3"):
            (self.base / name).symlink_to("/usr/bin/true")
        envpath = f"{self.base}:{self.env['PATH']}"
        custom = os.fsencode(f"git: command\npython3: command\n{self.base}/git {self.base}/python3\n")
        self.assertEqual(self.shell(query, PATH=envpath).stdout, custom)
        self.assertEqual(self.shell('PATH="$PWD:$PATH"; git --version; python3 --version').stdout, b"")
        self.assertEqual(self.shell('PATH="$PWD:$PATH" git --version').stdout, b"")
        self.assertEqual(self.shell('git() { echo function; }; git').stdout, b"function\n")

    def test_complete_child_environment(self):
        self.apple_tools_first()
        self.setup_tool()
        commands = ["git -c 'alias.probe=!/usr/bin/env -0' probe",
                    r"""python3 -B -c 'import os,sys;sys.stdout.buffer.write(b"\0".join(k+b"="+v for k,v in os.environb.items()))'"""]
        for script in commands:
            for flags in ["-c", "-lc"]:
                a, b = [self.shell(prefix + script, flags=flags) for prefix in ("", "/usr/bin/")]
                self.assertEqual((a.returncode, b.returncode, a.stderr), (0, 0, b""))
                self.assertEqual(without_lookup_noise(b.stderr), b"")
                self.assertTrue(sorted(a.stdout.split(b"\0")) == sorted(b.stdout.split(b"\0")),
                                f"{script.split()[0]} {flags} environment differs")

    def test_hashes_and_relative_path(self):
        (self.base / "git").symlink_to("/usr/bin/true")
        self.rc.write_text("hash python3=/usr/bin/true\n")
        self.login.write_text('export PATH="$PWD:$PATH"\n')
        self.setup_tool()
        for program, flags, path in [("git", "-c", ".:/usr/bin:/bin"),
                                     ("python3", "-c", "/usr/bin:/bin"),
                                     ("git", "-lc", "/usr/bin:/bin")]:
            r = self.shell(program + " --version", flags=flags, PATH=path)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))

    def test_compound_commands_and_disabled_mode(self):
        self.setup_tool()
        for script in ["git --version && command -v git", "git --version; type git",
                       'git --version | /usr/bin/head -1', 'git "$(printf -- --version)"',
                       'git status && git diff && command -v git', 'git status && git diff "$HOME"',
                       'git status && git add --dry-run .', 'git status && git diff\nalias git']:
            stock = self.shell(script, SWARMANYTHING_DISABLE="1")
            fast = self.shell(script)
            self.assertEqual((stock.returncode, stock.stdout), (fast.returncode, fast.stdout))
            self.assertEqual(len(LAUNCHER.findall(stock.stderr)), len(LAUNCHER.findall(fast.stderr)))

    def test_plain_git_chains_preserve_output_and_short_circuit(self):
        self.setup_tool()

        def git(*args):
            sp.run(["git", "-c", "core.hooksPath=/dev/null", *args],
                   cwd=self.base, env=self.env, check=True, capture_output=True)

        git("init", "-q", "--template=")
        tracked = self.base / "tracked"
        tracked.write_text("before\n")
        git("add", "tracked")
        tracked.write_text("after\n")
        for script, status, marker in [
            ("git status --short && git diff", 0, b"+after"),
            ("git ls-files && git diff --stat && git rev-parse --is-inside-work-tree", 0, b"true"),
            ("git diff --quiet && git status --short", 1, b""),
        ]:
            stock = self.shell(script, SWARMANYTHING_DISABLE="1")
            fast = self.shell(script)
            self.assertEqual(stock.returncode, status)
            self.assertEqual((fast.returncode, fast.stdout, fast.stderr),
                             (status, stock.stdout, without_lookup_noise(stock.stderr)))
            if status:
                self.assertEqual(fast.stdout, b"")
            else:
                self.assertIn(marker, fast.stdout)
            self.assertNotIn(b"xcrun_db-", fast.stderr)

    def test_writable_chain_guard_and_child_environment(self):
        for key in ("CODEX_SANDBOX", "CODEX_THREAD_ID", "SWARMANYTHING_AGENT", "CLAUDECODE", "CURSOR_AGENT"):
            self.env.pop(key, None)
        self.setup_tool()
        for args in (["init", "-q", "--template="], ["add", ".zshenv"]):
            sp.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=self.base, env=self.env,
                   check=True, capture_output=True)
        with self.rc.open("a") as env:
            env.write("# change\n")
        diff = self.base / "show-env"
        diff.write_text("#!/bin/sh\nexec /usr/bin/env -0\n")
        diff.chmod(0o700)
        pair = "git status --short && git diff"
        # Only an alias selected by the temporary helper prints this marker.
        helper = self.data / "xcode.zsh"
        script = helper.read_text()
        samples = json.loads((self.data / "profile.json").read_bytes())["chains"]
        self.assertEqual(" && git " in self.rc.read_text(), samples["eligible"])
        self.assertEqual(len(samples["enabled"]["wall_ns"]), 7)
        # Even if this run rejected the shortcut on timing, exercise it in this fixture.
        if not samples["eligible"]:
            template = (ROOT / "src/hook.zsh.in").read_text()
            enabled = template.replace("@WRITABLE@", " || $ZSH_EXECUTION_STRING = 'git '*' && git '*")
            for path in (self.rc, self.login):
                path.write_text(path.read_text().replace(template.replace("@WRITABLE@", ""), enabled))
        helper.write_text(script.replace("  builtin alias --", "  print -u2 used-helper\n  builtin alias --"))
        for flags in ["-c", "-lc"]:
            stock, fast = [self.shell(cmd, "workspace", flags, GIT_EXTERNAL_DIFF="./show-env")
                           for cmd in (pair.replace("git ", "/usr/bin/git "), pair)]
            self.assertEqual((stock.returncode, fast.returncode, stock.stderr), (0, 0, b""))
            self.assertEqual(fast.stderr, b"used-helper\n")
            self.assertIn(b"GIT_EXTERNAL_DIFF=./show-env", fast.stdout)
            self.assertTrue(sorted(fast.stdout.split(b"\0")) == sorted(stock.stdout.split(b"\0")),
                            "external diff environment differs")
        for marker in ("CLAUDECODE", "CODEX_THREAD_ID", "CURSOR_AGENT", "SWARMANYTHING_AGENT"):
            self.assertEqual(self.shell(pair, None, **{marker: "1"}).stderr, b"used-helper\n")
        self.assertEqual(self.shell(pair, None).stderr, b"")
        for command in ["git status", "git diff", "python3 --version", "git status && git diff | cat",
                        "git status -- 'literal && git diff'", "git status && git add --dry-run ."]:
            stock = self.shell(command, "workspace", SWARMANYTHING_DISABLE="1")
            fast = self.shell(command, "workspace")
            self.assertEqual((fast.returncode, fast.stdout, fast.stderr),
                             (stock.returncode, stock.stdout, stock.stderr), command)

    def test_child_environment_stdin_arguments_and_errors(self):
        self.setup_tool()
        sdk = sp.check_output(["/usr/bin/xcrun", "--show-sdk-path"], text=True).strip()
        commands = [
            "git --bad-option-for-test",
            r"""python3 -B -c 'import os,sys;print(sys.executable,sys.prefix);print([os.getenv(k) for k in ("MANPATH","SDKROOT","LIBRARY_PATH","CPATH","PATH")]);print(sys.stdin.buffer.read(),[os.fsencode(a) for a in sys.argv])' 'a b' $'x\xff'""",
        ]
        for env in ({}, {"SDKROOT": sdk, "MANPATH": ":/tmp/test:", "CPATH": "custom"}):
            for script in commands:
                stock = self.shell(script, SWARMANYTHING_DISABLE="1", **env)
                enabled = self.shell(script, **env)
                if script.startswith("python3"):
                    self.assertIn(b"one\\x00two", stock.stdout)
                else:
                    self.assertNotEqual(stock.returncode, 0)
                self.assertEqual(stock.returncode, enabled.returncode)
                self.assertEqual(stock.stdout, enabled.stdout)
                self.assertEqual(without_lookup_noise(stock.stderr), enabled.stderr)
                self.assertNotIn(b"xcrun_db-", enabled.stderr)

    def test_cli_sandbox_is_still_read_only(self):
        self.setup_tool()
        r = self.shell("python3 -B -c 'open(\"denied\", \"w\")'")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(b"PermissionError", r.stderr)
        self.assertFalse((self.base / "denied").exists())

    def test_status_for_an_emptied_directory(self):
        self.setup_tool()
        repo = self.base / "work"
        sp.run(["git", "init", "-q", "--template=", repo], env=self.env, check=True)
        folder = repo / "scratch"
        folder.mkdir()
        note = folder / "notes with spaces"
        note.write_text("draft")
        config = (repo / ".git/config").read_bytes()
        for expected in (b"?? scratch/\0", b""):
            r = self.shell("git -C work status --porcelain -z")
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, expected, b""))
            if expected:
                note.unlink()
        self.assertTrue(folder.is_dir())
        self.assertEqual(config, (repo / ".git/config").read_bytes())

    def test_user_functions_and_aliases_still_win(self):
        self.rc.write_text("alias git='echo my-git'\nfunction python3 { echo my-python; }\n")
        self.setup_tool()
        for script, answer in [("git status", b"my-git status\n"), ("python3 -B", b"my-python\n")]:
            r = self.shell(script)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, answer, b""))

    def test_shell_dispatch_overrides_still_win(self):
        self.setup_tool()
        original = self.rc.read_text()
        for setting in ["alias command='echo intercepted'", "function command { echo intercepted; }",
                        "alias -g git='echo custom'", "alias -g command='echo intercepted'"]:
            self.rc.write_text(setting + "\n" + original)
            stock = self.shell("git --version", SWARMANYTHING_DISABLE="1")
            fast = self.shell("git --version")
            self.assertEqual((fast.returncode, fast.stdout, lookups(fast)),
                             (stock.returncode, stock.stdout, lookups(stock)), setting)

    def test_fallback(self):
        self.setup_tool()
        original = self.shell("/usr/bin/git --version")
        # SDK lookup can add Xcode diagnostics with a different clock, PID and thread per run.
        prefix = re.compile(rb"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+ xcodebuild\[\d+:\d+\]", re.M)

        def messages(result):
            return prefix.sub(b"xcodebuild", without_lookup_noise(result.stderr)).splitlines()

        for override in ({"VIRTUAL_ENV": "/tmp/custom"}, {"SDKROOT": "macosx"},
                         {"DEVELOPER_DIR": "/Library/Developer/CommandLineTools"},
                         {"GIT_EXEC_PATH": "/tmp/custom"}, {"xcrun_nocache": "1"},
                         {"CPATH": "/tmp/include"}, {"TOOLCHAINS": "default"}):
            r = self.shell("git --version", **override)
            ref = self.shell("/usr/bin/git --version", **override)
            self.assertEqual((r.returncode, r.stdout), (ref.returncode, ref.stdout))
            self.assertCountEqual(messages(r), messages(ref), override)
            self.assertEqual(len(LAUNCHER.findall(r.stderr)), len(LAUNCHER.findall(ref.stderr)))
        script = self.data / "xcode.zsh"
        script.write_text(script.read_text().replace("builtin zstat -H", "false && builtin zstat -H"))
        r = self.shell("git --version")
        self.assertEqual((r.returncode, r.stdout), (original.returncode, original.stdout))
        self.assertEqual(len(LAUNCHER.findall(r.stderr)), len(LAUNCHER.findall(original.stderr)))


if __name__ == "__main__":
    unittest.main()
