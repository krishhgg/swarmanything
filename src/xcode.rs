//! Preserve Apple's tool choice and child environment for repeated lookups.
use super::{Result, compare, install::user_id};
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::fmt::Write;
use std::fs;
use std::os::unix::fs::MetadataExt;
use std::path::Path;
use std::process::Command;

pub const FILE: &str = "xcode.zsh";
const TOOLS: [&str; 2] = ["git", "python3"];
const SELECT: &str = "/usr/bin/xcode-select";
const LOOKUP: &str = "/usr/bin/xcrun";
const ADDED: [&str; 4] = ["SDKROOT", "CPATH", "LIBRARY_PATH", "MANPATH"];

fn clean(path: &str) -> Command {
    let mut cmd = Command::new(path);
    cmd.current_dir("/")
        .env_clear()
        .env("HOME", "/var/empty")
        .env("PATH", "/usr/bin:/bin")
        .env("GIT_CONFIG_NOSYSTEM", "1")
        .env("GIT_CONFIG_GLOBAL", "/dev/null");
    cmd
}

fn read(cmd: &mut Command) -> Result<String> {
    let result = cmd.output()?;
    if !result.status.success() || !result.stderr.is_empty() {
        return Err("could not confirm the selected Apple developer tools".into());
    }
    Ok(String::from_utf8(result.stdout)?)
}

/// Xcode in /Applications under any version name, or the Command Line Tools.
fn supported(path: &str) -> bool {
    path == "/Library/Developer/CommandLineTools"
        || path
            .strip_prefix("/Applications/Xcode")
            .and_then(|s| s.strip_suffix(".app/Contents/Developer"))
            .is_some_and(|version| !version.contains('/'))
}

fn developer() -> Result<String> {
    let path = read(clean(SELECT).arg("-p"))?;
    let path = path.trim_end();
    if !supported(path) {
        return Err(format!("xcode-select points to {path}, which isn't Xcode in /Applications or the Command Line Tools").into());
    }
    Ok(path.to_owned())
}

fn fingerprint(dev: &str, sdk: &str) -> Result<Value> {
    let mut files = Vec::new();
    for path in [
        dev,
        sdk,
        LOOKUP,
        SELECT,
        "/usr/bin/git",
        "/usr/bin/python3",
        &format!("{dev}/usr/bin/git"),
        &format!("{dev}/usr/bin/python3"),
    ] {
        let m = fs::metadata(path)?;
        // Xcode from the App Store belongs to root. A downloaded copy belongs to the user.
        if ![0, user_id()].contains(&m.uid()) || m.mode() & 0o002 != 0 {
            return Err(format!(
                "{path} must belong to you or root, and not be writable by everyone"
            )
            .into());
        }
        files.push((path.to_owned(), m.dev(), m.ino(), m.ctime(), m.len()));
    }
    Ok(json!(files))
}

type Vars = BTreeMap<String, String>;

fn capture(tool: &str, path: &str, vars: &Vars) -> Result<Vars> {
    let mut cmd = clean(path);
    cmd.envs(vars);
    if tool == "git" {
        cmd.args(["-c", "alias.sa-check=!/usr/bin/env -0", "sa-check"]);
    } else {
        cmd.args(["-ISB", "-c", "import os,sys; sys.stdout.buffer.write(b'\\0'.join(k+b'='+v for k,v in os.environb.items()))"]);
    }
    let output = read(&mut cmd)?;
    let mut fields = Vars::new();
    for entry in output.split_terminator('\0') {
        let (key, value) = entry.split_once('=').ok_or("invalid tool environment")?;
        fields.insert(key.to_owned(), value.to_owned());
    }
    Ok(fields)
}

