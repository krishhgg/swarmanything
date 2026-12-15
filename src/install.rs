use super::{Result, login, xcode};
use serde_json::{Value, json};
use std::env;
use std::fs::{self, File, OpenOptions};
use std::io::{self, Write};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::process::{self, Command};

const STARTUP: [&str; 2] = [".zshenv", ".zlogin"];
const DATA: &str = ".swarmanything";
const PROFILE: &str = "profile.json";
const MAX_FILE_BYTES: u64 = 1_048_576;

fn hook(writable_chains: bool) -> String {
    let condition = if writable_chains {
        " || $ZSH_EXECUTION_STRING = 'git '*' && git '*"
    } else {
        ""
    };
    include_str!("hook.zsh.in").replace("@WRITABLE@", condition)
}

pub fn user_id() -> u32 {
    nix::unistd::geteuid().as_raw()
}

fn root() -> Result<PathBuf> {
    let root = PathBuf::from(
        env::var_os("ZDOTDIR")
            .or_else(|| env::var_os("HOME"))
            .ok_or("missing home directory")?,
    );
    let uid = user_id();
    let meta = root.symlink_metadata()?;
    if uid == 0
        || !root.is_absolute()
        || !meta.is_dir()
        || meta.uid() != uid
        || meta.mode() & 0o022 != 0
    {
        return Err("expected an absolute, user-owned zsh startup directory".into());
    }
    Ok(root)
}

fn contents(path: &Path) -> Result<Option<String>> {
    let meta = match path.symlink_metadata() {
        Ok(m) => m,
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(None),
        Err(e) => return Err(e.into()),
    };
    if !meta.is_file()
        || meta.nlink() != 1
        || meta.uid() != user_id()
        || meta.mode() & 0o622 != 0o600
        || meta.len() > MAX_FILE_BYTES
    {
        return Err(format!(
            "refusing to change {}. It must be a regular file under 1 MiB that only you can write",
            path.display()
        )
        .into());
    }
    let text = fs::read_to_string(path)?;
    if text.contains('\0') {
        return Err(format!("refusing to edit binary file {}", path.display()).into());
    }
    Ok(Some(text))
}

struct Edit {
    path: PathBuf,
    before: Option<String>,
    after: Option<String>,
}

impl Edit {
    fn prepare(path: PathBuf, hook: &str, remove: Option<bool>) -> Result<Self> {
        let before = contents(&path)?;
        let old = before.as_deref().unwrap_or_default();
        let after = if let Some(created) = remove {
            let clean = old.replacen(hook, "", 1);
            if clean.contains(">>> swarmanything") || clean.contains("<<< swarmanything") {
                return Err(
                    format!("modified hook in {}, leaving it alone", path.display()).into(),
                );
            }
            if before.is_none() || (created && clean.is_empty()) {
                None
            } else {
                Some(clean)
            }
        } else {
            if old.contains(">>> swarmanything") || old.contains("<<< swarmanything") {
                return Err(format!("a hook already exists in {}", path.display()).into());
            }
            Some(format!("{old}{hook}"))
        };
        Ok(Self {
            path,
            before,
            after,
        })
    }

    fn apply(&self, reverse: bool) -> Result<()> {
        let (old, new) = if reverse {
            (&self.after, &self.before)
        } else {
            (&self.before, &self.after)
        };
        if old == new {
            return Ok(());
        }
        let check = || -> Result<()> {
            if &contents(&self.path)? != old {
                return Err(format!("{} changed during setup", self.path.display()).into());
            }
            Ok(())
        };
        check()?;
        let Some(text) = new else {
            return Ok(fs::remove_file(&self.path)?);
        };
        let temp = self
            .path
            .with_extension(format!("swarmanything-{}", process::id()));
        let mut f = OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&temp)?;
        let result = (|| -> Result<()> {
            if old.is_some() {
                // Keep macOS ACLs and extended attributes on the staged copy.
                let copied = Command::new("/bin/cp")
                    .arg("-p")
                    .arg(&self.path)
                    .arg(&temp)
                    .output()?;
                if !copied.status.success()
                    || !copied.stderr.is_empty()
                    || f.metadata()?.ino() != temp.symlink_metadata()?.ino()
                {
                    return Err(
                        format!("cannot preserve metadata for {}", self.path.display()).into(),
                    );
                }
                f.set_len(0)?;
            }
            f.write_all(text.as_bytes())?;
            f.sync_all()?;
            if !reverse
                && !Command::new("/bin/zsh")
                    .env_clear()
                    .arg("-fn")
                    .arg(&temp)
                    .output()?
                    .status
                    .success()
            {
                return Err(format!("zsh could not parse {}", self.path.display()).into());
            }
            check()?;
            fs::rename(&temp, &self.path)?;
            Ok(())
        })();
        if result.is_err() {
            let _ = fs::remove_file(temp);
        }
        result
    }
}

