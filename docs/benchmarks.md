# Benchmarks

All runs used one M6 Mac mini with 16 GB of memory, macOS 27, Codex CLI 0.177.3 and Claude Code 2.1.346. The Mac was also doing other work. Each row compares the usual setup with swarmanything on the same task, and the order alternated between pairs. Times are medians. Xcode was the selected developer tool. The raw data is in [bench/results](../bench/results).

We didn't measure temperature, fan speed or power at the wall.

## Commands in a read-only Codex sandbox

| Command | At once | Pairs | Usual | swarmanything | Data |
| --- | ---: | ---: | ---: | ---: | --- |
| `git status --short` | 1 | 9 | 619 ms | 11 ms | [one](../bench/results/one.json) |
| `python3 -B check.py` | 1 | 9 | 620 ms | 23 ms | [one](../bench/results/one.json) |
| `git status --short` | 4 | 9 | 901 ms | 18 ms | [four](../bench/results/four.json) |
| `git status --short && git diff` | 32 | 5 | 7,120 ms | 91 ms | [chain-32](../bench/results/chain-32.json) |
| `git status --short` | 100 | 5 | 13,815 ms | 226 ms | [active](../bench/results/active.json) |
| `python3 -B check.py` | 100 | 5 | 13,125 ms | 435 ms | [active](../bench/results/active.json) |

Every command's output matched the expected bytes on both sides.

The gain depends on Xcode. We also timed `git rev-parse` in the same sandbox with each set of developer tools, seven runs each and without a shell.

| Selected tools | Apple's launcher | The real `git` |
| --- | ---: | ---: |
| Xcode | 539 ms | 2.5 ms |
| Command Line Tools | 5.1 ms | 2.2 ms |

A Mac that isn't set up for development can be much slower. On two of GitHub's clean macOS 26 machines with Xcode, one `git --version` in the sandbox took 3.1 and 6.3 seconds through the launcher, and 0.03 and 0.11 seconds without it. Those are single runs.

## Memory in a read-only Codex sandbox

Five pairs of 32 `git status` commands at once, from [tree](../bench/results/tree.json).

| | Usual | swarmanything |
| --- | ---: | ---: |
| Peak memory | 1,422 MiB | 78 MiB |
| Peak processes | 128 | 64 |
| `xcodebuild` processes started | 96 | 0 |
| CPU time in `xcodebuild` | 28.5 s | 0 s |

The peaks come from sampling, which can miss short spikes.

## Commands with write access

Apple's cache works here, so there is little left to save.

| Command | At once | Pairs | Usual | swarmanything | Data |
| --- | ---: | ---: | ---: | ---: | --- |
| `git status --short` | 4 | 11 | 17 ms | 17 ms | [workspace](../bench/results/workspace.json) |
| `git status --short && git diff` | 4 | 19 | 26 ms | 21 ms | [chain-workspace](../bench/results/chain-workspace.json) |

The second row is the optional Git chain shortcut. On the same Mac, a later install tested that shortcut and left it off because it missed the 5% bar.

## Whole tasks with real agents

Half the agents were Codex and half were Claude Code, all on small models at low effort. Each agent had its own repository with one planted bug. "Find" means reporting the bug from a read-only sandbox. "Fix" means repairing it with write access. The time runs from the first launch to the last exit.

| Task | Agents | Pairs | Usual | swarmanything | Data |
| --- | ---: | ---: | ---: | ---: | --- |
| Find | 2 | 6 | 18.2 s | 13.5 s | [live](../bench/results/live.json) |
| Find | 2 | 4 | 17.6 s | 13.8 s | [matched](../bench/results/matched.json) |
| Find | 4 | 1 | 23.5 s | 16.9 s | [live](../bench/results/live.json) |
| Find | 8 | 1 | 19.3 s | 18.5 s | [live](../bench/results/live.json) |
| Find | 8 | 1 | 16.1 s | 15.7 s | [matched](../bench/results/matched.json) |
| Fix | 2 | 6 | 21.6 s | 22.8 s | [repair](../bench/results/repair.json) |
| Fix | 2 | 4 | 18.6 s | 19.6 s | [matched](../bench/results/matched.json) |
| Fix | 4 | 1 | 25.3 s | 24.4 s | [repair](../bench/results/repair.json) |
| Fix | 8 | 1 | 22.7 s | 31.3 s | [repair](../bench/results/repair.json) |
| Fix | 8 | 1 | 26.3 s | 21.3 s | [matched](../bench/results/matched.json) |

Codex finished the "find" tasks sooner. The "fix" results go both ways, because model time varies more from run to run than the shortcut saves. The launch video shows the last row. Claude Code's own times showed no consistent change. All agents found or fixed the right bug.

## Run it yourself

You need the Codex CLI. These commands don't call a model.

```bash
cargo build --release
python3 bench/commands.py --count 4 --trials 7
python3 bench/memory.py --count 32 --trials 5
```

Add `--profile workspace` for write access or `--chain` for Git chains. `--count 100` is the run in the README and keeps the Mac busy for several minutes.

The script that ran the live agents isn't in this repository. To compare on your own work, run the same task with and without `SWARMANYTHING_DISABLE=1`.

The [one](../bench/results/one.json) run used this version. The others used an earlier build with the same shell code under the tool's old name, `coolswarm-tools`.
