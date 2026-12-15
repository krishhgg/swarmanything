//! Recognize a plain Homebrew login setup and test its equivalent in isolation.
//! No user profile or arbitrary profile text is executed by the installer.
use super::{Result, compare};
use serde_json::Value;
use std::path::Path;
use std::process::Command;

pub const FILE: &str = "login.zsh";
pub const SCRIPT: &str = include_str!("login.zsh");
pub const ORIGINAL: &str = r#"eval "$(/opt/homebrew/bin/brew shellenv)""#;
pub const BLOCK: &str = r#"# >>> swarmanything login v1 >>>
if [[ ! -o interactive && -n "${ZSH_EXECUTION_STRING-}" && -z ${SWARMANYTHING_DISABLE-} &&
      ( -n ${CODEX_THREAD_ID-} || -n ${CLAUDECODE-} || -n ${CURSOR_AGENT-} || ${SWARMANYTHING_AGENT-} = 1 ) &&
      -r "${ZDOTDIR:-$HOME}/.swarmanything/login.zsh" ]] &&
    builtin source "${ZDOTDIR:-$HOME}/.swarmanything/login.zsh"; then
  :
else
eval "$(/opt/homebrew/bin/brew shellenv)"
fi
# <<< swarmanything login v1 <<<"#;

pub fn recognized(text: &str) -> bool {
    let mut found = false;
    for line in text.lines() {
        if line.is_empty() || line.starts_with('#') {
            if line.contains(ORIGINAL) {
                return false;
            }
            continue;
        }
        if line == ORIGINAL && !found {
            found = true;
            continue;
        }
        let Some(path) = line
            .strip_prefix("export PATH=\"")
            .and_then(|s| s.strip_suffix('"'))
        else {
            return false;
        };
        if !path
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"/.$:_- ".contains(&b))
        {
            return false;
        }
    }
    found && !text.contains("swarmanything") && !text.contains('\r')
}

fn command(root: &Path, code: &str, man: Option<&str>) -> Command {
    let mut cmd = Command::new("/bin/zsh");
    cmd.env_clear()
        .current_dir("/")
        .env("HOME", root)
        .env("ZDOTDIR", root)
        .env("SHELL", "/bin/zsh")
        .env("SWARMANYTHING_AGENT", "1")
        .env("PATH", "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin")
        // Keep zsh alive to reap env. Tail-exec on Darwin loses earlier child CPU.
        .args(["-fc", &format!("{code}\n/usr/bin/env -0\nexit $?")]);
    if let Some(path) = man {
        cmd.env("MANPATH", path).env("INFOPATH", "/sample/info");
    }
    cmd
}

pub fn compare(root: &Path) -> Result<Value> {
    let candidate = BLOCK.replace(ORIGINAL, "exit 72");
    compare::pairs(|i, enabled| {
        let man = [
            None,
            Some(""),
            Some("::/usr/share/man:/sample::"),
            Some(":::"),
        ][i % 4];
        command(root, if enabled { &candidate } else { ORIGINAL }, man)
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn simple_profiles_only() {
        assert!(recognized(ORIGINAL));
        assert!(recognized(&format!(
            "# user\nexport PATH=\"$HOME/.local/bin:$PATH\"\n{ORIGINAL}\n"
        )));
        for other in [
            "if true; then",
            "eval",
            "cat <<EOF",
            "export PATH=\"$(run)\"",
            &format!("# {ORIGINAL}"),
            ORIGINAL,
        ] {
            assert!(!recognized(&format!("{other}\n{ORIGINAL}")));
        }
    }
}
