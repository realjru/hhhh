# Windows 和 Linux 版（暂存，未发布）

MVP 只发布 macOS。`cross/` 里是 Windows/Linux 版：Tauri 桌面窗口 + 托盘图标，和 macOS 版共用同一个后台服务和 hooks；安装包自带 Python（python-build-standalone）和 hook 启动器 `tasktrace-hook`，数据在 `%APPDATA%\TaskTrace`（Windows）、`~/.local/share/tasktrace`（Linux）。

## 已验证

- Linux（Ubuntu 22.04，arm64 容器）：构建 `.deb`/`.AppImage`，安装后启动服务、开启 Claude Code hooks、hook 事件进入列表并注入任务卡、AI 用 heredoc 提交更新、关闭 hooks 后配置复原。
- 界面（`cross/ui`）在浏览器里用真实数据副本跑过列表、卡片、设置，无脚本错误。

## 未验证

- Windows 真机；x64 Linux（由 GitHub Actions 构建）。
- Windows 上除 Claude Code（Git Bash）外，AI 通过文件提交任务卡更新（`trace_checkpoint.py --file`），未在真实宿主里跑过。

## 构建

```sh
python3 cross/prepare.py --target x86_64-unknown-linux-gnu   # Windows: x86_64-pc-windows-msvc
cd cross && npm install && npx tauri build --target x86_64-unknown-linux-gnu
```

Linux 另需 `libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev patchelf`。GitHub Actions 里手动运行 Release 并勾选 “cross” 会一并构建（不随标签发布）。

上线时恢复的 README 段落：

### Windows

从 Releases 下载 `…-setup.exe`（或 `.msi`）运行。安装包没有代码签名，SmartScreen 提示“Windows 已保护你的电脑”时，点 **更多信息 → 仍要运行**。

### Linux

- `.deb`（Ubuntu、Debian）：`sudo apt install ./Task.Trace_<版本>_amd64.deb`，然后从应用菜单打开 Task Trace。
- `.AppImage`：`chmod +x Task.Trace_*.AppImage && ./Task.Trace_*.AppImage`。

托盘图标需要桌面环境支持状态栏图标（GNOME 需装 AppIndicator 扩展）；没有托盘时，关闭窗口会退出到后台，重新打开应用即可。

### Windows / Linux 从源码构建

需要 Rust、Node.js 22 和 Python 3；Linux 另需 `libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev`。

```sh
python3 cross/prepare.py --target x86_64-unknown-linux-gnu   # Windows: x86_64-pc-windows-msvc
cd cross && npm install && npx tauri build --target x86_64-unknown-linux-gnu
```

推送 `v*` 标签时，`.github/workflows/release.yml` 会构建三个系统的安装包并发布到 Releases。

