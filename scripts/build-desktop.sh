#!/bin/sh
set -eu
TASK_TRACE_REPO=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
exec python3 - "$TASK_TRACE_REPO" "$@" <<'PY'
import argparse
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
import uuid

root = Path(sys.argv[1]).resolve()
parser = argparse.ArgumentParser(description="构建 Task Trace 原生 macOS 应用；不会启动应用或更改 hooks。")
parser.add_argument("--universal", action="store_true", help="同时编译 Apple 芯片与 Intel 版本（发布用）")
options = parser.parse_args(sys.argv[2:])
if platform.system() != "Darwin":
    raise SystemExit("原生桌面应用需要在 macOS 上构建。")
if sys.version_info < (3, 9):
    raise SystemExit("需要 Python 3.9 或更新版本。")
sources = sorted((root / "desktop/Sources/TaskTraceDesktop").glob("*.swift"))
if not sources:
    raise SystemExit("尚未找到 desktop/Sources/TaskTraceDesktop 下的 Swift 源码。")
arch = platform.machine()
if arch not in ("arm64", "x86_64"):
    raise SystemExit("尚不支持此构建架构：" + arch)
runtime = root / ".runtime/desktop"
runtime.mkdir(parents=True, exist_ok=True)
stage = Path(tempfile.mkdtemp(prefix="build-", dir=str(runtime)))
app = stage / "Task Trace.app"
contents = app / "Contents"
executable = contents / "MacOS/TaskTraceDesktop"
resources = contents / "Resources"
backend = resources / "companion"
target = runtime / app.name
bundle_id = "local.tasktrace.desktop"
try:
    executable.parent.mkdir(parents=True)
    backend.mkdir(parents=True)
    # Compile directly so building this dependency-free app does not require SwiftPM.
    # TASK_TRACE_SDK lets a developer select an SDK matching their installed compiler.
    configured_sdk = os.environ.get("TASK_TRACE_SDK")
    default_sdk = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk")
    if configured_sdk:
        sdk = Path(configured_sdk).expanduser().resolve()
    elif default_sdk.is_dir():
        sdk = default_sdk.resolve()
    else:
        sdk = Path(subprocess.check_output(
            ["/usr/bin/xcrun", "--sdk", "macosx", "--show-sdk-path"], text=True).strip())
    if not sdk.is_dir():
        raise SystemExit("找不到 macOS SDK：" + str(sdk))
    compiler = subprocess.check_output(["/usr/bin/xcrun", "--find", "swiftc"], text=True).strip()
    arches = ["arm64", "x86_64"] if options.universal else [arch]
    print("正在构建原生桌面应用（%s，SDK %s）…" % (" + ".join(arches), sdk.name), flush=True)
    slices = []
    for target_arch in arches:
        output = stage / ("TaskTraceDesktop-" + target_arch)
        subprocess.run([compiler, "-target", target_arch + "-apple-macos14.0", "-sdk", str(sdk),
                        "-parse-as-library", "-O", "-module-name", "TaskTraceDesktop",
                        "-module-cache-path", str(runtime / ("module-cache-" + target_arch)),
                        *map(str, sources), "-o", str(output)], check=True)
        slices.append(str(output))
    if len(slices) == 1:
        shutil.move(slices[0], executable)
    else:
        subprocess.run(["/usr/bin/lipo", "-create", *slices, "-output", str(executable)], check=True)
        for path in slices:
            os.unlink(path)
    runtime_files = ["companion.py", "codex_bridge.py", "collector.py", "events.py", "harnesses.py",
                     "mainstream_adapters.py", "hook_context.py", "titles.py", "heuristics.py",
                     "summary_contract.py", "summary_bridge.py", "prompts/trace-summary.md",
                     "prompts/checkpoint-brief.md", "checkpoint.py", "importers.py", "origins.py",
                     "capabilities.py", "background.py", "trace_checkpoint.py",
                     "harness_config.py", "runtime.py", "checkpoint_command.py", "extra_harnesses.py", "gates.py", "portable.py",
                     "integrations/opencode-task-trace.js", "integrations/amp-task-trace.ts",
                     "server.py", "settings.py", "store.py", "summarizer.py",
                     "public/companion.html", "assets/icon.svg"]
    for relative in runtime_files:
        source = root / "plugins/task-trace" / relative
        if not source.is_file():
            raise SystemExit("缺少后端运行文件：" + str(source))
        destination = backend / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    # A build id, so the app can tell a service left over from an older build.
    import uuid
    (backend / "BUILD").write_text(uuid.uuid4().hex + "\n")
    # Every module the service and hooks import must be in the bundle.
    subprocess.run([sys.executable, "-c", "import companion, collector, events, importers, hook_context, "
                    "trace_checkpoint, background, harness_config, runtime, checkpoint_command, summary_bridge"],
                   cwd=str(backend), check=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    metadata = {
        "CFBundleIdentifier": bundle_id,
        "CFBundleName": "Task Trace",
        "CFBundleDisplayName": "Task Trace",
        "CFBundleExecutable": "TaskTraceDesktop",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "0.7.0",
        "CFBundleVersion": "7",
        "LSMinimumSystemVersion": "14.0",
        "LSUIElement": True,
        "NSHighResolutionCapable": True,
        "NSPrincipalClass": "NSApplication",
    }
    icon = root / "desktop/Resources/AppIcon.icns"
    if icon.is_file():
        shutil.copy2(icon, resources / icon.name)
        metadata["CFBundleIconFile"] = icon.name
    with (contents / "Info.plist").open("wb") as handle:
        plistlib.dump(metadata, handle)
    subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", str(app)], check=True)
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(app)], check=True)
    previous = None
    if target.exists() or target.is_symlink():
        if target.is_symlink():
            raise SystemExit("构建目标是符号链接，已停止以免覆盖其他应用。")
        with (target / "Contents/Info.plist").open("rb") as handle:
            if plistlib.load(handle).get("CFBundleIdentifier") != bundle_id:
                raise SystemExit("构建目标已有其他应用，未覆盖。")
        previous = runtime / ("previous-" + uuid.uuid4().hex + ".app")
        target.rename(previous)
    try:
        app.rename(target)
    except BaseException:
        if previous is not None:
            previous.rename(target)
        raise
    if previous is not None:
        shutil.rmtree(previous)
    print("已构建：" + str(target))
finally:
    shutil.rmtree(stage, ignore_errors=True)
PY
