# Task Trace · 任务脉络

Task Trace 0.7 是原生 macOS 任务组件，帮你在多个 AI 编程工具、项目和会话之间切换时，快速接上之前的工作。每个会话是一项任务，展开后回答三件事：**为什么做、做到哪里、接下来做什么**。

- **覆盖本机所有项目与工具，无需逐个配置。** 自动发现并只读读取 Codex（CLI 与 Desktop）、Claude Code、GitHub Copilot 应用、Gemini CLI 的本地会话记录，历史会话也会出现。安装 hooks 后获得实时状态（Codex 已接入；Claude Code、Gemini CLI、Cursor、OpenCode 可在设置中一键安装）。各工具具体能做到什么、哪些经过实测，见[接入说明](docs/harnesses.md)。
- **短任务名。** 由会话里的 AI 起名词短语式短名（如“离线导出”）；尚未归纳时用宿主自己的会话标题，再不行才用首个请求的暂定名，并以斜体灰字标明。可手动改名；主题明显变化时提示改名，从不覆盖你的命名。设置中可改为始终使用原会话标题。
- **任务详情。** 目标、当前进展、下一步；工作项按进行中 / 受阻 / 待做排列，已完成和放弃的项折叠；个人便签只有你能修改。
- **执行路径。** 类似 git log，用不同颜色的点区分：橙色为决定（被替代的划掉，并标出改成了什么），绿色为里程碑，紫色为转向，红色为问题或返工，灰色为进展，蓝色空心圈为尚未归纳的新进展。点开某一轮可看到当时的原文；可跳回原会话（会话级，详见下文）。
- **记录密度。** 每一轮都会立即生成一个点，未读的新进展不会因为还没归纳而消失。你读过的、分量不重的普通记录会合并成一条可展开的“N 条进展”；决定、里程碑、转向、问题、固定或手改的记录保留。

## AI 归纳怎样工作

最重要的工作，即归纳关键决定、整合执行状态、随任务推进修正，由**正在做这件事的 AI** 完成，不另起模型重读会话。实时接入的工具在你每次发送消息时，把一张简短的任务卡和规则交给当前 AI；AI 在最终回复前用一条命令提交增量更新。规则由代码执行，而不只是写在提示词里：

- 只有用户采纳、已实施或已验证的选择才能记为决定，讨论中的方案不算；
- 改变选择要引用并替代旧决定，旧决定保留理由；
- 标记完成需要依据，重开已完成的项需要返工原因；
- 主题转向以紫色点标出，名称随之更新或提示改名。

详见[归纳契约](docs/summary-contract.md)与[完整提示词](plugins/task-trace/prompts/trace-summary.md)。真实多轮评测见[评测记录](docs/trace-evaluation.md)。

Task Trace 自己不启动任何模型。任务卡只有两种来源：被监听的会话里正在工作的 AI，以及你的手动修改。默认为所有任务维护任务卡；也可以在设置里改成只维护**固定**的任务，其余会话只列出，不注入任何内容。手动改过的名称、目标、进展、下一步、工作项文字和路径点会被“固定”（鼠标移上去显示锁形开关，可随时取消或开启）；交给 AI 的任务卡里，这些内容用 `<fixed>…</fixed>` 标出，AI 不会改写。各部分都可以双击编辑。

## 安装

支持 macOS 14 或更新版本（Apple 芯片和 Intel 都可以）。

后台服务和 hooks 需要 Python 3.9+。macOS 自带的 `/usr/bin/python3` 要先装 Apple 命令行工具才能用：在终端运行 `xcode-select --install`；也可以用 Homebrew 安装 python。没有 Python 时，应用会提示，hooks 会直接跳过，不会影响你的 AI 工具。

### 方式一：下载应用（推荐）

1. 从 Releases 下载 `Task-Trace-<版本>.dmg`（或 `.zip`），把 Task Trace 拖进“应用程序”。
2. 应用没有用 Apple 开发者证书签名。第一次打开时如果 macOS 提示“无法验证开发者”，在“应用程序”里**右键 Task Trace → 打开 → 打开**；之后就能正常打开。也可以在“系统设置 → 隐私与安全性”里点“仍要打开”。

### 方式二：Homebrew

```sh
brew tap <OWNER>/tap
brew install --cask --no-quarantine task-trace
```

`--no-quarantine` 让 macOS 不拦截这个未签名的应用；不加的话，第一次打开同样右键 → 打开。

### 方式三：从源码构建

需要 Swift 编译器（Apple 命令行工具即可），不下载第三方依赖。

```sh
git clone <仓库地址> && cd <仓库目录>
sh scripts/install-desktop.sh
open "$HOME/Applications/Task Trace.app"
```

安装到 `~/Applications/Task Trace.app`，替换前会备份旧版。发布用的安装包由 `sh scripts/package-release.sh --url-base <Releases 下载地址>` 生成（通用二进制的 DMG、ZIP、Homebrew cask 和校验值，放在 `dist/`）。

### 第一次打开

先选语言，再为本机检测到的 AI 工具安装 hooks（每个工具会改哪个文件都会列出，改前备份）。hooks 指向数据目录里的程序副本，移动或删除应用、源码都不会让它们失效；Task Trace 出任何问题时 hooks 直接放行，不会拦住你的 AI 工具。

用菜单栏图标或 **Control–Option–T** 显示或隐藏窗口；菜单栏里可以开关“启用任务卡更新”（关闭时图标变成虚线）。

### 卸载

先在 **设置 → 存储 → 卸载 Task Trace…** 里移除所有工具的 hooks（可选同时删除本机数据），应用会自动移到废纸篓。直接删除应用不会移除各工具里的 hooks（它们会跳过，但会一直留在配置里）。

## 数据

- 数据保存在 `~/Library/Application Support/TaskTrace`。升级前自动完整备份到 `backups/`；0.7 的结构迁移只增加字段、不删除行（`before-schema-v3-*.sqlite3` 可直接恢复）。
- 读取各工具会话记录时只读，不修改宿主文件。
- 脚本运行（`codex exec`、`claude -p`）、子代理、第三方程序驱动的会话、宿主内部请求、临时目录和空会话默认隐藏，不删除，可随时显示。

## 构建与检查

```sh
sh scripts/build-desktop.sh
python3 -m unittest discover -s plugins/task-trace/tests
python3 -m unittest discover -s tests
python3 tests/real_harness/run_eval.py --out .runtime/eval/<新目录>   # 真实宿主多轮评测，会消耗模型额度
```

[桌面使用说明](docs/desktop.md)介绍窗口、数据与后端生命周期。