/// Both tools must agree on the environment. The snapshot contains only the
/// values added by the launchers in an empty environment, never user variables.
pub fn probe() -> Result<Value> {
    let dev = developer()?;
    let system = capture("git", "/usr/bin/git", &Vars::new())?;
    let mut added = Vars::new();
    for key in ADDED {
        if let Some(item) = system.get(key) {
            added.insert(key.to_owned(), item.clone());
        }
    }
    let sdk = added.get("SDKROOT").ok_or("no SDK reported")?;
    let man = added.get("MANPATH").ok_or("no manual path reported")?;
    let files = fingerprint(&dev, sdk)?;
    // Xcode.app can be a link to a versioned copy. Apple's launcher runs the real path.
    let bin = format!("{}/usr/bin", fs::canonicalize(&dev)?.display());
    for tool in TOOLS {
        let path = format!("{bin}/{tool}");
        let found = read(clean(LOOKUP).args(["--find", tool]))?;
        if found.trim_end() != path {
            return Err(format!("expected {path}, but xcrun found {}", found.trim_end()).into());
        }
        for explicit in [false, true] {
            let mut input = Vars::new();
            let mut output = added.clone();
            if explicit {
                input.insert("SDKROOT".into(), sdk.clone());
                input.insert("MANPATH".into(), "/sample:/path".into());
                output = input.clone();
                output.insert("MANPATH".into(), format!("{man}/sample:/path"));
            }
            if capture(tool, &format!("/usr/bin/{tool}"), &input)? != capture(tool, &path, &output)?
            {
                return Err(format!("the selected {tool} has a different environment").into());
            }
        }
    }
    Ok(json!({"format": 1, "developer": dev, "bin": bin, "added": added, "files": files}))
}

pub fn load(dir: &Path) -> Result<Value> {
    let profile: Value = serde_json::from_slice(&fs::read(dir.join("profile.json"))?)?;
    let dev = developer()?;
    let sdk = profile["added"]["SDKROOT"].as_str().ok_or("missing SDK")?;
    if profile["format"] != 1
        || profile["developer"] != dev
        || profile["files"] != fingerprint(&dev, sdk)?
    {
        return Err("developer tools changed, using system launchers until reinstalled".into());
    }
    Ok(profile)
}

fn literal(value: &Value) -> Result<String> {
    let path = value.as_str().ok_or("missing tool path")?;
    if !path.starts_with('/')
        || !path
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"/: ._+-".contains(&b))
    {
        return Err("unsupported developer tool path".into());
    }
    Ok(format!("'{path}'"))
}

pub fn script(profile: &Value) -> Result<String> {
    let mut code =
        include_str!("xcode.zsh.in").replace("@DEVELOPER@", &literal(&profile["developer"])?);
    code = code.replace("@BIN@", &literal(&profile["bin"])?);
    for key in ADDED {
        code = code.replace(&format!("@{key}@"), &literal(&profile["added"][key])?);
    }
    let mut guards = String::new();
    for file in profile["files"]
        .as_array()
        .ok_or("missing developer tools")?
    {
        writeln!(
            guards,
            "        builtin zstat -H _sa_meta {} &&",
            literal(&file[0])?
        )?;
        writeln!(
            guards,
            "        [[ $_sa_meta[device]:$_sa_meta[inode]:$_sa_meta[ctime]:$_sa_meta[size] = {}:{}:{}:{} ]] &&",
            file[1], file[2], file[3], file[4]
        )?;
    }
    Ok(code.replace("@FILES@", guards.trim_end()))
}

pub fn compare_chains(root: &Path, hook: &str) -> Result<Value> {
    // This Git operation has stable output and works outside a repository.
    const PAIR: &str = "git rev-parse --local-env-vars && git rev-parse --local-env-vars";
    let setup =
        format!("ZSH_EXECUTION_STRING='{PAIR}'\n{hook}\n(( ${{+aliases[git]}} )) || exit 72");
    compare::pairs(|_, enabled| {
        let start = if enabled { setup.as_str() } else { "" };
        // Zsh expands aliases at parse time. Reparse only the fixed literal above.
        // An explicit exit keeps the shell alive to collect both child CPU times.
        let code = format!("[[ -w /tmp ]] || exit 73\n{start}\nbuiltin eval '{PAIR}'\nexit $?");
        let mut cmd = clean("/bin/zsh");
        cmd.env("ZDOTDIR", root)
            .env("SWARMANYTHING_AGENT", "1")
            .args(["-fc", &code]);
        cmd
    })
}

#[cfg(test)]
mod tests {
    use super::supported;

    #[test]
    fn xcode_locations() {
        for path in [
            "/Library/Developer/CommandLineTools",
            "/Applications/Xcode.app/Contents/Developer",
            "/Applications/Xcode-beta.app/Contents/Developer",
            "/Applications/Xcode_26.4.1.app/Contents/Developer",
        ] {
            assert!(supported(path), "{path}");
        }
        for path in [
            "",
            "/Applications/Other.app/Contents/Developer",
            "/Applications/Xcode/My.app/Contents/Developer",
            "/Applications/Xcode.app/Contents/Developer/usr",
            "/Users/me/Xcode.app/Contents/Developer",
        ] {
            assert!(!supported(path), "{path}");
        }
    }
}
