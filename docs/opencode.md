# OpenCode 接入

Task Trace 使用一个无外部依赖的 OpenCode 本地 JavaScript 插件。它收集用户输入、回合终态和可见的最终回复，交给现有本地采集器保存；开启会话内归纳时，在模型系统上下文中加入本地记录提醒。它不会另行发起模型调用或创建会话。

## 配置

在仓库根目录预览目标文件与采集器绑定：

```sh
python3 scripts/configure-harness.py --harness opencode
```

确认后安装用户级插件：

```sh
python3 scripts/configure-harness.py --harness opencode --apply
```

只在一个项目启用时：

```sh
python3 scripts/configure-harness.py --harness opencode --scope project --project-dir /absolute/project/path
python3 scripts/configure-harness.py --harness opencode --scope project --project-dir /absolute/project/path --apply
```

默认生成 `~/.config/opencode/plugins/task-trace.js`。设置 `OPENCODE_CONFIG_DIR` 时使用该目录下的 `plugins/`；否则遵循有效绝对路径 `XDG_CONFIG_HOME` 下的 `opencode/plugins/`。项目级使用 `.opencode/plugins/task-trace.js`。不要同时在多个加载目录安装同一适配器。配置工具只写带 Task Trace 标记的插件文件，替换前备份，不修改其他 OpenCode 设置。完成后重新启动 OpenCode。

官方支持本地 `.js` / `.ts` 插件目录，并在启动时加载；自定义配置目录也会搜索插件。[插件文档](https://opencode.ai/docs/plugins/#from-local-files)、[配置目录](https://opencode.ai/docs/config/#custom-directory)、[全局路径实现](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/global.ts)

模板在 `plugins/task-trace/integrations/opencode-task-trace.js`。配置工具只替换 `/* TASK_TRACE_CONFIG */` 后的 JSON，把 Python 与 `collector.py` 绑定到本机路径。无需共享的 JavaScript runtime 包。调试时可用 `TASK_TRACE_COLLECTOR_PATH`、`TASK_TRACE_PYTHON` 覆盖；`TASK_TRACE_DATA_DIR` 可隔离数据。正常使用仍遵循 Task Trace 采集开关和项目范围。

## 回合规则

| OpenCode 来源 | Task Trace 行为 |
| --- | --- |
| `chat.message` | 使用真实 `sessionID` 和用户消息 ID，创建本轮输入记录 |
| `message.updated` | 记录真实消息身份；缺少 `chat.message` 时，在终态补读对应用户输入 |
| `session.idle` / 空闲 `session.status` | 只读该会话消息，用 assistant 的 `parentID` 关联用户回合，保存最终可见文本 |
| `session.error` / assistant error | 标记失败或中断，不误报成功 |
| 子会话的 `parentID` | 保留真实子 `session_id`，同时传父 `parent_session_id` 与子 `agent_id` |
| `session.deleted` | 记录主会话结束，不删除已经采集的 Task Trace 数据 |
| `experimental.chat.system.transform` | 在原系统提示数组后追加当前会话归纳提醒；遵守采集范围、AI 开关与归纳模式，跳过子会话 |

已观察会话的真实 `info.title` 作为 `session_title` 保存，可供“原会话标题”显示模式使用。系统上下文 hook 不制造用户消息或完成事件；当前 AI 自行使用统一 prepare/submit 契约归纳。该 hook 属于实验接口，已核对公开 `@opencode-ai/plugin` 1.19.4 类型，未来宿主升级需要复核。

SDK 的消息查询与事件接口来自官方 API；消息字段同时对照了公开发布的 `@opencode-ai/sdk` 1.19.4 类型。[SDK 文档](https://opencode.ai/docs/sdk/#sessions)、[插件 hook 类型](https://github.com/anomalyco/opencode/blob/dev/packages/plugin/src/index.ts)、[消息类型](https://github.com/anomalyco/opencode/blob/dev/packages/sdk/js/src/gen/types.gen.ts)

每个会话有独立串行队列；不同会话可并发。同一会话积压多轮时按真实消息身份匹配，不用“最后一个提示”替代所有回合。稳定 `event_id` 让同一内容的重放可去重。流式 part/token 更新不会启动采集进程；内部推理、工具输出和 compaction 摘要不会冒充最终回复。插件不会生成 Codex `thread_id` 或虚构跳转链接。

启动后只有收到真实事件的会话会被读取，不扫描其他会话历史。空会话不创建任务；只有输入而没有 AI 回复的 context-only 消息不生成完成事件。来源内容只作为 JSON stdin 数据传递；采集命令使用参数数组，不经过 shell。`TASK_TRACE_INTERNAL=1` 会停用插件，防止内部归纳循环。

## 验证与边界

```sh
node --test plugins/task-trace/tests/opencode-plugin.test.mjs
```

测试使用官方字段形状的合成 fixtures、模拟 SDK 和真实子进程 stdin。还会在临时目录内接通真实 generic collector / SQLite，验证输入和回复进入同一节点；不会启动 OpenCode、调用模型或写入正式数据。

此适配器已完成上述自动化验证，尚未在本机真实 OpenCode 会话实测。核对文档日期：2026-10-24。未来 OpenCode 的 API 改动可能需要更新适配器。

插件捕获可见文本，不复制文件附件。SDK 读取或本地保存失败会写不含对话内容的警告，保留内存中的待处理回合供后续空闲事件重试；插件进程在失败期间退出时，不承诺补全尚未送达采集器的回复。成功进入采集器的事件由持久化队列保护。删除生成的 Task Trace 插件文件并重新启动 OpenCode 可停止此接入，本地既有记录仍保留。

## 通用协议

适配器调用 `collector.py --harness opencode --format generic`。任意 harness 接入可复用同一窄协议：`hook_event_name`、真实 `session_id`、稳定 `turn_id`、`event_id`，加 `cwd`、时间、`prompt` 或 `last_assistant_message`；子任务明确提供父子身份。harness 由命令参数指定，不能被对话 payload 改写。

`turn_id` 表示该 harness 的用户回合关联键，不承诺跨产品导航；`event_id` 表示某次可重放内容版本，不能把多个新变化复用为同一个去重键。没有真实轮 ID 的宿主应明确缺失，由采集器内部关联，不应伪造其他产品的 ID。完整字段见 [通用事件协议](event-protocol.md)。
