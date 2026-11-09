#!/usr/bin/env python3
"""Put what the Windows/Linux app ships with into src-tauri/resources:

  companion/   the Python backend (same file set as the hooks' runtime copy) + BUILD id
  bin/         tasktrace-hook, the fail-open hook launcher (built with cargo)
  python/      a standalone CPython for the target (python-build-standalone), unless --no-python

  python3 cross/prepare.py --target x86_64-pc-windows-msvc
  python3 cross/prepare.py --target x86_64-unknown-linux-gnu
"""
import argparse
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "task-trace"
RESOURCES = Path(__file__).resolve().parent / "src-tauri" / "resources"
# Standalone CPython builds (https://github.com/astral-sh/python-build-standalone).
PYTHON_RELEASE = os.environ.get("TASK_TRACE_PYTHON_RELEASE", "20241016")
PYTHON_VERSION = os.environ.get("TASK_TRACE_PYTHON_VERSION", "3.12.7")


def companion():
    sys.path.insert(0, str(PLUGIN))
    from runtime import INCLUDE  # The same files the hooks' runtime copy uses.
    target = RESOURCES / "companion"
    shutil.rmtree(target, ignore_errors=True)
    for pattern in INCLUDE:
        for path in PLUGIN.glob(pattern):
            destination = target / path.relative_to(PLUGIN)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
    (target / "BUILD").write_text(uuid.uuid4().hex + "\n")
    print("companion:", sum(1 for _ in target.rglob("*") if _.is_file()), "files")


def hook(target_triple):
    cargo = shutil.which("cargo") or "cargo"
    args = [cargo, "build", "--release", "--manifest-path", str(ROOT / "cross" / "hook" / "Cargo.toml")]
    if target_triple:
        args += ["--target", target_triple]
    subprocess.run(args, check=True)
    folder = ROOT / "cross" / "hook" / "target" / (target_triple or "") / "release"
    name = "tasktrace-hook.exe" if "windows" in (target_triple or sys.platform) else "tasktrace-hook"
    (RESOURCES / "bin").mkdir(parents=True, exist_ok=True)
    shutil.copy2(folder / name, RESOURCES / "bin" / name)
    print("hook launcher:", RESOURCES / "bin" / name)


def python(target_triple):
    target = RESOURCES / "python"
    shutil.rmtree(target, ignore_errors=True)
    url = ("https://github.com/astral-sh/python-build-standalone/releases/download/%s/cpython-%s+%s-%s-install_only.tar.gz"
           % (PYTHON_RELEASE, PYTHON_VERSION, PYTHON_RELEASE, target_triple))
    local = os.environ.get("TASK_TRACE_PYTHON_ARCHIVE")  # A pre-downloaded archive (offline builds).
    if local:
        data = Path(local).read_bytes()
    else:
        print("downloading", url)
        for attempt in range(4):
            try:
                with urllib.request.urlopen(url, timeout=300) as response:
                    data = response.read()
                break
            except OSError as error:
                if attempt == 3:
                    raise
                print("retrying after", error)
                time.sleep(5 * (attempt + 1))
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        archive.extractall(RESOURCES)  # The archive's top folder is "python/".
    # Installers do not reliably keep symlinks (bin/python3 -> python3.12): store real files.
    for link in sorted((p for p in target.rglob("*") if p.is_symlink()), key=lambda p: -len(p.parts)):
        real = link.resolve()
        link.unlink()
        if real.is_dir():
            shutil.copytree(real, link, symlinks=False)
        elif real.is_file():
            shutil.copy2(real, link)
    print("python:", target)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--target", help="Rust target triple, e.g. x86_64-pc-windows-msvc")
    parser.add_argument("--no-python", action="store_true", help="use the system Python (development builds)")
    options = parser.parse_args()
    RESOURCES.mkdir(parents=True, exist_ok=True)
    companion()
    hook(options.target)
    if options.no_python:
        (RESOURCES / "python").mkdir(exist_ok=True)
        (RESOURCES / "python" / "README.txt").write_text("No bundled Python in this build; the system python3 is used.\n")
    else:
        python(options.target or "")


if __name__ == "__main__":
    main()
