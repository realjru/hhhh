# Windows 和 Linux 版

Linux 版随 Release 发布；Windows 版代码和构建都在仓库里，但在 Windows 上实测之前不发布（每次 Release 构建会把安装包留在 Actions 的 artifact 里）。`cross/` 里是 Windows/Linux 版：Tauri 桌面窗口 + 托盘图标，和 macOS 版共用同一个后台服务和 hooks；安装包自带 Python（python-build-standalone）和 hook 启动器 `tasktrace-hook`，数据在 `%APPDATA%\TaskTrace`（Windows）、`~/.local/share/tasktrace`（Linux）。

## 已验证

- Linux（Ubuntu 22.04，arm64，本机 Colima 虚拟机里的干净容器，2026-11-23）：构建 `hhhh_0.7.0_arm64.deb` 和 `.AppImage`；安装 deb 后服务用自带的 Python 启动；开启 Claude Code hooks；5 轮事件进入列表，第一轮注入任务卡；AI 提交的三次更新被接受，路径里有一次转向；默认只保存提问；窗口在虚拟显示器里正常画出；关闭 hooks 后配置复原。
- Linux x64（GitHub Actions 构建的 `hhhh_0.7.0_amd64.deb`，本机 x64 模拟环境里的干净 Ubuntu 22.04，2026-11-24）：同一套流程全部通过，窗口也正常画出。
- AppImage（2026-11-24）：`build-8` 及更早的 AppImage 里服务起不来，因为 AppImage 的启动器把 `PYTHONHOME`、`LD_LIBRARY_PATH` 指向包内，自带的 Python 找不到自己的标准库。`main.rs` 现在对它启动的程序清掉这些变量；修复后的程序在 AppImage 自己的启动器下（arm64，本机）服务正常启动，开启 hooks、注入任务卡、提交更新、关闭 hooks 都通过。AppImage 不带显卡相关的库，需要系统里有 `libwayland-client`、`libEGL`、`libgbm`、`libGLESv2`（有桌面的系统都有）。
- 后端测试在 Linux 上全部通过（临时目录不能在 `/tmp` 下，CI 里已设置 `TMPDIR`）。
- 界面（`cross/ui`）在浏览器里用演示数据跑过列表、卡片、路径展开，无脚本错误。

## 未验证

- Windows 真机或虚拟机：GitHub Actions 能构建出安装包，但还没有在 Windows 上安装运行过。
- Windows 上除 Claude Code（Git Bash）外，AI 通过文件提交任务卡更新（`trace_checkpoint.py --file`），未在真实宿主里跑过。

## 构建

```sh
python3 cross/prepare.py --target x86_64-unknown-linux-gnu   # Windows: x86_64-pc-windows-msvc
cd cross && npm install && npx tauri build --target x86_64-unknown-linux-gnu
```

Linux 另需 `libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev patchelf`。Release 工作流（推送 `v*` 标签或手动运行）会构建三个系统；发布的只有 macOS 和 Linux。

Windows 实测通过后加进 README 的段落：

### Windows

从 Releases 下载 `…-setup.exe`（或 `.msi`）运行。安装包没有代码签名，SmartScreen 提示“Windows 已保护你的电脑”时，点 **更多信息 → 仍要运行**。

### Windows / Linux 从源码构建

需要 Rust、Node.js 22 和 Python 3；Linux 另需 `libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev`。

```sh
python3 cross/prepare.py --target x86_64-unknown-linux-gnu   # Windows: x86_64-pc-windows-msvc
cd cross && npm install && npx tauri build --target x86_64-unknown-linux-gnu
```


