# Contributing

Small, focused fixes are the easiest to merge. Open an issue before you build a feature or change which commands qualify.

You need a Mac with Xcode or the Command Line Tools, Rust 1.89 or later, and the [Codex CLI](https://developers.openai.com/codex/cli). The tests use its sandbox. They don't sign in or call a model.

```bash
cargo fmt --check
cargo clippy --all-targets -- -D warnings
cargo test
cargo build --release
python3 tests/test_shell.py
```

The shell tests install into temporary folders, so they never touch your own startup files.

Add a test for any behavior you change. If you change what the hook matches, compare the output, exit code and environment with `SWARMANYTHING_DISABLE=1`, as the existing tests do. For a speed claim, include the output of `bench/commands.py`.
