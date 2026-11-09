import AppKit
import SwiftUI

/// Settings → Add another tool: the command a tool with Claude Code–style hooks needs.
struct CustomToolSheet: View {
    @ObservedObject var model: CompanionModel
    @Environment(\.dismiss) private var dismiss
    @State private var toolID = ""
    @State private var info: IntegrationInfo?
    @State private var copied = false
    @State private var copiedPrompt = false
    @FocusState private var idFocused: Bool

    private var validID: Bool { toolID.range(of: "^[a-z][a-z0-9_-]{0,63}$", options: .regularExpression) != nil }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 4) {
                Text(L("添加其他工具", "Add another tool")).font(.headline)
                Text(L("适用于有 Claude Code 格式 hooks、并能把 hook 输出交给 AI 的工具。把下面的命令加到它的 hooks 配置里即可。",
                       "For tools with Claude Code–style hooks whose output reaches the AI. Add the command below to its hooks config."))
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            VStack(alignment: .leading, spacing: 6) {
                Text(L("1. 起一个标识", "1. Choose an ID")).font(.callout.weight(.medium))
                TextField(L("例如 my-agent", "e.g. my-agent"), text: $toolID)
                    .textFieldStyle(.roundedBorder)
                    .focused($idFocused)
                    .onChange(of: toolID) { _, _ in copied = false; copiedPrompt = false }
                Text(validID || toolID.isEmpty ? L("显示在卡片上，用来区分工具。小写字母开头，可含数字、- 和 _。", "Shown on cards to tell tools apart. Lowercase letter first; digits, - and _ allowed.")
                                               : L("只能用小写字母开头，后面跟小写字母、数字、- 或 _。", "Must start with a lowercase letter, then lowercase letters, digits, - or _."))
                    .font(.caption).foregroundStyle(validID || toolID.isEmpty ? Color.secondary : Color.orange)
            }
            VStack(alignment: .leading, spacing: 6) {
                Text(L("2. 把这条命令加到这些事件", "2. Add this command to these events")).font(.callout.weight(.medium))
                if let info {
                    HStack(spacing: 4) {
                        ForEach(info.events, id: \.self) { event in
                            Text(event).font(.system(.caption, design: .monospaced))
                                .padding(.horizontal, 5).padding(.vertical, 1)
                                .background(Color.secondary.opacity(0.12), in: RoundedRectangle(cornerRadius: 3))
                        }
                    }
                    Text(validID ? command(info) : L("先填写标识", "Fill in the ID first"))
                        .font(.system(.caption, design: .monospaced))
                        .foregroundStyle(validID ? Color.primary : Color.secondary)
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(8)
                        .background(Color(nsColor: .textBackgroundColor), in: RoundedRectangle(cornerRadius: 5))
                        .overlay(RoundedRectangle(cornerRadius: 5).strokeBorder(Color.secondary.opacity(0.2)))
                } else {
                    ProgressView().controlSize(.small)
                }
                Text(L("工具发出第一条事件后，它的会话就会出现在列表里。", "Its sessions appear in the list after the tool sends its first event."))
                    .font(.caption).foregroundStyle(.tertiary)
            }
            if let info, validID {
                VStack(alignment: .leading, spacing: 6) {
                    Text(L("或者：让它自己装", "Or let it set itself up")).font(.callout.weight(.medium))
                    Text(L("把下面这段话复制给这个工具里的 AI，它会找到自己的 hooks 配置并装好（会先备份、给你看改动）。",
                           "Copy this to the AI in that tool; it finds its own hooks config and sets it up (backing up first and showing you the change)."))
                        .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    ScrollView {
                        Text(setupPrompt(info))
                            .font(.system(.caption, design: .monospaced))
                            .textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .frame(height: 120)
                    .padding(8)
                    .background(Color(nsColor: .textBackgroundColor), in: RoundedRectangle(cornerRadius: 5))
                    .overlay(RoundedRectangle(cornerRadius: 5).strokeBorder(Color.secondary.opacity(0.2)))
                    HStack {
                        Spacer()
                        Button(copiedPrompt ? L("已复制", "Copied") : L("复制给 AI 的说明", "Copy the instructions")) {
                            NSPasteboard.general.clearContents()
                            NSPasteboard.general.setString(setupPrompt(info), forType: .string)
                            copiedPrompt = true
                        }
                        .controlSize(.small)
                    }
                }
            }
            HStack {
                Spacer()
                Button(L("取消", "Cancel")) { dismiss() }
                    .keyboardShortcut(.cancelAction)
                Button(copied ? L("已复制", "Copied") : L("复制命令", "Copy command")) {
                    guard let info else { return }
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(command(info), forType: .string)
                    copied = true
                }
                .keyboardShortcut(.defaultAction)
                .disabled(!validID || info == nil)
            }
        }
        .padding(20)
        .frame(width: 500)
        .task { info = try? await model.integration() }
        .onAppear { idFocused = true }
    }

    /// Instructions for the tool's own AI to connect itself. Written in English, like Task Trace's other prompts.
    private func setupPrompt(_ info: IntegrationInfo) -> String {
        let run = command(info)
        return """
        Please connect yourself (this AI tool) to Task Trace, a task log running on this Mac. Use the tool id "\(toolID)".

        1. Find how this tool runs shell commands on lifecycle events (hooks, callbacks, plugins), at the user level, and read its documentation or source if needed.
        2. Register this command for each event below, passing the event's JSON on stdin and replacing EVENT with the Task Trace name in brackets:
           \(run) --event EVENT
           - a session starts [SessionStart]
           - the user sends a message [UserPromptSubmit]
           - a shell command is about to run, if available [PreToolUse]
           - the reply for a turn is finished [Stop]
           - the turn failed with an error, if available [StopFailure]
           - the session ends, if available [SessionEnd]
        3. Task Trace reads these fields when present (other spellings like sessionId or workdir also work): session_id, cwd, prompt (on UserPromptSubmit), last_assistant_message (on Stop), tool_name and tool_input (on PreToolUse). If the hook payload lacks them, write a small wrapper script that adds them and then calls the command.
        4. On UserPromptSubmit the command prints {"hookSpecificOutput":{"hookEventName":"UserPromptSubmit","additionalContext":"…"}}. If this tool can add hook output to your context, make sure that text reaches you (convert the format in a wrapper if needed). It is a task card with rules for keeping it up to date; follow them in later turns.
        5. If this tool has no hooks at all, append one JSON line per event to \(info.inbox)/\(toolID)/events.jsonl instead, with hook_event_name set to the names above.
        6. Back up every file before changing it, change nothing unrelated, and show me the diff. Then test it: echo '{"session_id":"tasktrace-test","cwd":"'"$PWD"'"}' | \(run) --event SessionStart  — it should print {}.
        """
    }

    private func command(_ info: IntegrationInfo) -> String {
        [info.python, info.collector, "--harness", toolID, "--format", "claude-code"]
            .map { $0.contains(" ") ? "'" + $0 + "'" : $0 }.joined(separator: " ")
    }
}

