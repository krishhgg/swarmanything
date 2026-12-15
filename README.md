<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg">
    <img src="docs/assets/logo-light.svg" width="88" height="88" alt="swarmanything logo">
  </picture>
</p>

<h1 align="center">swarmanything</h1>

<p align="center"><strong>Faster file checks for coding agents on Mac.</strong></p>

<p align="center">
  <a href="#install"><strong>Install</strong></a> ·
  <a href="#where-it-helps"><strong>Where it helps</strong></a> ·
  <a href="docs/how-it-works.md"><strong>How it works</strong></a> ·
  <a href="docs/benchmarks.md"><strong>Benchmarks</strong></a>
</p>

<p align="center">
  <img src="docs/assets/hero.webp" width="880" alt="100 git status checks at once in a read-only Codex sandbox. The usual setup takes 13.81 seconds. With swarmanything they take 0.23 seconds.">
</p>

On a Mac with Xcode, `/usr/bin/git` is a launcher that asks Xcode where the real `git` is. In Codex's read-only sandbox it asks from scratch every time, because the sandbox blocks the cache it tries to save. Each command starts three extra `xcodebuild` processes and takes about 0.6 seconds longer. swarmanything runs the same `git` directly and skips the lookup.

It isn't another agent or harness. Keep using Codex, Claude Code and Cursor the way you do now. Your prompts, plugins, MCP servers and permissions stay the same.

## What you get

- **Faster checks.** One `git status` in a read-only Codex shell takes 0.01 seconds instead of 0.62. A hundred at once take 0.23 seconds instead of 13.81.
- **Less memory.** 32 checks at once peak at 78 MiB instead of 1,422 MiB.
- **Nothing running in the background.** It is a short block in your Zsh startup files.
- **A safe fallback.** If a command is unusual or Xcode has changed, Apple's launcher runs as before.
- **A clean uninstall.** It removes its own lines and keeps every other edit you made.

## Where it helps

| Where the command runs | What changes |
| --- | --- |
| Codex in read-only mode, with Xcode | `git` and `python3` skip the lookup. This is the big speedup above. |
| Codex in read-only mode, with only the Command Line Tools | Each command saves about 3 milliseconds. Apple's lookup is already fast there. |
| Codex with write access, Claude Code, Cursor | Little or nothing. The cache already works there. The installer tests two smaller shortcuts on your Mac and turns on only the ones that are at least 5% faster. |
| The model | Nothing. Most of a coding task is the model thinking, so a whole task speeds up far less than a file check. |

To see if your Mac has the slow lookup, run `time codex sandbox -P :read-only -- git --version`. About half a second means it does. If your `git` comes from Homebrew, it already skips Apple's launcher.

In four paired runs, read-only Codex found a planted bug in 13.8 seconds instead of 17.6. Tasks that edited files showed no consistent gain. The [benchmarks](docs/benchmarks.md) include the runs that got slower.

## Install

You need Xcode and [Rust](https://rustup.rs) 1.89 or later.

Paste this into your coding agent:

```text
Install swarmanything by following https://github.com/krishhgg/swarmanything#install and show me the output of swarmanything status.
```

Or run it yourself:

```bash
cargo install --locked --git https://github.com/krishhgg/swarmanything
swarmanything install
swarmanything status
```

Then start a new agent session.

### Turn it off

```bash
SWARMANYTHING_DISABLE=1 codex   # skip it for one session
swarmanything uninstall         # remove it
```

After you update Xcode or Homebrew, run `swarmanything uninstall` and `swarmanything install` again. Until you do, Apple's launchers run as before.

## Contributing

Small, focused fixes are the easiest to merge. Open an issue before you build a feature. [CONTRIBUTING.md](CONTRIBUTING.md) has the test commands, and [SECURITY.md](SECURITY.md) explains how to report a vulnerability.

## License

[MIT](LICENSE)