fn apply(edits: &[Edit]) -> Result<()> {
    // Undo must be able to read every file we install.
    for edit in edits {
        if let Some(text) = &edit.after
            && u64::try_from(text.len())? > MAX_FILE_BYTES
        {
            return Err(format!("{} would exceed the edit limit", edit.path.display()).into());
        }
    }
    for (i, edit) in edits.iter().enumerate() {
        if let Err(e) = edit.apply(false) {
            for earlier in edits[..i].iter().rev() {
                earlier.apply(true)?;
            }
            return Err(e);
        }
    }
    Ok(())
}

fn identity(path: &Path) -> Result<Value> {
    let m = path.symlink_metadata()?;
    if !m.is_file() || m.uid() != user_id() || m.nlink() != 1 {
        return Err("unexpected helper file".into());
    }
    Ok(json!([
        m.dev(),
        m.ino(),
        m.ctime(),
        m.ctime_nsec(),
        m.len()
    ]))
}

fn try_login(root: &Path, dir: &Path, profile: &mut Value, edits: &mut Vec<Edit>) -> Result<()> {
    let path = root.join(".zprofile");
    let Ok(Some(before)) = contents(&path) else {
        return Ok(());
    };
    if !login::recognized(&before) || !Path::new("/opt/homebrew/bin/brew").is_file() {
        return Ok(());
    }
    let file = dir.join(login::FILE);
    let mut f = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&file)?;
    f.write_all(login::SCRIPT.as_bytes())?;
    f.sync_all()?;
    match login::compare(root) {
        Ok(samples) if samples["eligible"] == true => {
            profile["login"] = samples;
            profile["helpers"][login::FILE] = identity(&file)?;
            let after = before.replacen(login::ORIGINAL, login::BLOCK, 1);
            edits.push(Edit {
                path,
                before: Some(before),
                after: Some(after),
            });
            return Ok(());
        }
        Ok(_) => {
            eprintln!("Kept the original login command. No consistent time and CPU improvement.")
        }
        Err(e) => eprintln!("Kept the original login command. {e}"),
    }
    fs::remove_file(file)?;
    Ok(())
}