/// First launch: connect the tools found on this Mac in one step, asked once.
struct OnboardingSheet: View {
    @ObservedObject var model: CompanionModel
    let candidates: [HarnessCapability]
    let finish: () -> Void
    @State private var selected: Set<String> = []
    @State private var running = false
    @State private var failures: [String: String] = [:]

    @State private var language = AppLanguage.isEnglish ? "en" : "zh"

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(L("欢迎使用 Task Trace", "Welcome to Task Trace")).font(.headline)
            VStack(alignment: .leading, spacing: 6) {
                Text(L("语言", "Language")).font(.callout.weight(.medium))
                Picker("", selection: $language) {
                    Text("中文").tag("zh")
                    Text("English").tag("en")
                }
                .pickerStyle(.segmented).labelsHidden()
                Text(L("界面和任务卡都用这种语言，之后可以在设置里改。", "Used for the app and for task cards; you can change it in Settings."))
                    .font(.caption).foregroundStyle(.secondary)
            }
            .onChange(of: language) { _, value in saveLanguage(value) }
            .onAppear { saveLanguage(language) }
            if !candidates.isEmpty {
            Divider()
            Text(L("为 AI 工具安装 hooks", "Install hooks for your AI tools")).font(.callout.weight(.medium))
            Text(L("装上 hooks 后，这些工具的会话会实时出现在 Task Trace 里，任务卡由会话里的 AI 自动维护。每个工具会修改下面这个配置文件：先备份，只添加 Task Trace 的条目，其他设置不变。之后可以在设置里随时关闭。",
                   "With hooks installed, these tools' sessions show up in Task Trace as they happen, and the session's AI keeps their task cards. Each tool's config file below is changed: backed up first, only Task Trace entries are added, nothing else changes. You can turn any of them off in Settings."))
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            VStack(alignment: .leading, spacing: 8) {
                ForEach(candidates) { h in
                    VStack(alignment: .leading, spacing: 2) {
                        Toggle(isOn: Binding(get: { selected.contains(h.id) },
                                             set: { if $0 { selected.insert(h.id) } else { selected.remove(h.id) } })) {
                            Text(h.label).font(.callout.weight(.medium))
                        }
                        Text(h.configPath ?? "").font(.system(.caption, design: .monospaced)).foregroundStyle(.secondary).padding(.leading, 20)
                        if h.id == "codex" {
                            Text(L("Codex 还需要你在 Codex 里运行 /hooks 并信任 Task Trace。", "Codex also needs you to run /hooks in Codex and trust Task Trace."))
                                .font(.caption).foregroundStyle(.tertiary).padding(.leading, 20)
                        }
                        if let failure = failures[h.id] {
                            Text(failure).font(.caption).foregroundStyle(.orange).padding(.leading, 20)
                        }
                    }
                }
            }
            HStack {
                Button(L("以后再说", "Not now")) { finish() }
                Spacer()
                if running { ProgressView().controlSize(.small) }
                Button(L("全部安装", "Install all")) { connect() }
                    .buttonStyle(.borderedProminent)
                    .keyboardShortcut(.defaultAction)
                    .disabled(running || selected.isEmpty)
            }
            Text(L("以后也可以在 设置 → AI 工具 里开关。", "You can change this later in Settings → AI tools."))
                .font(.caption).foregroundStyle(.tertiary)
            } else {
                HStack {
                    Spacer()
                    Button(L("开始使用", "Get started")) { finish() }
                        .buttonStyle(.borderedProminent)
                        .keyboardShortcut(.defaultAction)
                }
            }
        }
        .padding(20)
        .frame(width: 480)
        .onAppear { selected = Set(candidates.map(\.id)) }
    }

    private func saveLanguage(_ value: String) {
        guard let ai = model.ai, let capture = model.capture, ai.language != value else { return }
        UserDefaults.standard.set(value, forKey: AppLanguage.key)
        Task { @MainActor in
            try? await model.updateSettings(
                capture: CaptureSettings(enabled: capture.enabled, scope: capture.scope, roots: capture.roots),
                ai: AISettings(enabled: ai.enabled, titleMode: ai.titleMode, summaryMode: ai.summaryMode,
                               backgroundRunner: ai.backgroundRunner, scope: ai.scope, language: value))
        }
    }

    private func connect() {
        running = true
        failures = [:]
        Task { @MainActor in
            for h in candidates where selected.contains(h.id) {
                do { _ = try await model.setHooks(harness: h.id, enabled: true) }
                catch { failures[h.id] = error.localizedDescription }
            }
            running = false
            if failures.isEmpty { finish() }
        }
    }
}
