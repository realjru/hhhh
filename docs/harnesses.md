# 接入不同的 AI 编程工具

Task Trace 0.7 用两条互补的通道覆盖本机所有项目，不需要逐个告诉它“我用哪些工具”：

1. **会话记录读取（自动）**：本地服务启动后自动发现本机已有的会话存储，只读、增量地读取，把每个会话变成一项任务。历史会话也会出现；它们在首次读取前已经发生，因此标为已读，只有之后的新进展才算未读。
2. **实时 hooks（可选，一次性安装）**：把采集器挂到宿主的 hooks 上，获得实时运行状态，并让**会话里正在工作的 AI** 在每轮结束前顺手更新任务卡（见[归纳契约](summary-contract.md)）。

两条通道使用相同的身份：Codex 的 `turn_id`、Claude Code 的 `promptId`/`prompt_id`。同一轮无论从哪条通道到达，都只形成一个路径点；hooks 已经送达的工具结果不会再从会话文件重复导入。

## 能力与验证状态

“已实测”指在本机用真实宿主或真实本地数据验证过；“仅格式测试”指只用公开文档对应的载荷样例做了自动测试，**不等于**在该宿主里实际跑通。

| 工具 | 会话记录读取 | 实时 hooks | 会话内 AI 更新任务卡 | 跳回原会话 | 验证状态 |
| --- | --- | --- | --- | --- | --- |
| Codex（CLI / Codex Desktop） | `~/.codex/sessions/**/rollout-*.jsonl`；标题读 `state_5.sqlite`、`session_index.jsonl` | `~/.codex/hooks.json`（已安装） | 支持 | 会话级：`codex://threads/<id>` 打开 Codex Desktop；或 `codex resume <id>` | 已实测：真实数据读取、hooks 采集、多轮真实模型检查点 |
| Claude Code | `~/.claude/projects/*/<session>.jsonl`（宿主自己的 AI 标题、回顾） | `~/.claude/settings.json`（设置中一键安装） | 支持（`UserPromptSubmit` 注入；`PreToolUse` 预先放行检查点命令） | 会话级：在终端运行 `claude --resume <id>` | 已实测：真实会话记录读取、hooks 送达，会话内 AI 更新任务卡在日常使用中实测（2026-11-01 至 11-09 共 25 次更新被应用） |
| Gemini CLI | `~/.gemini/tmp/<project>/chats/session-*.jsonl` | `~/.gemini/settings.json` | 支持（`BeforeAgent`） | 无 | 读取用本机一份真实文件验证；hooks 与 AI 更新经协议转换代理用 DeepSeek 实测（2026-11-14） |
| Cursor | 未实现（本机未安装） | `~/.cursor/hooks.json` | 支持（`sessionStart`） | 无 | 仅格式测试 |
| OpenCode | 未实现（本机未安装） | 插件 `~/.config/opencode/plugins/task-trace.js` | 支持（experimental 接口） | 无 | 仅格式测试 |

| Qwen Code、CodeBuddy Code | 未实现 | 与 Claude Code 同格式：`~/.qwen/settings.json`、`~/.codebuddy/settings.json` | 支持（`UserPromptSubmit` 注入）；CodeBuddy 的工具调用前 hook 预先放行更新命令 | 无 | 见下方“容器实测” |
| Devin（CLI / Desktop，原 Windsurf 的继任者） | 未实现 | `~/.config/devin/config.json` 的 `hooks`（Claude Code 格式）。Devin 默认也运行 Claude Code 的 hooks：装了 Devin 自己的 hooks 时，采集器忽略这一份，否则记为 Devin | 支持（`UserPromptSubmit`） | 无 | 按文档，未实测 |
| GitHub Copilot CLI | 未实现 | 独立文件 `~/.copilot/hooks/task-trace.json`（`version: 1`，驼峰事件名） | 支持（`userPromptSubmitted`，1.0.65 起其输出进入模型）；`preToolUse` 预先放行更新命令 | 无 | 用 DeepSeek 实测（2026-11-14） |
| Cline（VS Code 插件） | 未实现 | 每个事件一个可执行脚本，写入 `~/Documents/Cline/Hooks/`（macOS 会询问一次是否允许访问“文稿”）；同名的非 Task Trace 脚本不覆盖。Cline CLI 不再支持，以前写进 `~/.cline/hooks/` 的脚本在修复时删除 | 支持（`UserPromptSubmit` 的 `contextModification`） | 无 | 未实测 |
| Kiro | 未实现 | 独立文件 `~/.kiro/hooks/task-trace.json`（CLI v3 / IDE 1.0；v2 的 agent 配置未支持） | 支持（纯文本输出） | 无 | 按文档与社区观测，未实测 |
| Trae | 未实现 | `~/.trae/hooks.json`；需要在 Trae 设置里打开 Hooks | 支持 | 无 | 按文档，未实测 |
| JetBrains Junie | 未实现 | `~/.junie/config.json`；部分事件不带会话标识，沿用同一 Junie 进程上次的；项目目录取 `project_path`（它的 `cwd` 是 `~/.junie`） | 支持（需要 Junie 26.11+） | 无 | 用 DeepSeek 实测（2026-11-14） |
| Amp | 未实现 | 插件 `~/.config/amp/plugins/task-trace.ts`（Amp 没有 hooks，只有插件） | 支持（`agent.start` 追加消息） | 无 | 按插件 API 文档，未实测 |
| Kilo Code | 未实现 | 插件 `~/.config/kilo/plugin/task-trace.js`（OpenCode 分支，复用 OpenCode 插件） | 支持 | 无 | 按文档，未实测 |

