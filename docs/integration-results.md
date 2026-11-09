# Codex 集成实测

验证日期：2026-10-18。环境：macOS、Codex CLI / app-server 0.157.0、Python 3.9.6。

## 结论

本地插件、任务持久化和应用内浏览器面板已跑通。可以继续用来验证任务恢复体验；尚不能据此承诺将组件插到原生 Summary 下方。

| 验证项 | 实测结果 |
| --- | --- |
| 本地安装 | `task-trace@inspiration-local` 0.1.0 已安装且启用 |
| Skill | 独立 Codex app-server 发现 `task-trace:task-trace` |
| MCP 服务 | 宿主成功启动 `task_trace`，发现全部 11 个工具 |
| UI 资源 | 宿主读出 `ui://task-trace/panel.html`；MIME、SHA-256 与源码一致 |
| 界面入口声明 | 宿主读到 global、thread 入口和 UI resource 元数据 |
| 应用内面板 | 在 Codex In-app Browser 实际打开本机服务，显示本次集成任务和决策来源 |
| 原生 MCP App 渲染 | 未验证；入口元数据可读不等于原生入口已显示 |
| Summary 下方插槽 | 本轮未找到可用的公开扩展接口，未实现 |
| 原生聊天未读与消息定位 | 未实现自动同步及精确定位；面板保存逐来源已读和摘录，有真实 URL 时可打开 |

宿主检查启动的是独立 `codex app-server --stdio`，没有创建聊天或运行模型回合，也没有重启桌面应用。本次聊天的工具列表没有热加载新插件，后续使用若仍不可见，需重启 Codex 再调用。

## 已实现的最小体验

主题、一个自由标签、背景与目标、执行现状、决策/里程碑/普通进展、个人便签。主题可人工编辑，AI 主题建议需用户采用才生效。新进展保存为未读来源；普通节点允许合并，但保留原始来源及各自已读状态。重要或固定节点不会被合并。

面板与 stdio MCP 共用 SQLite。AI 提炼由当前 Codex 对话完成，首版由 skill 提示保存检查点；没有后台模型、自动扫描聊天或宿主事件订阅。完整自动捕获需要后续单独验证。

## 测试与发现

- 存储与 MCP 协议：23 项测试通过，包括新进程握手、重启持久化、并发幂等、合并保留来源、重要节点保护和错误恢复。
- 本地 HTTP：3 项测试通过，包括真实请求共享数据、跨源写入拒绝和不暴露项目文件。
- MCP iframe 桥测试：创建、编辑、主题建议、逐来源已读、固定、未保存草稿保护、错误重试、断开状态及窄屏布局通过；该项使用模拟宿主，不能代替原生渲染验证。
- 真实 HTTP 浏览器测试：使用临时数据库，验证创建、编辑、刷新、合并后逐来源已读、固定和服务重启持久化；测试数据已清理。
- Skill 格式校验通过。

实际接入时修复了 portable MCP 清单的启动命令：当前 Codex 解析器不接受绝对可执行路径，改为 `python3` 后工具加载成功。另修复了 UI 手填标题的来源标记，以及未知聊天来源被误判为同一聊天的问题。

最终缓存中的核心实现与源码一致。检查脚本会在 skill、工具、入口元数据或资源匹配任一项失败时返回非零退出码。机器可读结果在本机 `.runtime/host-probe.json`，不纳入 Git。

## 试用

本轮面板服务运行于 `http://127.0.0.1:62679/`，已保存本次集成任务。它是临时本机进程，不会设置开机启动；重开可运行：

```sh
sh scripts/start-preview.sh --port 62679
```

安装后的 Codex 聊天可输入：

> 使用 task-trace 插件，保存当前任务的背景、目标和本轮进展，并打开任务面板。

若目标版本没有渲染 MCP App，可继续使用同一数据的本机面板。启动、检查、卸载命令见 [README](../README.md)。

参考：[官方插件打包文档](https://developers.openai.com/plugins/build/plugins)、[官方 MCP UI 文档](https://developers.openai.com/plugins/build/chatgpt-ui)、[Codex portable MCP 解析实现](https://github.com/openai/codex/blob/main/codex-rs/codex-mcp/src/agent_plugin_config.rs)。