pub fn install() -> Result<()> {
    let root = root()?;
    let dir = root.join(DATA);
    let mut profile = xcode::probe()?;
    if let Err(e) = fs::DirBuilder::new().mode(0o700).create(&dir) {
        return Err(match e.kind() {
            io::ErrorKind::AlreadyExists => {
                "already installed. Run `swarmanything uninstall` first".into()
            }
            _ => e.into(),
        });
    }
    let result = (|| -> Result<()> {
        let _lock = lock(&dir)?;
        let target = dir.join(xcode::FILE);
        let mut script = OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&target)?;
        script.write_all(xcode::script(&profile)?.as_bytes())?;
        script.sync_all()?;
        profile["helpers"][xcode::FILE] = identity(&target)?;
        match xcode::compare_chains(&root, &hook(true)) {
            Ok(samples) => profile["chains"] = samples,
            Err(e) => eprintln!("Skipped the writable Git comparison. {e}"),
        }
        let hook = hook(profile["chains"]["eligible"] == true);
        let mut edits = Vec::new();
        for name in STARTUP {
            let edit = Edit::prepare(root.join(name), &hook, None)?;
            profile["created"][name] = json!(edit.before.is_none());
            edits.push(edit);
        }
        let mut f = OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(dir.join(PROFILE))?;
        try_login(&root, &dir, &mut profile, &mut edits)?;
        f.write_all(&serde_json::to_vec(&profile)?)?;
        f.sync_all()?;
        apply(&edits)?;
        // Newer startup files take the original Homebrew path.
        if profile["login"]["eligible"] == true {
            let _ = f.set_modified(std::time::SystemTime::now());
        }
        Ok(())
    })();
    if result.is_err() {
        for name in [PROFILE, xcode::FILE, login::FILE] {
            let _ = fs::remove_file(dir.join(name));
        }
        let _ = fs::remove_dir(&dir);
    }
    result?;
    println!(
        "Installed in {}. Writable Git chains: {}. Homebrew shortcut: {}.",
        dir.display(),
        profile["chains"]["eligible"] == true,
        profile["login"]["eligible"] == true
    );
    Ok(())
}

fn lock(dir: &Path) -> Result<File> {
    let meta = dir.symlink_metadata()?;
    if !meta.is_dir() || meta.uid() != user_id() || meta.mode() & 0o077 != 0 {
        return Err("unexpected tools directory".into());
    }
    let file = File::open(dir)?;
    file.try_lock()?;
    Ok(file)
}

pub fn installed(remove: bool) -> Result<()> {
    let root = root()?;
    let dir = root.join(DATA);
    if dir
        .symlink_metadata()
        .is_err_and(|e| e.kind() == io::ErrorKind::NotFound)
    {
        println!("Not installed.");
        return Ok(());
    }
    let _lock = lock(&dir)?;
    let raw = contents(&dir.join(PROFILE))?.ok_or("missing installation record")?;
    let profile: Value = serde_json::from_str(&raw)?;
    if profile["format"] != 1 {
        return Err("unrecognized installation record".into());
    }
    if profile["helpers"][xcode::FILE] != identity(&dir.join(xcode::FILE))? {
        return Err("changed developer tool helper, leaving it alone".into());
    }
    let mut edits = Vec::new();
    let hook = hook(profile["chains"]["eligible"] == true);
    for name in STARTUP {
        let created = profile["created"][name]
            .as_bool()
            .ok_or("missing startup record")?;
        let edit = Edit::prepare(root.join(name), &hook, Some(created))?;
        if !remove && edit.before == edit.after {
            return Err(format!("missing hook in {name}").into());
        }
        edits.push(edit);
    }
    let login_enabled = profile["login"]["eligible"] == true;
    if login_enabled {
        if profile["helpers"][login::FILE] != identity(&dir.join(login::FILE))? {
            return Err("changed login helper, leaving it alone".into());
        }
        let path = root.join(".zprofile");
        if let Some(before) = contents(&path)? {
            let after = before.replacen(login::BLOCK, login::ORIGINAL, 1);
            if after.contains("swarmanything login") || (!remove && after == before) {
                return Err("changed login hook, leaving it alone".into());
            }
            edits.push(Edit {
                path,
                before: Some(before),
                after: Some(after),
            });
        } else if !remove {
            return Err("missing login profile".into());
        }
    }
    if remove {
        apply(&edits)?;
        if login_enabled {
            fs::remove_file(dir.join(login::FILE))?;
        }
        for name in [xcode::FILE, PROFILE] {
            fs::remove_file(dir.join(name))?;
        }
        if let Err(e) = fs::remove_dir(&dir) {
            eprintln!("Kept {}: {e}", dir.display());
        }
        println!("Removed the shell hooks and helpers.");
    } else {
        xcode::load(&dir)?;
        println!(
            "Installed in {}. Writable Git chains: {}. Homebrew shortcut: {}.",
            dir.display(),
            profile["chains"]["eligible"] == true,
            login_enabled
        );
    }
    Ok(())
}