不列出的工具：Aider、Zed 没有 hooks；Cline CLI 会运行 hooks，但不把输出交给模型（cline/cline#14963）；Factory Droid 的交互界面必须登录 Factory 账号才能验证，脚本模式 `droid exec` 不触发发消息的 hook（2026-11-15 取消支持：仍装着的 hooks 被调用时直接放行、不记录，“卸载 Task Trace”会移除它们）；iFlow CLI 实测任何 hook 的输出都不会进入模型上下文；Windsurf（旧版 Cascade）、Augment、Crush、Goose 的 hooks 不能把内容加进 AI 的上下文，会话 AI 收不到任务卡，无法维护卡片。OpenCode 2.x 换了新的插件接口，旧接口插件在 2.x 中是否仍被加载尚未确认。

**设置 → AI 工具**只列出会话 AI 能维护任务卡的工具，每个右侧一个开关：

- 打开：先检测本机是否安装了该工具，找不到就不启用并说明原因；找到后把 hooks 合并进它的配置文件（先备份，只添加 Task Trace 的条目，不更改宿主的信任设置）。Codex 还需要在 Codex 里运行 `/hooks` 信任一次。
- 关闭：只移除 Task Trace 的 hooks（先备份），之后只读取会话记录。
- “重新检测”：装了新工具之后重新查找。
- “添加其他工具…”：给出采集命令和 inbox 目录，用于列表里没有的工具。
- 首次打开时会弹出一次窗口，列出检测到的工具和每个要改的文件，点“全部安装”即可。

### hooks 写进去了，是否真的会运行

写进配置不等于会运行。每个工具按它自己的开关检测（`plugins/task-trace/gates.py`），在「AI 工具」一栏显示为“已停用”或“待启用”，鼠标移到标签上能看到原因和检查了哪个文件：

| 工具 | 已停用 | 待启用（需要批准） |
| --- | --- | --- |
| Claude Code | `~/.claude/settings.json` 的 `disableAllHooks`；托管配置 `/Library/Application Support/ClaudeCode/managed-settings.json`（及 `.d/`）里的 `disableAllHooks` 或 `allowManagedHooksOnly` | 无全局批准；交互会话需要先信任文件夹（按文件夹，不在这一栏判断） |
| Codex | `~/.codex/config.toml` 的 `[features] hooks = false`；`[hooks.state."…"] enabled = false` | 没有 `trusted_hash`；内容改过后需要重新信任（由 Codex 自己的 `hooks/list` 判断，每 10 分钟一次） |
| Gemini CLI | `hooksConfig.enabled = false`；`hooksConfig.disabled` 包含 Task Trace 的命令 | 无全局批准；不受信任的文件夹跳过所有 hooks（按文件夹） |
| Qwen Code | `~/.qwen/settings.json` 的 `disableAllHooks` | 无（用户级 hooks 不受文件夹信任影响） |
| CodeBuddy | `disableAllHooks` 或 `allowManagedHooksOnly`（`settings.json`、`settings.local.json`） | 无 |
| GitHub Copilot CLI | Task Trace 的 hooks 文件或 `~/.copilot/settings.json` 里的 `disableAllHooks`（后者的范围在官方文档与实测之间有出入） | 无（用户级 hooks 不需要批准） |
| OpenCode | 配置里 `plugins` 用 `-task-trace`、`-*` 停掉（后写的条目优先） | 无 |
| Cline | 插件的“启用 hooks”开关：`~/.cline/data/globalState.json` 的 `hooksEnabled = false` | 无 |
| Kiro | Task Trace 的 hooks 条目 `enabled = false` | 无 |
| Trae | — | hooks 默认关闭，要在 Trae 设置里手动启用；这个开关存放位置无法读取，显示“需在 Trae 中启用”，收到过事件后视为已启用 |
| Cursor、Devin、JetBrains Junie、Amp、Kilo Code | 没有可读取的开关（Amp 只能用环境变量 `PLUGINS=off`，Kilo 只能用 `KILO_PURE=1`） | 无 |

