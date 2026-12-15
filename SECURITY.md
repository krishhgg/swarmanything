# Security

Report a vulnerability with the **Report a vulnerability** button on this repository's Security page. Please don't open a public issue for it. Fixes go into the latest version on `main`.

swarmanything edits your Zsh startup files and changes which `git` and `python3` binaries some agent shells run. It only uses tools that belong to you or root, inside the Xcode or Command Line Tools folder you selected. It never asks for `sudo`, makes no network requests and starts no background process. The sandbox and permissions of your agent still apply to every command.

A program that already runs as you can edit your startup files or the helper scripts. swarmanything doesn't protect against that.
