"""What differs between macOS, Linux and Windows, in one place.

The rest of Task Trace calls these instead of Unix-only modules (fcntl, os.fchmod,
directory fsync, /usr/bin/open), so the same code runs on all three systems.
"""
import os
from pathlib import Path
import shlex
import subprocess
import sys

WINDOWS = os.name == "nt"
MACOS = sys.platform == "darwin"


def default_data_dir():
    """Where records, settings and the hooks' runtime copy live."""
    if MACOS:
        return Path.home() / "Library" / "Application Support" / "TaskTrace"
    if WINDOWS:
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "TaskTrace"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "tasktrace"


def lock(handle, blocking=True):
    """An exclusive lock on an open file; False when non-blocking and already held."""
    if WINDOWS:
        import msvcrt
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            if blocking:
                raise
            return False
    import fcntl
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        return True
    except BlockingIOError:
        return False


def fsync_dir(path):
    """Persist a rename in a directory (not possible, nor needed, on Windows)."""
    if WINDOWS:
        return
    fd = os.open(str(path), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def copy_mode(fd, path):
    if hasattr(os, "fchmod"):
        import stat
        os.fchmod(fd, stat.S_IMODE(Path(path).stat().st_mode))


def quote(parts):
    """A command line for the host's shell."""
    return subprocess.list2cmdline([str(p) for p in parts]) if WINDOWS else " ".join(shlex.quote(str(p)) for p in parts)


def open_url(url):
    if MACOS:
        subprocess.run(["/usr/bin/open", url], check=True, timeout=10)
    elif WINDOWS:
        os.startfile(url)  # noqa: the documented way to open a URL with its handler
    else:
        subprocess.run(["xdg-open", url], check=True, timeout=10)


def open_terminal(command, scratch):
    """Run a resume command in a new terminal window."""
    scratch = Path(scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    if MACOS:
        import tempfile, time
        for old in scratch.glob("*.command"):
            if time.time() - old.stat().st_mtime > 3600:
                old.unlink()
        handle, path = tempfile.mkstemp(prefix="resume-", suffix=".command", dir=str(scratch))
        with os.fdopen(handle, "w", encoding="utf-8") as script:
            script.write("#!/bin/zsh -l\n" + command + "\n")
        os.chmod(path, 0o700)
        subprocess.run(["/usr/bin/open", "-a", "Terminal", path], check=True, timeout=10)
        return
    if WINDOWS:
        subprocess.Popen(["cmd.exe", "/c", "start", "", "cmd.exe", "/k", command], close_fds=True)
        return
    for terminal in (["x-terminal-emulator", "-e"], ["gnome-terminal", "--"], ["konsole", "-e"], ["xterm", "-e"]):
        try:
            subprocess.Popen(terminal + ["sh", "-lc", command + "; exec $SHELL"], start_new_session=True)
            return
        except FileNotFoundError:
            continue
    raise ValueError("No terminal program found (x-terminal-emulator, gnome-terminal, konsole or xterm).")


def end_process_group(process, force=False):
    if hasattr(os, "killpg"):
        import signal
        os.killpg(process.pid, signal.SIGKILL if force else signal.SIGTERM)
    else:
        process.kill() if force else process.terminate()