任何工具都同时显示“上次 trace”：hooks 最近一次真正送来事件的时间，这是是否在运行的最终依据。

### 容器实测（2026-11-02）

在一次性的 Linux 容器里（`tests/container_lab/`，Colima + Docker）用 Task Trace 自己的安装逻辑为每个工具写入 hooks，再用工具的真实 CLI 运行。能用自定义 API Key 的工具用 DeepSeek 跑真实对话；其余只能测到登录前。

| 工具 | 结果 |
| --- | --- |
| Qwen Code、OpenCode、Kilo Code | **完整通过**：hooks 触发，轮次与回复记下，任务卡送到模型，模型提交的更新被应用（名称、现状、路径点） |
| Cline（CLI） | 记录会话与回复通过；CLI 的 hooks 都在后台运行、输出不进入模型，因此 CLI 里 AI 维护不了任务卡（VS Code 插件版可以，容器里无法测试）（2026-11-15 取消支持） |
| Factory Droid | hooks 触发、载荷正确（`exec` 模式不发提示词事件）；交互界面即使用自带 Key 也必须先登录 Factory，未能测完整一轮（2026-11-15 取消支持） |
| CodeBuddy Code | 登录前 hooks 已触发，载荷正确；需要腾讯账号才能测完整一轮 |
| Gemini CLI、Cursor、GitHub Copilot CLI、Devin、Kiro、Junie、Amp | 都在登录前退出、不触发任何 hook；只验证了写入与移除（其中 Copilot CLI、Junie、Gemini CLI 后来用 DeepSeek 跑通，见下方 11-14 的记录） |
| Codex | 容器里需要放行 hook 信任；已在本机真实验证过 |
| 全部 14 个 | 写入、重复写入（更新）、移除都通过：移除后配置与写入前一致（工具自己写入的键除外）；Task Trace 自有文件直接删除，不在工具目录里留下备份 |

实测发现并修复的问题：

- OpenCode / Kilo 每次请求模型都会重建系统提示，原先只第一次带完整规则，之后只剩一句“任务卡没有变化”，模型因此从不提交更新。现在这两个工具每次都带完整任务卡与规则。
- Qwen Code 在每个模型步骤都重复触发提示词 hook（不带提示词），不再重复注入。
- Cline CLI 的开场消息不发提示词事件，回复在 `turn.outputText`；当时改为任务开始即开始一轮（11-15 随 Cline CLI 支持一并移除）。
- Copilot CLI 的 hooks 文件在更新时无法合并（`bash` 字段未识别）；已修复。
- 更新或移除插件时会在工具的插件目录里留下备份文件；已改为不备份 Task Trace 自有的文件。
- Kilo Code 默认需要你批准每次更新命令（非交互模式下直接拒绝）；OpenCode 默认放行。已解决：为 Kilo 打开 hooks 时，在 `~/.config/kilo/kilo.json` 加一条只放行这条更新命令的规则（关闭时移除），实测其他命令仍会询问。

### 用 DeepSeek 实测（2026-11-14）

能接自定义模型、且不需要厂商账号的工具，都在同一个容器里用 DeepSeek 跑了真实的一轮：卡片是否进入模型、AI 是否提交更新、更新是否被接受。重复测试：`DEEPSEEK_API_KEY=… sh tests/container_lab/byok.sh <copilot|codebuddy|junie|gemini>`，再 `sh tests/container_lab/run.sh report`。

