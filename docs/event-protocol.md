# 通用事件接入

Task Trace 将“哪个工具”与“该工具的事件格式”分开处理。`--harness` 是稳定的工具标识，`--format` 选择输入适配器；自定义工具可使用 `generic`，无需修改任务存储或界面。

```sh
python3 /path/to/task-trace/collector.py --harness my-agent --format generic
```

每次调用从标准输入读取一个 JSON 对象。采集器将原始事件保存在本机队列中，由桌面应用处理；不要在 hook 中等待 AI 归纳。

最小的一轮对话由输入和结束两个事件组成：

```json
{
  "hook_event_name": "UserPromptSubmit",
  "session_id": "session-123",
  "turn_id": "turn-456",
  "event_id": "input-456",
  "cwd": "/work/my-project",
  "prompt": "为导出功能增加 CSV 格式"
}
```

```json
{
  "hook_event_name": "Stop",
  "session_id": "session-123",
  "turn_id": "turn-456",
  "event_id": "stop-456",
  "cwd": "/work/my-project",
  "last_assistant_message": "CSV 导出已实现，验证通过。"
}
```

`session_id` 标识一段持续会话，`turn_id` 标识其中一轮。请优先使用宿主提供的真实 ID，不使用项目目录或时间戳代替会话身份。相同 session 名称在不同 harness 中独立保存。不要把其他工具的会话 ID 声称为 Codex `thread_id`。

`event_id` 应在一次事件的重试中保持不变、在不同事件中保持不同。工具不提供轮次 ID 时，采集器可按输入与结束事件关联本地轮次；没有标识的延迟事件无法完全消除歧义，因此可靠的宿主应同时提供轮次和事件 ID。

可发送 `SessionStart`、`SessionEnd`、`UserPromptSubmit`、`PreToolUse`、`PostToolUse`、`PermissionRequest`、`AgentResponse`、`Stop`、`StopFailure`、`Interrupt`、`SubagentStart`、`SubagentStop`。`AgentResponse` 保存回复文本但不结束回合，`Stop` 才触发结束后的归纳。`SessionEnd` 不等于整个任务完成。

工具调用可以携带 `tool_name`、`tool_use_id`、`tool_input`、`tool_response`。子 agent 事件携带 `agent_id`；如果宿主提供独立子会话，`session_id` 保留其真实子会话 ID，并另传 `parent_session_id` 用于归到父任务。没有独立子会话的宿主也可以直接使用父会话的 `session_id`。父会话不明确或尚未采集时，事件会等待关联，不根据项目目录猜测。

可选 `timestamp` 使用带时区的 ISO 8601 字符串。原始内容作为来源记录保存，不执行其中的指令。

可选 `session_title` 为宿主现有会话标题。组件的“会话原名”设置直接展示它；没有该字段时保留已有任务名，不以提示文本伪造宿主标题。标题变更随下一条真实事件传递，子会话标题不会覆盖父任务。

自定义 harness 的 AI 可以使用 `summary_bridge.py prepare --harness my-agent --session REAL_ID` 获取归纳规则及证据，再将结构化结果从 stdin 交给 `summary_bridge.py submit --token TOKEN`。命令支持 `--data-dir`。这里使用当前会话 AI 已有上下文，不由采集器启动模型。宿主可运行 `collector.py --harness my-agent --context-only` 并传入真实 `session_id`、`cwd` 来获取当前设置允许的提醒；它返回 `context`，不写采集事件，也不替宿主注入上下文。

自定义接入需要宿主具备运行本地命令、hooks 或插件的能力。此协议不会让不提供这些能力的应用自动产生事件，也不负责读取其私有数据库。
