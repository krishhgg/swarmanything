# How it works

On a Mac, `/usr/bin/git` and `/usr/bin/python3` are small launchers. They ask Xcode where the real tool is, save the answer in a temporary cache and run the tool. Codex's read-only sandbox blocks that cache, so every command repeats the search. With Xcode selected, the search starts `xcodebuild` and takes about half a second. With only the Command Line Tools it takes a few milliseconds.

`swarmanything install` records which tools Xcode has selected. When an agent starts a Zsh command that qualifies, the hook points `git` or `python3` at that tool for that one shell. It also sets the four environment variables the launcher would have set. The sandbox, exit codes and error messages from the tool stay the same. Only Apple's own warnings about the failed lookup go away.

## When a command qualifies

All of these must hold. Anything else runs through Apple's launcher.

- The shell is a noninteractive Zsh started by Codex, Claude Code or Cursor Agent. For another client, set `SWARMANYTHING_AGENT=1` in its environment.
- The command starts with a plain `git` or `python3`, and that name still resolves to `/usr/bin`. Your own aliases, functions and other installs win.
- The temporary folders are read-only, unless it is a Git chain and the first shortcut below is on.
- It is one command, or a chain of `git status`, `diff`, `log`, `show`, `rev-parse` and `ls-files` joined by `&&`. Pipes, substitutions and other command lists don't qualify.
- The recorded Xcode files are unchanged, and no override such as `DEVELOPER_DIR` or `VIRTUAL_ENV` is set.

Xcode must be in `/Applications`, under any version name. The Command Line Tools also work, with less to gain. `swarmanything check` tells you whether your setup matches, and `xcode-select -p` shows which one is selected.

## Two smaller shortcuts

The installer times each of these on your Mac in seven pairs. It turns one on only if the output matches every time, the shortcut wins at least five pairs on both time and CPU, both medians drop by at least 5%, and the slowest run is no slower.

- **Git chains in writable shells.** A chain such as `git status --short && git diff` looks the tool up once instead of once per command.
- **Homebrew.** If `.zprofile` has a plain `eval "$(/opt/homebrew/bin/brew shellenv)"`, agent login shells set the same variables without starting `brew`. Your interactive shells still run the original line.

## What the installer changes

It works in `$ZDOTDIR`, or your home folder if that isn't set.

| File | Change |
| --- | --- |
| `.zshenv`, `.zlogin` | One marked block at the end of each |
| `.zprofile` | The Homebrew line, only if that shortcut is on |
| `.swarmanything/` | The helper scripts and a record of tool paths and timings |

The installer refuses to edit symlinks, files another account can write and files over 1 MiB. It checks the syntax of each edited file first and puts earlier edits back if a later one fails.

Uninstall stops if you changed the text inside a marked block or a helper file, so it can't overwrite your work. Edits outside the block are fine. If you use a dotfiles manager that symlinks `.zshenv`, the installer won't run.

Run `swarmanything uninstall` before `cargo uninstall swarmanything`. The shell block works without the binary, so removing only the binary leaves it on.
