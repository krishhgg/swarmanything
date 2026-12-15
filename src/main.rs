//! Skips repeated Apple developer tool lookups in coding agent shells.
#[cfg(not(target_os = "macos"))]
compile_error!("swarmanything only supports macOS");

mod compare;
mod gate;
mod install;
mod login;
mod xcode;

use std::env;
use std::error::Error;
use std::process::ExitCode;

type Result<T> = std::result::Result<T, Box<dyn Error>>;

const USAGE: &str = "\
Usage: swarmanything <command>

  check      Test that the shortcut matches Apple's launchers on this Mac
  install    Add the shortcut to your Zsh startup files
  status     Show what is installed and whether it still matches
  uninstall  Remove it and keep your other edits

Set SWARMANYTHING_DISABLE=1 to bypass it for one session.";

fn run(command: &str) -> Result<()> {
    match command {
        "check" => {
            xcode::script(&xcode::probe()?)?;
            println!("The selected developer tools match Apple's launchers.");
        }
        "install" => install::install()?,
        "status" => install::installed(false)?,
        "uninstall" => install::installed(true)?,
        "-h" | "--help" | "help" => println!("{USAGE}"),
        "-V" | "--version" => println!("swarmanything {}", env!("CARGO_PKG_VERSION")),
        _ => return Err(format!("unknown command {command}\n\n{USAGE}").into()),
    }
    Ok(())
}

fn main() -> ExitCode {
    let args: Vec<_> = env::args().skip(1).collect();
    let [command] = args.as_slice() else {
        eprintln!("{USAGE}");
        return ExitCode::FAILURE;
    };
    match run(command) {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("swarmanything: {e}");
            ExitCode::FAILURE
        }
    }
}
