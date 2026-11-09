//! Runs Task Trace's collector for an AI tool's hook, and never blocks the tool.
//!
//! Hosts treat exit code 2 as "block this prompt / tool call". A missing Python or a missing
//! collector (data folder deleted, app being updated) must therefore not surface as an error:
//! this launcher prints an empty result and exits 0 in every such case.
use std::env;
use std::path::{Path, PathBuf};
use std::process::{exit, Command, Stdio};

fn data_dir() -> PathBuf {
    if let Ok(dir) = env::var("TASK_TRACE_DATA_DIR") {
        return PathBuf::from(dir);
    }
    if cfg!(windows) {
        let base = env::var("APPDATA").map(PathBuf::from).unwrap_or_else(|_| home().join("AppData").join("Roaming"));
        base.join("TaskTrace")
    } else if cfg!(target_os = "macos") {
        home().join("Library").join("Application Support").join("TaskTrace")
    } else {
        env::var("XDG_DATA_HOME").map(PathBuf::from).unwrap_or_else(|_| home().join(".local").join("share")).join("tasktrace")
    }
}

fn home() -> PathBuf {
    env::var(if cfg!(windows) { "USERPROFILE" } else { "HOME" }).map(PathBuf::from).unwrap_or_default()
}

fn python(runtime: &Path) -> Option<PathBuf> {
    if let Ok(path) = env::var("TASK_TRACE_PYTHON") {
        let path = PathBuf::from(path);
        if path.is_file() {
            return Some(path);
        }
    }
    // The Python the app copied next to the runtime (it survives the app being moved or closed).
    let bundled = if cfg!(windows) { runtime.join("python").join("python.exe") } else { runtime.join("python").join("bin").join("python3") };
    if bundled.is_file() {
        return Some(bundled);
    }
    None
}

fn main() {
    let runtime = data_dir().join("runtime");
    let collector = runtime.join("task-trace").join("collector.py");
    let interpreter = python(&runtime);
    let (Some(interpreter), true) = (interpreter, collector.is_file()) else {
        println!("{{}}");
        exit(0);
    };
    let mut command = Command::new(interpreter);
    command.arg(&collector).args(env::args().skip(1)).stdin(Stdio::inherit()).stdout(Stdio::inherit()).stderr(Stdio::inherit());
    match command.status() {
        Ok(_) => exit(0),
        Err(_) => {
            println!("{{}}");
            exit(0);
        }
    }
}