| 工具（版本） | 怎么接 DeepSeek | 结果 |
| --- | --- | --- |
| GitHub Copilot CLI 1.0.105 | `COPILOT_OFFLINE=true` 加 `COPILOT_PROVIDER_*` 环境变量，不登录 GitHub | **完整通过**（`-p`） |
| CodeBuddy Code 2.179 | `CODEBUDDY_BASE_URL`、`CODEBUDDY_API_KEY`，不登录腾讯账号 | **完整通过**（`-p -y` 与交互界面） |
| JetBrains Junie 26.11.1 | `~/.junie/models/*.json` 自定义模型，不登录 JetBrains | **完整通过**（批处理）；1468.30 版不运行任何 hooks |
| Gemini CLI 0.66 | `GOOGLE_GEMINI_BASE_URL` 指向 LiteLLM 代理（把 Gemini 接口转成 DeepSeek），`GEMINI_API_KEY` 用代理的密钥 | **完整通过**（`-p --yolo`）；Gemini 把 hook 内容做了 HTML 转义（`&lt;`），模型仍能正确执行更新命令 |
| Factory Droid 1.1.0 | `~/.factory/settings.json` 的 `customModels` | `droid exec` 能用 DeepSeek，hooks 触发；但它是脚本运行，按设计不注入卡片，且不发提示词事件。交互界面需要 Factory 账号，未测；因此 11-15 取消支持 |
| Cline CLI 3.0.74 | `cline -P deepseek -k …` | hooks 触发，但 CLI 不把输出交给模型（cline/cline#14963），卡片进不了模型；因此 11-15 取消支持 |
| Cursor、Devin、Kiro、Amp、Trae | — | 都没有不登录厂商账号就能用的自定义模型方式，未测模型 |

实测发现并修复的问题：

- **Copilot CLI 拒绝更新命令**：命令要写 Task Trace 的数据目录，在工作目录之外，`-p` 模式下即使 `--allow-all-tools` 也被直接拒绝（交互模式下每轮都会询问）。现在 Task Trace 的 `preToolUse` hook 只对完全匹配的更新命令返回 `allow`。
- **Copilot CLI 改为每条消息送卡片**：原来只在会话开始时送；1.0.65 起 `userPromptSubmitted` 的输出也进入模型。
- **CodeBuddy 每轮询问更新命令**：它的执行命令工具同样叫 `Bash`，现在和 Claude Code 一样由 `PreToolUse` hook 只放行更新命令。
- **Junie 的项目目录记成了 `~/.junie`**：它的 `cwd` 字段是自己的配置目录，项目在 `project_path`。
- **Gemini CLI 的更新丢失**：格式转换时丢了工具调用的命令，事件处理认不出更新；而更新脚本看到 hook 截获了命令，就不再自己写入。现在转换保留命令；脚本在没有看到结果时先处理队列，仍没有结果就直接写入（只有写不进数据库时才交给后台服务）。
- **重装 Cline hooks 时在 `~/.cline/hooks/` 留下备份文件**：Task Trace 自己的脚本不再备份，以前留下的会清理掉。
- 缺少当前版本要求的事件（例如老版本没装 Copilot 的 `preToolUse`）时，「AI 工具」里显示「需要修复」。

### 跳转粒度

所有宿主都只提供**会话级**入口，没有可以定位到某一条消息的链接。因此：

- 点击路径点会展开**这一轮保存的原文**（用户输入与最终回复），这是消息级的定位；
- “在 Codex 中打开 / 在终端恢复会话”打开对应会话；
- 没有可用入口的工具不显示跳转按钮，只提供可复制的会话与轮次标识。

## 区分工具、项目和会话

- 任务 = 一个会话。身份是 `harness + session`，不同工具的同名会话互不混淆；项目（工作目录）只用于筛选，不用来合并会话。
- 列表在出现多种工具时显示工具标记（CX、CC、GH…），可按项目、工具筛选，也可以搜索。

### 不当作用户任务的会话

默认隐藏、但不删除（可在列表底部显示，或在任务菜单里改为显示）：

