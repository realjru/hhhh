# Task Trace 0.2.0 使用说明

独立组件使用 Codex 的用户 hooks 保存本地事件，由后台服务整理任务与路径节点，再按设置调用本机 Codex 归纳内容。当前不依赖原生 Summary 插槽或 MCP App 界面。

## 首次接入

1. 确认 Python 为 3.9+，并用 `codex login status` 检查本机登录。
2. 在仓库运行 `sh scripts/install-local.sh`。脚本安装兼容插件，并将 10 条采集定义合并到 `~/.codex/hooks.json`；已有内容保留，变更前备份。若设置了 `CODEX_HOME`，使用该目录。
3. 在 Codex CLI 输入 `/hooks`，审核并信任“Task Trace: 保存本地事件”的定义。安装不会代为授予信任；定义变更后须重新审核。
4. 运行 `sh scripts/start-companion.sh --open`，然后在已加载这些 hooks 的本地聊天中继续工作。

当前 Codex 已验证能发现用户 hooks。安装过的插件内 hooks 在本机未被发现，因此当前版本明确使用官方用户配置路径，插件清单将自身 hooks 设为空以避免重复。兼容插件仍保留旧存储工具，日常采集不依赖其 MCP 面板。

脚本不会重启 Codex。某个已有聊天未加载新的配置时，应先在相应宿主检查 hooks，而不是反复重装或绕过信任。[官方发现路径与审核方式](https://learn.chatgpt.com/docs/hooks#where-codex-looks-for-hooks)

## 采集内容与范围

| 事件 | 用途 |
| --- | --- |
| `SessionStart`、`SessionEnd` | 会话生命周期与来源信息 |
| `UserPromptSubmit` | 用户输入及所在轮次 |
| `PreToolUse`、`PostToolUse` | 工具执行前后活动 |
| `PermissionRequest` | 等待许可的运行状态 |
| `SubagentStart`、`SubagentStop` | 子代理活动 |
| `Stop`、`Interrupt` | 本轮结束或中断 |

字段以宿主实际提供的内容为准。采集器保存原始事件，不执行其中的文字，也不在 hook 中调用模型。身份不明确时，不凭项目目录将不同聊天归为同一任务。

默认采集全部本地聊天，AI 默认开启。组件设置可暂停采集，或限定指定项目及其子目录；AI 可以独立关闭。范围设置作用于之后的采集，不删除已有记录。

`Stop` 只代表这一轮结束，任务仍可能等待用户输入。`SessionEnd` 也不是用户刚切走聊天的信号。组件未读状态独立维护：来源内容变化会重新变为未读，重复投递或合并不改变已有状态。它不自动同步原生已读或窗口焦点。

## AI 归纳

后台使用本机已登录的 Codex CLI，通过 `codex exec --ephemeral --output-schema` 请求 JSON，消耗该账户的 Codex 额度。任务概要与有限的近期来源摘录会发送给模型服务，因此 AI 归纳不是纯本机计算。

工作进程禁用自身 hooks，避免采集循环；使用只读沙箱并限制命令、应用、插件等工具。`--ephemeral` 明确保证不保存摘要回合的会话文件；不将其扩大为所有客户端绝无瞬时可见条目。工具限制也不等于协议层完全无工具。[非交互模式](https://learn.chatgpt.com/docs/non-interactive-mode)

关闭 AI 后，原始事件仍可保存。归纳失败时保留证据和失败状态，可以重试。AI 不改个人便签与已读状态；固定或重要节点受到合并保护。判断与决定应结合来源核对。

## 来源与历史

点击节点展开组件内保存的证据；记录中已有可信来源 URL 时可以打开，否则显示摘录与已有的线程、轮次标识。尚未实现跳到 Codex 中的具体消息，组件不会编造消息锚点。

只读桥接提供读取已有线程的开发接口，当前界面尚无历史导入，也不会自动遍历导入历史。独立启动的 App Server 不被视为桌面共享的实时事件总线。

## 服务管理

```sh
sh scripts/start-companion.sh
sh scripts/start-companion.sh --open
sh scripts/start-companion.sh --port 62680
sh scripts/stop-companion.sh
```

服务只监听本机回环地址。启动脚本通过健康检查的服务名、版本和 PID 验证实例；健康实例可以复用。端口被旧预览或其他服务占用时，会提示并退出，不会结束占用者。停止脚本核验 PID、启动时间和程序路径，最多等待 30 秒，不强制结束不匹配的进程。

停止服务不等于暂停采集。受信任的 hook 仍可写入队列，下次启动服务时处理。需要停止收集时，请先在组件设置暂停采集，或在 `/hooks` 禁用 Task Trace。

| 路径 | 内容 |
| --- | --- |
| `.runtime/companion.pid` | 此仓库管理的服务 PID |
| `.runtime/companion-process.json` | 端口、启动时间和数据目录 |
| `.runtime/companion.log` | 后台日志 |
| `~/Library/Application Support/TaskTrace/task-trace.sqlite3` | 任务、节点、来源、事件和摘要状态 |
| `~/Library/Application Support/TaskTrace/hook-spool/` | 待导入事件 |
| `~/Library/Application Support/TaskTrace/settings.json` | 采集范围和 AI 开关 |

`TASK_TRACE_DATA_DIR` 可改变数据目录，但必须在 Codex hook 与组件启动环境中一致。只对启动脚本设置会使两端写入不同目录，普通使用建议保留默认值。用户 hook 的命令指向当前仓库；移动仓库或更换 Python 后应重新安装并审核变更定义。

## 更新与故障排查

```sh
sh scripts/install-local.sh --refresh
python3 plugins/task-trace/codex_bridge.py --check-hooks
```

`--refresh` 使用公开命令刷新此兼容插件，并幂等更新用户 hooks。它不会删除任务数据或授予信任，当前 CLI 没有 `plugin add --force` 参数。服务代码更新后需要停止再启动。

- `untrusted` 或 `modified`：在 `/hooks` 审核当前定义。
- `trusted`：启用的定义已信任；仍需确认采集范围和聊天是否加载 hooks。
- `disabled`：发现的 Task Trace hooks 均关闭。
- `absent`：检查安装、`CODEX_HOME` 和当前项目。
- `unknown` 或 `mixed`：检查返回的定义、错误和警告。

没有新记录时，依次检查信任、采集开关与项目范围、数据目录是否一致，再产生新的事件。摘要失败时，检查登录、额度、AI 设置及日志。检查桥接只读取定义，不启动模型或用户聊天。

## 备份与移除

备份前暂停采集、停止服务，并确认没有旧版服务或 MCP 进程写入数据库，再复制整个数据目录。在线备份应使用 SQLite 备份机制，不要在写入期间只复制主数据库而遗漏 WAL。

完整移除时，先在 `/hooks` 禁用这 10 条 Task Trace 用户定义，并从 `~/.codex/hooks.json` 删除对应命令，保留其他 hooks。仅卸载插件不会删除用户 hooks。然后运行：

```sh
sh scripts/stop-companion.sh
codex plugin remove task-trace@inspiration-local
codex plugin marketplace remove inspiration-local
```

这些操作不删除任务数据。仓库中的 `.agents/plugins/marketplace.json` 仍使本项目发现兼容插件候选条目；不再使用时可移除该文件。[旧版集成记录](integration-results.md) 仅作历史保留。
