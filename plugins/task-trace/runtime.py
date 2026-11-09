"""A stable copy of the hook-side code, independent of where the app or repo lives.

Harness hooks run a command long after installation. If that command pointed
into the app bundle or a source checkout, moving or deleting either would
silently break capture. The service therefore keeps its own copy under the
data directory and refreshes it whenever the shipped files change.
"""
import hashlib
import os
from pathlib import Path
import shutil
import time

SOURCE = Path(__file__).resolve().parent
# The folder name matters: hook ownership is recognised by ".../task-trace/collector.py".
NAME = "task-trace"
INCLUDE = ("*.py", "prompts/*.md", "integrations/*.js", "integrations/*.ts")
PYTHONS = ("/usr/bin/python3", "/Library/Developer/CommandLineTools/usr/bin/python3",
           "/opt/homebrew/bin/python3", "/usr/local/bin/python3")


def runtime_dir(data_dir):
    return Path(data_dir).expanduser().resolve() / "runtime" / NAME


def _files(root):
    for pattern in INCLUDE:
        for path in sorted(root.glob(pattern)):
            if path.is_file() and "__pycache__" not in path.parts:
                yield path.relative_to(root)


def _manifest(root):
    digest = hashlib.sha256()
    for relative in _files(root):
        digest.update(str(relative).encode() + b"\0" + (root / relative).read_bytes())
    return digest.hexdigest()


def sync(data_dir, source=SOURCE):
    """Make the runtime copy match ``source``; return its directory."""
    target = runtime_dir(data_dir)
    if source.resolve() == target:
        return target
    wanted = _manifest(source)
    stamp = target / ".manifest"
    if stamp.is_file() and stamp.read_text().strip() == wanted:
        return target
    staging = target.with_name(".%s-%d" % (NAME, os.getpid()))
    if staging.exists():
        shutil.rmtree(staging)
    for relative in _files(source):
        destination = staging / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / relative, destination)
    (staging / ".manifest").write_text(wanted)
    previous = None
    if target.exists():
        previous = target.with_name(".%s-old-%d" % (NAME, int(time.time() * 1000)))
        target.rename(previous)
    staging.rename(target)  # Hooks see either the old or the new copy, never a mix.
    if previous is not None:
        shutil.rmtree(previous, ignore_errors=True)
    return target


def python_launcher():
    """A stable interpreter path for hook commands (not a framework-internal binary)."""
    # The Windows/Linux app ships its own Python and says where it is.
    if os.environ.get("TASK_TRACE_PYTHON"):
        return os.environ["TASK_TRACE_PYTHON"]
    import sys
    if sys.platform != "darwin":
        return sys.executable
    import subprocess
    for candidate in PYTHONS:
        if candidate.startswith("/usr/bin/"):
            # Only a stub until the Command Line Tools are installed.
            try:
                if subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True, timeout=5).returncode != 0:
                    continue
            except (OSError, subprocess.SubprocessError):
                continue
        if os.access(candidate, os.X_OK):
            return candidate
    import sys
    return sys.executable