| 类别 | 判断依据 |
| --- | --- |
| 脚本运行 | Codex `originator=codex_exec` / `source=exec`；Claude Code `entrypoint=sdk-*`（`claude -p`） |
| 子代理 | Codex `source.subagent`、`thread_source=subagent/guardian_review`；Claude Code `isSidechain` 和 `subagents/` 目录；hooks 中带 `agent_id` 的事件归入父任务 |
| 第三方程序驱动 | Codex `originator` 不是 Codex Desktop / CLI / IDE（例如 BuddyWorkers） |
| 宿主内部请求 | 固定样板：Codex 回复建议、环境建议的安全审核、对话标题生成等；没有 rollout 文件的 Codex 临时会话 |
| 临时目录 | 工作目录在 `/tmp`、`/private/tmp`、`/var/folders` 下 |
| Task Trace 自身 | `TASK_TRACE_INTERNAL=1` 的进程，以及数据目录下的工作目录 |
| 归档、空会话 | Codex 中已归档；没有任何内容 |

## 安装 hooks

推荐在设置窗口点击“安装实时接入”。也可以在仓库中预览、再应用：

```sh
python3 scripts/configure-harness.py --harness claude-code          # 预览，不写文件
python3 scripts/configure-harness.py --harness claude-code --apply  # 合并并备份
```

支持 `codex`、`claude-code`、`cursor`、`gemini-cli`、`opencode`，以及使用通用格式的自定义工具（`--harness my-agent --format generic`，见[事件协议](event-protocol.md)）。生成的命令指向本仓库的采集器，移动仓库后需要重新安装。安装后，宿主可能要求在其 hooks 管理界面审核启用；新会话开始生效。

## 自建 agent

有三种接入方式，按需选择：

1. **inbox 目录（不需要写插件）。** 让你的 agent 往 `~/Library/Application Support/TaskTrace/inbox/<agent-id>/` 下任意 `.jsonl` 文件追加事件，每行一条。目录名就是工具标识，只能包含小写字母、数字、`-` 和 `_`。Task Trace 会自动发现，并像读取其他工具的会话记录一样增量读取：

   ```json
   {"hook_event_name":"UserPromptSubmit","session_id":"s1","turn_id":"t1","prompt":"整理发布清单","cwd":"/abs/project"}
   {"hook_event_name":"PostToolUse","session_id":"s1","turn_id":"t1","tool_name":"bash","tool_input":{"command":"make test"},"tool_response":"12 passed"}
   {"hook_event_name":"Stop","session_id":"s1","turn_id":"t1","last_assistant_message":"清单已整理，共 6 项。"}
   ```

   可选字段：`timestamp`、`session_title`、`event_id`。
2. **hook 命令。** 如果你的 agent 有 hook 机制，运行 `python3 scripts/configure-harness.py --harness my-agent` 得到采集命令，每个事件通过 stdin 传一个同样格式的 JSON，详见[事件协议](event-protocol.md)。
3. **让它的模型也维护任务卡。** 每轮开始前运行 `collector.py --harness my-agent --context-only` 获取任务卡和规则，把返回的 `context` 加进提示词；模型在回复前运行其中给出的检查点命令即可。

## 会话里的 AI 怎样更新任务卡

hooks 在用户每次发送消息时，把一张简短的任务卡（名称、目标、现状、下一步、仍有效的决定、工作项、尚未归纳的轮次）和更新规则作为附加上下文交给当前会话的 AI。AI 在本轮最终回复前运行一次：

```sh
python3 plugins/task-trace/trace_checkpoint.py --harness <h> --session <id> <<'JSON'
{"status": "...", "work": [...], "trace": [...]}
JSON
```

- 宿主的 `PreToolUse` hook 先看到这条命令和其中的 JSON，由本地服务校验并保存。即使宿主沙箱不允许写入数据目录，也能生效。
- 脚本随后向 AI 报告结果：已保存，或校验未通过的具体原因。看不到结果的环境里，下一轮卡片会写出“上次更新未被接受”的原因。
- Claude Code 的 `PreToolUse` 只预先放行**完全匹配**这条命令的调用，不增加宽泛的权限规则。
- 不调用任何额外模型；脚本运行、子代理、临时目录、内部进程不注入。

### Claude Code 的实测方式

多轮评测脚本（`tests/real_harness/run_eval.py`）用的是 Codex；Claude Code 的会话内更新是在日常使用中验证的：真实会话里 AI 提交的更新被校验、应用，被退回的更新（例如重复使用同一个新决定编号）AI 改正后重交成功。
