//! Run the same fixed work on both paths, reversing their order on each pair.
use super::Result;
use super::gate::{self, PAIRS, Sample};
use nix::sys::resource::{UsageWho, getrusage};
use nix::sys::time::TimeValLike;
use serde_json::{Value, json};
use std::env;
use std::fs::OpenOptions;
use std::process::Command;
use std::time::Instant;

/// CPU time of the children this process has waited for, in nanoseconds.
fn cpu() -> Result<u64> {
    let used = getrusage(UsageWho::RUSAGE_CHILDREN)?;
    let micros = (used.user_time() + used.system_time()).num_microseconds();
    Ok(u64::try_from(micros)? * 1000)
}

fn sample(mut cmd: Command) -> Result<(Vec<u8>, Sample)> {
    let before = cpu()?;
    let start = Instant::now();
    let out = cmd.output()?;
    let wall = u64::try_from(start.elapsed().as_nanos())?;
    let cpu = cpu()?
        .checked_sub(before)
        .ok_or("child CPU counter reset")?;
    if !out.status.success() || !out.stderr.is_empty() || out.stdout.is_empty() {
        return Err("could not run the startup comparison".into());
    }
    Ok((out.stdout, Sample { wall, cpu }))
}

pub fn pairs(command: impl Fn(usize, bool) -> Command) -> Result<Value> {
    let lock = OpenOptions::new()
        .write(true)
        .create(true)
        .truncate(false)
        .open(env::temp_dir().join("swarmanything-bench.lock"))?;
    if lock.try_lock().is_err() {
        return Err("another measurement is running".into());
    }
    let mut stock = [Sample::default(); PAIRS];
    let mut fast = stock;
    for i in 0..PAIRS {
        let first = sample(command(i, i % 2 == 1))?;
        let second = sample(command(i, i % 2 == 0))?;
        let (a, b) = if i % 2 == 0 {
            (first, second)
        } else {
            (second, first)
        };
        if a.0 != b.0 {
            return Err("startup outputs differed".into());
        }
        stock[i] = a.1;
        fast[i] = b.1;
    }
    let rows = |v: [Sample; PAIRS]| json!({"wall_ns":v.map(|x| x.wall), "cpu_ns":v.map(|x| x.cpu)});
    Ok(json!({"eligible":gate::choose(stock, fast), "stock":rows(stock), "enabled":rows(fast)}))
}
