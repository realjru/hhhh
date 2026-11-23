import AppKit
import SwiftUI

/// Native, read-first task list. Editor drafts are independent of refreshed data.
struct TaskTraceRootView: View {
    @ObservedObject var model: CompanionModel
    var onWindowPinChange: ((Bool) -> Void)? = nil
    var onEdgeDockChange: ((Bool) -> Void)? = nil
    @AppStorage("tasktrace.floating") private var windowPinned = false
    @AppStorage("tasktrace.edgeDock") private var edgeDock = false
    @AppStorage("tasktrace.showHidden") private var showHidden = false
    @AppStorage("tasktrace.onboarded") private var onboarded = false
    @State private var onboardingCandidates: [HarnessCapability] = []
    @State private var onboardingShown = false
    @State private var projectFilter = ""
    @State private var harnessFilter = ""
    @State private var searchText = ""
    @State private var searching = false
    @FocusState private var searchFocused: Bool
    @State private var filterOpen = false
    @State private var collapsedSections: Set<String> = []
    @State private var initializedPinDetail = false
    @State private var hoveredTaskID: String?
    @State private var hoveredItem: String?
    @State private var expandedNodes: Set<String> = []
    /// For screenshots: stages to show open at launch (`-tasktrace.demoStages '("name")'`).
    private let demoStages = Set(UserDefaults.standard.stringArray(forKey: "tasktrace.demoStages") ?? [])
    @State private var expandedLists: Set<String> = []
    @State private var drafts: [String: String] = [:]
    @State private var nodeDrafts: [String: String] = [:]
    @State private var settingsPresented = false
    @State private var localBusy = false
    @State private var actionError: String?
    @State private var copiedValue: String?
    /// taskID → first path row shown after "fold earlier points".
    @State private var traceCuts: [String: String] = [:]
    @State private var pendingDeletion: PendingDeletion?

    private var busy: Bool { localBusy || model.isBusy }
    private var projects: [String] {
        Array(Set(model.tasks.filter { showHidden || !$0.hidden }.compactMap(\.cwd).filter { !$0.isEmpty })).sorted()
    }
    private var harnesses: [String] {
        Array(Set(model.tasks.compactMap(\.harness).filter { !$0.isEmpty })).sorted()
    }
    private var hasFilter: Bool { !projectFilter.isEmpty || !harnessFilter.isEmpty || !searchText.isEmpty }
    private var filteredTasks: [TaskSummary] {
        let query = searchText.trimmingCharacters(in: .whitespaces).lowercased()
        return model.tasks.filter {
            (projectFilter.isEmpty || $0.cwd == projectFilter)
                && (harnessFilter.isEmpty || $0.harness == harnessFilter)
                && (query.isEmpty || $0.title.lowercased().contains(query) || $0.status.lowercased().contains(query)
                    || ($0.cwd ?? "").lowercased().contains(query))
        }
    }
    private var visibleTasks: [TaskSummary] { filteredTasks.filter { !$0.hidden } }
    private var hiddenTasks: [TaskSummary] { filteredTasks.filter(\.hidden) }
    private var pinnedTasks: [TaskSummary] { visibleTasks.filter(\.pinned) }

    /// Pinned first; everything else grouped by tool, the most recently active tool first.
    private var sections: [(key: String, title: String, tasks: [TaskSummary])] {
        var result: [(key: String, title: String, tasks: [TaskSummary])] = []
        if !pinnedTasks.isEmpty { result.append(("pinned", L("已固定", "Pinned"), pinnedTasks)) }
        let rest = visibleTasks.filter { !$0.pinned }
            .sorted { traceDate($0.activityAt) > traceDate($1.activityAt) }
        var order: [String] = []
        var groups: [String: [TaskSummary]] = [:]
        for task in rest {
            let harness = task.harness ?? ""
            if groups[harness] == nil { order.append(harness) }
            groups[harness, default: []].append(task)
        }
        for harness in order {
            result.append(("harness:" + harness, harness.isEmpty ? L("其他", "Other") : harnessName(harness), groups[harness] ?? []))
        }
        if showHidden && !hiddenTasks.isEmpty {
            result.append(("hidden", L("已隐藏", "Hidden"),
                           hiddenTasks.sorted { traceDate($0.activityAt) > traceDate($1.activityAt) }))
        }
        return result
    }

    var body: some View {
        VStack(spacing: 0) {
            header
            Divider()
            if let error = actionError ?? model.errorMessage, !error.isEmpty {
                HStack(alignment: .top, spacing: 8) {
                    Image(systemName: "exclamationmark.circle").foregroundStyle(.orange)
                    Text(error).font(.caption).textSelection(.enabled)
                    Spacer(minLength: 0)
                    if actionError != nil {
                        Button { actionError = nil } label: { Image(systemName: "xmark") }
                            .buttonStyle(.plain)
                            .accessibilityLabel(L("关闭错误提示", "Dismiss error"))
                    }
                }
                .padding(12)
                .background(Color.orange.opacity(0.07))
            }
            if visibleTasks.isEmpty && (hiddenTasks.isEmpty || !showHidden) {
                emptyState
            } else {
                // Headers and rows are separate lazy items, so only rows on
                // screen are built; a collapsed card renders just its title row.
                ScrollView {
                    LazyVStack(spacing: 0) {
                        ForEach(listEntries) { entry in
                            switch entry {
                            case .header(let key, let title, let count): sectionHeader(title, key: key, count: count)
                            case .row(let task): taskRow(task)
                            }
                        }
                        hiddenFooter
                    }
                    .padding(.vertical, 4)
                }
            }
        }
        .background(Color(nsColor: .windowBackgroundColor))
        .frame(minWidth: 320, minHeight: 300)
        .sheet(isPresented: $settingsPresented) { TaskTraceSettingsView(model: model) }
        .sheet(isPresented: Binding(get: { onboardingShown && !onboarded }, set: { if !$0 { onboarded = true } })) {
            OnboardingSheet(model: model, candidates: onboardingCandidates) {
                onboarded = true
                onboardingCandidates = []
            }
        }
        .onChange(of: model.harnesses) { _, harnesses in offerOnboarding(harnesses) }
        .onReceive(NotificationCenter.default.publisher(for: .init("tasktrace.openSettings"))) { _ in settingsPresented = true }
        .onAppear {
            if !initializedPinDetail { reconcileTasks(previous: []) }
        }
        .onChange(of: model.tasks) { previous, _ in
            if !projectFilter.isEmpty && !projects.contains(projectFilter) { projectFilter = "" }
            if !harnessFilter.isEmpty && !harnesses.contains(harnessFilter) { harnessFilter = "" }
            reconcileTasks(previous: previous)
        }
        .onChange(of: projectFilter) { _, _ in collapseFilteredTask() }
        .onChange(of: harnessFilter) { _, _ in collapseFilteredTask() }
        .onChange(of: showHidden) { _, _ in collapseFilteredTask() }
        .alert(pendingDeletion?.title ?? "", isPresented: Binding(get: { pendingDeletion != nil }, set: { if !$0 { pendingDeletion = nil } }),
               presenting: pendingDeletion) { deletion in
            Button(L("取消", "Cancel"), role: .cancel) {}
            Button(L("删除", "Delete"), role: .destructive) { perform(operation: deletion.action) }
        } message: { deletion in
            Text(deletion.message)
        }
    }

    /// Asked once: tools found on this Mac whose hooks are not in place yet.
    private func offerOnboarding(_ harnesses: [HarnessCapability]) {
        guard !onboarded, !harnesses.isEmpty, !onboardingShown else { return }
        onboardingCandidates = harnesses.filter { $0.detected && $0.hooksSupported && !$0.hooksOn }
        onboardingShown = true
    }

    private struct PendingDeletion {
        let title: String
        let message: String
        let action: @MainActor () async throws -> Void
    }

    private var header: some View {
        HStack(spacing: 10) {
            if searching {
                // The search field opens in place of the title, on the same line.
                TextField(L("搜索任务、状态或项目", "Search tasks, status or projects"), text: $searchText)
                    .textFieldStyle(.roundedBorder)
                    .controlSize(.small)
                    .focused($searchFocused)
                    .onExitCommand { searchText = ""; searching = false }
                    .onAppear { searchFocused = true }
            } else {
                Text(L("任务", "Tasks")).font(.headline)
                Text("\(visibleTasks.count)").font(.caption).foregroundStyle(.tertiary)
                Spacer(minLength: 0)
            }
            if model.isLoading { ProgressView().controlSize(.mini) }
            Button {
                searching.toggle()
                if !searching { searchText = "" }
            } label: {
                Image(systemName: "magnifyingglass").foregroundStyle(searching ? Color.accentColor : Color.secondary)
            }
            .buttonStyle(.plain)
            .keyboardShortcut("f", modifiers: .command)
            .help(L("搜索（⌘F）", "Search (⌘F)"))
            .accessibilityLabel(L("搜索任务", "Search tasks"))
            Button {
                windowPinned.toggle()
                onWindowPinChange?(windowPinned)
            } label: {
                Image(systemName: windowPinned ? "pin.square.fill" : "pin.square")
                    .foregroundStyle(windowPinned ? Color.accentColor : Color.secondary)
                    .frame(width: 22, height: 22)
                    .background(windowPinned ? Color.accentColor.opacity(0.1) : Color.clear,
                                in: RoundedRectangle(cornerRadius: 5))
            }
            .buttonStyle(.plain)
            .help(windowPinned ? L("取消窗口置顶", "Stop keeping the window on top") : L("让窗口保持在最前", "Keep the window on top"))
            .accessibilityLabel(windowPinned ? L("取消窗口置顶", "Stop keeping the window on top") : L("让窗口保持在最前", "Keep the window on top"))
            .accessibilityAddTraits(windowPinned ? .isSelected : [])
            Button {
                edgeDock.toggle()
                onEdgeDockChange?(edgeDock)
            } label: {
                Image(systemName: "rectangle.righthalf.inset.filled.arrow.right")
                    .foregroundStyle(edgeDock ? Color.accentColor : Color.secondary)
                    .frame(width: 22, height: 22)
                    .background(edgeDock ? Color.accentColor.opacity(0.1) : Color.clear,
                                in: RoundedRectangle(cornerRadius: 5))
            }
            .buttonStyle(.plain)
            .help(edgeDock ? L("关闭贴边自动隐藏", "Stop hiding at the screen edge")
                           : L("贴边自动隐藏：把窗口拖到屏幕左、右或上边缘，它会吸附并缩进边缘；鼠标碰到那条边时滑出",
                               "Hide at the screen edge: drag the window to the left, right or top edge and it docks there, sliding away until the pointer touches that edge"))
            .accessibilityLabel(L("贴边自动隐藏", "Hide at screen edge"))
            .accessibilityAddTraits(edgeDock ? .isSelected : [])
            // A popover, not a menu: a menu closes whenever its content changes,
            // and the list refreshes every few seconds.
            Button { filterOpen.toggle() } label: {
                Image(systemName: hasFilter ? "line.3.horizontal.decrease.circle.fill" : "line.3.horizontal.decrease")
            }
            .buttonStyle(.borderless)
            .help(L("按项目或工具筛选", "Filter by project or tool"))
            .accessibilityLabel(L("筛选项目、工具与刷新", "Filter projects and tools, refresh"))
            .popover(isPresented: $filterOpen, arrowEdge: .bottom) { filterPanel }
            Button { settingsPresented = true } label: { Image(systemName: "gearshape") }
                .buttonStyle(.borderless)
                .help(L("设置", "Settings"))
                .accessibilityLabel(L("设置", "Settings"))
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 11)
    }

    private var filterPanel: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(L("工具", "Tools")).font(.caption.weight(.medium)).foregroundStyle(.secondary)
            Picker("", selection: $harnessFilter) {
                Text(L("所有工具", "All tools")).tag("")
                ForEach(harnesses, id: \.self) { harness in
                    Text("\(harnessName(harness))（\(model.tasks.filter { $0.harness == harness && (showHidden || !$0.hidden) }.count)）").tag(harness)
                }
            }
            .pickerStyle(.radioGroup)
            .labelsHidden()
            Divider()
            Text(L("项目", "Projects")).font(.caption.weight(.medium)).foregroundStyle(.secondary)
            ScrollView {
                Picker("", selection: $projectFilter) {
                    Text(L("所有项目", "All projects")).tag("")
                    ForEach(projects, id: \.self) { path in Text(projectName(path)).help(path).tag(path) }
                }
                .pickerStyle(.radioGroup)
                .labelsHidden()
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxHeight: 240)
            Divider()
            Toggle(L("显示已隐藏的会话", "Show hidden sessions"), isOn: $showHidden)
            HStack {
                if hasFilter { Button(L("清除筛选", "Clear filters")) { projectFilter = ""; harnessFilter = ""; searchText = "" } }
                Spacer()
                Button(L("刷新", "Refresh")) { Task { await model.refresh(force: true) } }
            }
            .controlSize(.small)
        }
        .padding(14)
        .frame(width: 260)
    }

    @ViewBuilder
    private var hiddenFooter: some View {
        if !hiddenTasks.isEmpty {
            Button { showHidden.toggle() } label: {
                Text(showHidden ? L("收起已隐藏的会话", "Collapse hidden sessions") : L("已隐藏 \(hiddenTasks.count) 个自动化、临时目录或空会话", "\(hiddenTasks.count) automated, scratch or empty sessions hidden"))
                    .font(.caption)
                    .foregroundStyle(.tertiary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .padding(.horizontal, 16)
            .padding(.top, 14)
            .padding(.bottom, 10)
            .help(L("脚本运行（codex exec、claude -p）、子代理、宿主内部请求、临时目录和没有内容的会话默认隐藏；可在任务菜单中改为显示", "Scripted runs (codex exec, claude -p), sub-agents, host-internal requests, scratch folders and empty sessions are hidden by default; show one from its task menu"))
        }
    }

    private var emptyState: some View {
        VStack(alignment: .leading, spacing: 12) {
            if model.isLoading {
                Text(L("正在读取任务…", "Loading tasks…"))
            } else if !model.isConnected {
                Text(L("本地服务未连接", "Local service not connected"))
                Button(L("重试连接", "Retry")) { Task { await model.refresh() } }
            } else {
                Text(hasFilter ? L("没有符合筛选的任务", "No tasks match the filters") : L("还没有任务", "No tasks yet"))
                Text(L("Codex、Claude Code 等工具里的工作会自动出现在这里。", "Work in Codex, Claude Code and other tools appears here automatically."))
                    .font(.caption).foregroundStyle(.tertiary)
                if !hiddenTasks.isEmpty {
                    Button(L("显示 \(hiddenTasks.count) 个已隐藏的会话", "Show \(hiddenTasks.count) hidden sessions")) { showHidden = true }
                        .buttonStyle(.borderless).font(.caption)
                }
            }
        }
        .font(.callout)
        .foregroundStyle(.secondary)
        .padding(18)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private enum ListEntry: Identifiable {
        case header(key: String, title: String, count: Int)
        case row(TaskSummary)
        var id: String {
            switch self {
            case .header(let key, _, _): return "section:" + key
            case .row(let task): return task.id
            }
        }
    }

    private var listEntries: [ListEntry] {
        var entries: [ListEntry] = []
        for section in sections {
            entries.append(.header(key: section.key, title: section.title, count: section.tasks.count))
            if !collapsedSections.contains(section.key) {
                entries.append(contentsOf: section.tasks.map { ListEntry.row($0) })
            }
        }
        return entries
    }

    private func sectionHeader(_ title: String, key: String, count: Int) -> some View {
        Button {
            if collapsedSections.contains(key) { collapsedSections.remove(key) }
            else { collapsedSections.insert(key) }
        } label: {
            HStack(spacing: 6) {
                Image(systemName: collapsedSections.contains(key) ? "chevron.right" : "chevron.down")
                    .font(.system(size: 9, weight: .semibold))
                Text(title).font(.caption.weight(.medium))
                if collapsedSections.contains(key) {
                    Text("\(count)").font(.caption).foregroundStyle(.tertiary)
                }
                Spacer(minLength: 0)
            }
            .foregroundStyle(.secondary)
            .padding(.horizontal, 16)
            .padding(.top, 10)
            .padding(.bottom, 3)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("\(collapsedSections.contains(key) ? L("展开", "Expand") : L("收起", "Collapse"))\(title)")
    }

    private func taskRow(_ task: TaskSummary) -> some View {
        let expanded = model.isOpen(task.id)
        let hovered = hoveredTaskID == task.id
        let provisional = task.titleDisplaySource == "provisional"
        // A pinned or open card keeps its pin in view; otherwise the pin appears on hover with the other buttons,
        // and the time sits flush right.
        let pinShown = task.pinned || expanded
        let pinButton = Button {
                    setTaskPin(task, pinned: !task.pinned)
                } label: {
                    Image(systemName: task.pinned ? "pin.fill" : "pin")
                        .font(.system(size: 11))
                        .foregroundStyle(task.pinned ? Color.accentColor : Color.secondary)
                        .frame(width: 18, height: 22)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .hoverLabel(task.pinned ? L("取消固定", "Unpin") : L("固定（置顶并自动更新）", "Pin (on top, kept updated)"))
                .disabled(busy || !model.isConnected)
        return VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .center, spacing: 8) {
                HStack(alignment: .center, spacing: 0) {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        if let harness = task.harness, !harness.isEmpty {
                            harnessChip(harness)  // On every card: the tool is visible without reading the section title.
                        }
                        if let titleDraft = drafts[draftKey(.title, taskID: task.id)] {
                            InlineEditor(text: Binding(get: { drafts[draftKey(.title, taskID: task.id)] ?? titleDraft },
                                                       set: { drafts[draftKey(.title, taskID: task.id)] = $0 }),
                                         font: .system(size: 13, weight: .semibold), multiline: false,
                                         onCommit: { saveTitle(task) },
                                         onCancel: { drafts.removeValue(forKey: draftKey(.title, taskID: task.id)) })
                                .layoutPriority(1)
                        } else {
                            Text(task.title)
                                .font(.system(size: 13, weight: expanded ? .semibold : .regular))
                                .italic(provisional)
                                .foregroundStyle(task.hidden || provisional ? Color.secondary : Color.primary)
                                .lineLimit(expanded ? 3 : 1)
                                .truncationMode(.tail)
                                .multilineTextAlignment(.leading)
                                .layoutPriority(1)
                        }
                        statusTag(task)
                        Spacer(minLength: 0)
                    }
                    .contentShape(Rectangle())
                }
                .contentShape(Rectangle())
                // Double-click renames in place; a single click opens or closes the card.
                .taps(enabled: drafts[draftKey(.title, taskID: task.id)] == nil,
                      single: { toggleTask(task.id) },
                      double: {
                          let key = draftKey(.title, taskID: task.id)
                          if drafts[key] == nil { drafts[key] = task.title }
                      })
                .accessibilityAddTraits(.isButton)
                .help(rowHelp(task) + L("\n双击改名", "\nDouble-click to rename"))
                .accessibilityLabel(L("\(task.title)，\(runtimeLabel(task.runtimeState))，\(task.unreadCount) 条新进展，\(expanded ? "收起" : "展开")详情",
                                      "\(task.title), \(runtimeLabel(task.runtimeState)), \(task.unreadCount) new updates, \(expanded ? "collapse" : "expand") details"))
                // One slot at the right: the new-turn count and the time; on hover the buttons take their place.
                ZStack(alignment: .trailing) {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        if task.unreadCount > 0 && !expanded {
                            // The only read/unread mark: opening the card counts as reading it.
                            Text(L("\(task.unreadCount) 新", "\(task.unreadCount) new"))
                                .font(.system(size: 10, weight: .semibold))
                                .foregroundStyle(Color.accentColor)
                                .fixedSize()
                        }
                        if !expanded {
                            Text(relativeTime(task.activityAt))
                                .font(.system(size: 11))
                                .foregroundStyle(.tertiary)
                                .monospacedDigit()
                                .fixedSize()
                        }
                    }
                    .opacity(hovered ? 0 : 1)
                    .allowsHitTesting(false)
                    HStack(spacing: 8) {
                        Button {
                            perform { try await model.setFixed(taskID: task.id, target: "title", fixed: task.titleDisplaySource != "user") }
                        } label: {
                            Image(systemName: task.titleDisplaySource == "user" ? "lock.fill" : "lock.open")
                                .font(.system(size: 10))
                                .foregroundStyle(task.titleDisplaySource == "user" ? Color.accentColor : Color.secondary)
                                .frame(width: 16, height: 22)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .hoverLabel(task.titleDisplaySource == "user" ? L("解锁名称", "Unlock name") : L("锁定名称", "Lock name"))
                        Button {
                            setVisibility(task.id, task.hidden ? "shown" : "hidden")
                        } label: {
                            Image(systemName: task.hidden ? "eye" : "eye.slash")
                                .font(.system(size: 10))
                                .foregroundStyle(Color.secondary)
                                .frame(width: 16, height: 22)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .hoverLabel(task.hidden ? L("在列表中显示", "Show in list") : L("从列表隐藏", "Hide from list"))
                        if !pinShown { pinButton }
                    }
                    .opacity(hovered ? 1 : 0)
                    .allowsHitTesting(hovered)
                    .disabled(busy || !model.isConnected)
                }
                if pinShown { pinButton }
            }
            .padding(.leading, 12)
            .padding(.trailing, 12)
            .padding(.vertical, 7)
            .background(expanded || hovered ? Color.primary.opacity(0.04) : Color.clear,
                        in: RoundedRectangle(cornerRadius: 6))
            .padding(.horizontal, 4)
            .contextMenu { rowMenu(task) }
            .onHover { hovering in
                if hovering { hoveredTaskID = task.id }
                else if hoveredTaskID == task.id { hoveredTaskID = nil }
            }
            if expanded {
                Group {
                    if let detail = model.details[task.id] {
                        taskDetail(detail, summary: task)
                    } else {
                        HStack(spacing: 8) {
                            ProgressView().controlSize(.small)
                            Text(L("正在读取…", "Loading…")).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
                .padding(.leading, 30)
                .padding(.trailing, 16)
                .padding(.top, 4)
                .padding(.bottom, 14)
                Divider().padding(.horizontal, 16)
            }
        }
    }

    private func rowHelp(_ task: TaskSummary) -> String {
        var lines = [task.title]
        if !task.status.isEmpty { lines.append(task.status) }
        if !task.nextStep.isEmpty { lines.append(L("下一步：", "Next: ") + task.nextStep) }
        switch task.titleDisplaySource {
        case "provisional": lines.append(L("暂定名：等 AI 归纳后会换成短任务名", "Provisional name: AI will give it a short name"))
        case "session": lines.append(L("名称来自原会话标题", "Name from the original session title"))
        case "user": lines.append(L("名称由你设定", "Name set by you"))
        default: break
        }
        if let cwd = task.cwd { lines.append(projectName(cwd) + (task.harness.map { " · " + harnessName($0) } ?? "")) }
        return lines.joined(separator: "\n")
    }

    private func harnessChip(_ harness: String) -> some View {
        Text(harnessShort(harness))
            .font(.system(size: 9, weight: .semibold, design: .rounded))
            .foregroundStyle(harnessColor(harness))
            .padding(.horizontal, 4)
            .padding(.vertical, 1)
            .background(harnessColor(harness).opacity(0.12), in: RoundedRectangle(cornerRadius: 3))
            .lineLimit(1)
            .fixedSize()
            .help(harnessName(harness))
            .accessibilityLabel(harnessName(harness))
    }

    /// One status tag per card, most urgent first. Amber means it needs you,
    /// red an error, blue work in progress; quiet states fade out with time.
    @ViewBuilder
    private func statusTag(_ task: TaskSummary) -> some View {
        let age = Date().timeIntervalSince(traceDate(task.lastEventAt ?? task.activityAt))
        let tag: (String, Color, String)? = {
            switch task.runtimeState {
            case "waiting": return (L("待授权", "Needs approval"), .orange, L("在等你批准一个操作", "Waiting for you to approve an action"))
            case "asking": return (L("待回答", "Needs answer"), .orange, L("AI 向你提了问题，在等回答", "The AI asked you a question and is waiting"))
            case "failed":
                return task.unreadCount > 0 || age < 86400 ? (L("出错", "Failed"), .red, L("这一轮因错误结束", "The turn ended with an error")) : nil
            case "running":
                let label = task.activeSubagents > 0 ? L("进行中 ·\(task.activeSubagents) 个子任务", "Working · \(task.activeSubagents) subtasks") : L("进行中", "Working")
                return (label, .blue, L("AI 正在工作", "The AI is working"))
            case "awaiting_user", "idle", "ready", "stale":
                if task.nextOwner == "user" {
                    return (L("等你决定", "Your call"), .orange, L("下一步在等你：决定、回答或确认", "The next step waits on you: a decision, an answer or a review"))
                }
                if task.runtimeState == "stale" {
                    let minutes = Int(age / 60)
                    return age < 86400 ? (L("\(minutes) 分钟无动静", "Quiet \(minutes) min"), .gray,
                                          L("进行中但很久没有新事件，可能卡住或已退出", "Was working but no events for a while; it may be stuck or closed")) : nil
                }
                if task.runtimeState != "awaiting_user" { return nil }
                if task.unreadCount > 0 { return (L("新回复", "New reply"), .green, L("AI 回复了这一轮，你还没看", "The AI replied to this turn and you have not looked yet")) }
                return age < 7200 ? (L("已回复", "Replied"), .secondary, L("AI 回复了这一轮，轮到你", "The AI replied to this turn; your move")) : nil
            case "interrupted":
                return age < 3600 ? (L("已中断", "Interrupted"), .gray, L("这一轮被中断", "The turn was interrupted")) : nil
            default: return nil
            }
        }()
        if let (label, color, help) = tag {
            Text(label)
                .font(.system(size: 10, weight: .medium))
                .foregroundStyle(color)
                .padding(.horizontal, 5)
                .padding(.vertical, 1)
                .background(color.opacity(0.12), in: Capsule())
                .fixedSize()
                .help(help)
                .symbolEffect(.pulse, options: .repeating, isActive: task.runtimeState == "running")
        }
    }

    @ViewBuilder
    private func rowMenu(_ task: TaskSummary) -> some View {
        Button(task.pinned ? L("取消固定", "Unpin") : L("固定", "Pin")) { setTaskPin(task, pinned: !task.pinned) }
        Button(L("修改名称", "Rename")) {
            let key = draftKey(.title, taskID: task.id)
            if drafts[key] == nil { drafts[key] = task.title }
        }
        if task.jump != nil {
            Button(L("在终端中恢复会话", "Resume Session in Terminal")) { openSession(task.id) }
        }
        Divider()
        if task.hidden {
            Button(L("在列表中显示", "Show in list")) { setVisibility(task.id, "shown") }
        } else {
            Button(L("隐藏", "Hide")) { setVisibility(task.id, "hidden") }
        }
        Button(L("添加便签", "Add note")) {
            expandTask(task.id)
            let key = draftKey(.notes, taskID: task.id)
            if drafts[key] == nil { drafts[key] = "" }
        }
        Divider()
        Button(L("删除卡片…", "Delete card…"), role: .destructive) {
            pendingDeletion = PendingDeletion(
                title: L("删除「\(task.title)」？", "Delete \"\(task.title)\"?"),
                message: L("卡片从列表中移除，会话 AI 也不再收到它。数据库里保留原始记录，可以恢复。",
                           "The card leaves the list and the session AI no longer receives it. The records stay in the database and can be recovered."),
                action: { try await model.deleteTask(taskID: task.id) })
        }
    }

    // MARK: - Detail

    private func taskDetail(_ task: TraceTask, summary row: TaskSummary) -> some View {
        let unread = task.nodes.flatMap(\.sources).filter { !$0.read }.map(\.id)
        return VStack(alignment: .leading, spacing: 11) {
            if let suggestion = task.topicSuggestion { topicSuggestion(suggestion, task: task) }
            if let error = task.summaryError, !error.isEmpty {
                Text(L("归纳失败：\(error)", "Summary failed: \(error)")).font(.caption).foregroundStyle(.orange).textSelection(.enabled)
            }
            overview(task)
            notesBlock(task)
            pathView(task, finished: row.nextOwner == "none")
        }
        // Seen once the card has been open for a moment.
        .task(id: task.id + ":" + unread.joined(separator: ",")) {
            guard !unread.isEmpty else { return }
            try? await Task.sleep(nanoseconds: 1_500_000_000)
            guard !Task.isCancelled, model.isOpen(task.id) else { return }
            try? await model.markRead(taskID: task.id, sourceIDs: unread)
        }
    }

    /// Why (goal), where (status), what next — the three questions on return.
    @ViewBuilder
    private func overview(_ task: TraceTask) -> some View {
        // No card yet: nothing was written by an AI or by hand. The title is all there is to show.
        let blank = task.summary.isEmpty && task.status.isEmpty && task.nextStep.isEmpty && task.stages.isEmpty
            && !isEditing(.summary, taskID: task.id) && !isEditing(.status, taskID: task.id) && !isEditing(.nextStep, taskID: task.id)
        VStack(alignment: .leading, spacing: 6) {
            if blank {
                Text(task.liveCapture ? L("AI 还没有更新这张卡片", "The AI has not updated this card yet")
                                      : L("尚未启用任务卡更新，请在设置中启用", "Card updates are not turned on. Turn them on in Settings"))
                    .font(.callout).foregroundStyle(.secondary)
                    .help(task.liveCapture
                          ? L("这个会话已接入，AI 在任务有进展时会写卡片", "This session is connected; the AI writes the card once the task moves")
                          : L("这个会话来自工具的历史记录。在设置 → AI 工具里打开这个工具，之后新开的会话会自动更新",
                              "This session comes from the tool's history. Turn the tool on in Settings → AI tools; new sessions then update on their own"))
            }
            if !task.summary.isEmpty || isEditing(.summary, taskID: task.id) {
                labeled("scope", color: .primary, help: L("背景", "Background"), fix: (task, "summary")) { editableText(.summary, task: task) }
            }
            if !task.status.isEmpty || isEditing(.status, taskID: task.id) {
                labeled("flag", color: .primary, help: L("现状", "Status"), fix: (task, "status")) { editableText(.status, task: task) }
            }
            if !task.nextStep.isEmpty || isEditing(.nextStep, taskID: task.id) {
                labeled("arrow.turn.down.right", color: .accentColor, help: L("下一步", "Next step"), fix: (task, "next_step")) { editableText(.nextStep, task: task) }
            }
        }
    }

    private func labeled<Content: View>(_ symbol: String, color: Color, help: String, fix: (TraceTask, String)? = nil,
                                        @ViewBuilder content: () -> Content) -> some View {
        let key = fix.map { $0.0.id + "::fix:" + $0.1 } ?? ""
        return HStack(alignment: .firstTextBaseline, spacing: 7) {
            Image(systemName: symbol).font(.system(size: 10)).foregroundStyle(color.opacity(0.7)).frame(width: 12)
                .accessibilityLabel(help)
            content()
            if let (task, field) = fix {
                fixedToggle(task: task, target: field, fixed: task.manualFields.contains(field), key: key)
            }
        }
        // The whole row, including the empty space and the lock, is one hover area.
        .contentShape(Rectangle())
        // Which line this is (background, status, next step), without replacing what VoiceOver reads.
        .onHover { hovering in
            if hovering { HoverLabelPanel.shared.show(help) } else { HoverLabelPanel.shared.hide(help) }
        }
        .onDisappear { HoverLabelPanel.shared.hide(help) }
        .onHover { hovering in
            guard !key.isEmpty else { return }
            if hovering { hoveredItem = key } else if hoveredItem == key { hoveredItem = nil }
        }
    }

    /// The person's "fixed" mark: shown on hover; AI never rewrites fixed text.
    /// Editing by hand turns it on; it can be turned off or on at any time.
    private func fixedToggle(task: TraceTask, target: String, fixed: Bool, key: String) -> some View {
        Button {
            perform { try await model.setFixed(taskID: task.id, target: target, fixed: !fixed) }
        } label: {
            Image(systemName: fixed ? "lock.fill" : "lock.open")
                .font(.system(size: 10))
                .foregroundStyle(fixed ? Color.accentColor : Color.secondary)
                .frame(width: 16, height: 16)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        // Nearly invisible rather than 0: a fully transparent view is not hit-tested,
        // so moving onto the lock would count as leaving the row.
        .opacity(hoveredItem == key ? 1 : 0.011)
        .hoverLabel(fixed ? L("解锁", "Unlock") : L("锁定", "Lock"))
        .disabled(busy || !model.isConnected)
    }

    @ViewBuilder
    private func notesBlock(_ task: TraceTask) -> some View {
        if isEditing(.notes, taskID: task.id) {
            editor(.notes, task: task)
        } else if task.notes.isEmpty {
            EmptyView()  // Add a note from the card's right-click menu.
        } else {
            HStack(alignment: .top, spacing: 6) {
                Image(systemName: "note.text").font(.system(size: 11)).foregroundStyle(.secondary).padding(.top, 2)
                editableText(.notes, task: task)
            }
            .padding(8)
            .background(Color.yellow.opacity(0.09), in: RoundedRectangle(cornerRadius: 6))
            .contextMenu {
                Button(L("编辑", "Edit")) { beginEditing(.notes, task: task) }
                Button(L("复制", "Copy")) { copy(task.notes, marker: task.id + "::notes") }
                Divider()
                Button(L("删除便签", "Delete note"), role: .destructive) {
                    perform { try await model.updateTask(id: task.id, changes: ["notes": ""]) }
                }
            }
            .help(L("个人便签：只有你能修改，AI 不会改动", "Personal note: only you can edit it; AI never changes it"))
        }
    }

    // MARK: - Execution path

    private enum PathEntry: Identifiable {
        case node(TraceNode)
        case decision(TraceDecision)
        var id: String {
            switch self {
            case .node(let node): return node.id
            case .decision(let decision): return decision.id
            }
        }
    }

    /// Trace points in time order; each decision sits right after the turn it was made in.
    private func pathEntries(_ task: TraceTask) -> [PathEntry] {
        let statements = Set(task.decisions.map { normalizedStatement($0.statement) })
        let nodes = task.nodes.filter { $0.kind != "decision" || !statements.contains(normalizedStatement($0.summary)) }
        let nodeIDs = Set(nodes.map(\.id))
        var anchored: [String: [TraceDecision]] = [:]
        var loose: [TraceDecision] = []
        // Working agreements are not part of the path; they sit behind "约定" in its header.
        // Merged decisions are listed under the decision they were merged into.
        for decision in task.decisions.filter({ $0.category != "practice" && !$0.merged }).sorted(by: { ($0.position ?? 0) < ($1.position ?? 0) }) {
            if let node = decision.nodeID, nodeIDs.contains(node) { anchored[node, default: []].append(decision) }
            else { loose.append(decision) }
        }
        var result: [PathEntry] = []
        var pendingLoose = loose.sorted { traceDate($0.createdAt) < traceDate($1.createdAt) }
        for node in nodes {
            while let first = pendingLoose.first, traceDate(first.createdAt) < traceDate(node.createdAt) {
                result.append(.decision(first)); pendingLoose.removeFirst()
            }
            result.append(.node(node))
            for decision in anchored[node.id] ?? [] { result.append(.decision(decision)) }
        }
        result.append(contentsOf: pendingLoose.map { .decision($0) })
        return result
    }

    /// One visible line of the path: a step or decision, a finished phase
    /// (collapsed to one line), or a run of rounds no AI has placed yet.
    private struct PathRow: Identifiable {
        enum Kind { case item, phase, pending }
        let kind: Kind
        let entries: [PathEntry]
        let phase: TracePhase?
        let rounds: [TraceNode]
        var id: String {
            switch kind {
            case .item: return entries[0].id
            case .phase: return "phase:" + (phase?.id ?? "")
            case .pending: return "pending:" + (rounds.first?.id ?? "")
            }
        }
    }

    private func pathRows(_ task: TraceTask) -> [PathRow] {
        let done = Dictionary(uniqueKeysWithValues: task.phases.filter { $0.state == "done" }.map { ($0.id, $0) })
        let nodePhase = Dictionary(uniqueKeysWithValues: task.nodes.map { ($0.id, $0.phaseID) })
        var rows: [PathRow] = []
        let entries = pathEntries(task)
        func phaseOf(_ entry: PathEntry) -> String? {
            switch entry {
            case .node(let node): return node.phaseID
            case .decision(let decision): return decision.nodeID.flatMap { nodePhase[$0] ?? nil }
            }
        }
        // A finished phase is one row, where its last step is, even when its steps are not adjacent.
        var phaseEntries: [String: [PathEntry]] = [:]
        var phaseEnd: [String: Int] = [:]
        for (index, entry) in entries.enumerated() {
            if let id = phaseOf(entry), done[id] != nil { phaseEntries[id, default: []].append(entry); phaseEnd[id] = index }
        }
        for (index, entry) in entries.enumerated() {
            var pendingNode: TraceNode?
            if case .node(let node) = entry, node.isPending { pendingNode = node }
            if let id = phaseOf(entry), let phase = done[id] {
                if phaseEnd[id] == index {
                    rows.append(PathRow(kind: .phase, entries: phaseEntries[id] ?? [], phase: phase, rounds: []))
                }
            } else if let node = pendingNode {
                if let last = rows.last, last.kind == .pending {
                    rows[rows.count - 1] = PathRow(kind: .pending, entries: [], phase: nil, rounds: last.rounds + [node])
                } else {
                    rows.append(PathRow(kind: .pending, entries: [], phase: nil, rounds: [node]))
                }
            } else {
                rows.append(PathRow(kind: .item, entries: [entry], phase: nil, rounds: []))
            }
        }
        // A single pending round is shown as itself.
        return rows.map { row in
            row.kind == .pending && row.rounds.count == 1
                ? PathRow(kind: .item, entries: [.node(row.rounds[0])], phase: nil, rounds: []) : row
        }
    }

    @ViewBuilder
    private func pathEntryView(_ entry: PathEntry, task: TraceTask, isLast: Bool) -> some View {
        switch entry {
        case .node(let node): timelineNode(node, task: task, isLast: isLast)
        case .decision(let decision): timelineDecision(decision, task: task, isLast: isLast)
        }
    }

    @ViewBuilder
    private func pathRowView(_ row: PathRow, task: TraceTask, isLast: Bool, isTrailing: Bool) -> some View {
        switch row.kind {
        case .item:
            pathEntryView(row.entries[0], task: task, isLast: isLast)
        case .phase:
            phaseRow(row, task: task, isLast: isLast)
        case .pending:
            pendingRow(row.rounds, task: task, isLast: isLast, trailing: isTrailing)
        }
    }

    /// A finished sub-goal on one line, marked with the strongest point inside it.
    private func phaseRow(_ row: PathRow, task: TraceTask, isLast: Bool) -> some View {
        let key = task.id + "::phase:" + (row.phase?.id ?? "")
        let expanded = expandedLists.contains(key)
        let kinds: [String] = row.entries.map {
            switch $0 {
            case .node(let node): return node.kind
            case .decision: return "decision"
            }
        }
        let mark = ["milestone", "issue", "pivot", "decision"].first { kinds.contains($0) } ?? "progress"
        let dates = row.entries.compactMap { entry -> String? in
            if case .node(let node) = entry { return node.createdAt }
            return nil
        }
        let range = dates.isEmpty ? "" : (shortTime(dates.first!) == shortTime(dates.last!) ? shortTime(dates.first!)
                                          : shortTime(dates.first!) + "～" + shortTime(dates.last!))
        let unread = row.entries.reduce(0) { total, entry in
            if case .node(let node) = entry { return total + node.unreadCount }
            return total
        }
        return HStack(alignment: .top, spacing: 9) {
            RoundedRectangle(cornerRadius: 2).fill(nodeColor(mark)).frame(width: 7, height: 7).padding(.top, 5)
                .hoverLabel(L("已完成的阶段（", "Finished phase (") + nodeKind(mark) + L("）", ")"))
            VStack(alignment: .leading, spacing: 7) {
                HStack(alignment: .top, spacing: 6) {
                    Text(row.phase?.title ?? L("阶段", "Phase")).font(.callout.weight(.medium))
                        .lineLimit(expanded ? nil : 2).frame(maxWidth: .infinity, alignment: .leading)
                    Text(range).font(.system(size: 10)).foregroundStyle(.quaternary).monospacedDigit().padding(.top, 2)
                    Image(systemName: expanded ? "chevron.down" : "chevron.right").font(.system(size: 9))
                        .foregroundStyle(.tertiary).frame(width: 16).padding(.top, 3)
                }
                .contentShape(Rectangle())
                .onTapGesture { if expanded { expandedLists.remove(key) } else { expandedLists.insert(key) } }
                .contextMenu { foldBeforeButton(row.id, task: task) }
                .accessibilityAddTraits(.isButton)
                .help(L("\(row.entries.count) 个步骤，单击展开", "\(row.entries.count) steps; click to expand"))
                if expanded {
                    VStack(alignment: .leading, spacing: 0) {
                        ForEach(Array(row.entries.enumerated()), id: \.element.id) { index, entry in
                            pathEntryView(entry, task: task, isLast: index == row.entries.count - 1)
                        }
                    }
                    .padding(.leading, 2)
                }
            }
            .padding(.bottom, isLast ? 0 : 11)
        }
        .background(alignment: .leading) { connector(isLast) }
    }

    /// Rounds no AI has placed yet, as one line; the newest one is spelled out.
    private func pendingRow(_ rounds: [TraceNode], task: TraceTask, isLast: Bool, trailing: Bool) -> some View {
        let key = task.id + "::pending:" + (rounds.first?.id ?? "")
        let expanded = expandedLists.contains(key)
        let unread = rounds.reduce(0) { $0 + $1.unreadCount }
        let latest = rounds.last?.summary ?? ""
        let fresh = trailing && (unread > 0 || Date().timeIntervalSince(traceDate(rounds.last?.createdAt ?? "")) < 86400)
        return HStack(alignment: .top, spacing: 9) {
            Group {
                if fresh { Circle().strokeBorder(Color.blue, lineWidth: 1.3) } else { Circle().fill(Color.gray.opacity(0.5)) }
            }
            .frame(width: 7, height: 7).padding(.top, 5)
            VStack(alignment: .leading, spacing: 7) {
                HStack(alignment: .top, spacing: 6) {
                    Text((fresh ? L("新进展（\(rounds.count) 轮）：", "New progress (\(rounds.count) turns): ") : L("\(rounds.count) 轮对话：", "\(rounds.count) turns: ")) + latest)
                        .font(.callout).foregroundStyle(fresh ? Color.primary : Color.secondary)
                        .lineLimit(2).frame(maxWidth: .infinity, alignment: .leading)
                    Text(shortTime(rounds.last?.createdAt ?? "")).font(.system(size: 10)).foregroundStyle(.quaternary)
                        .monospacedDigit().padding(.top, 2)
                    Image(systemName: expanded ? "chevron.down" : "chevron.right").font(.system(size: 9))
                        .foregroundStyle(.tertiary).frame(width: 16).padding(.top, 3)
                }
                .contentShape(Rectangle())
                .onTapGesture { if expanded { expandedLists.remove(key) } else { expandedLists.insert(key) } }
                .accessibilityAddTraits(.isButton)
                .help(trailing ? L("会话里的 AI 还没有把这些轮次归入步骤；单击查看每一轮", "The session AI has not placed these turns into steps yet; click to see each turn") : L("这些轮次尚未归纳；单击查看每一轮", "These turns are not summarized; click to see each turn"))
                if expanded {
                    VStack(alignment: .leading, spacing: 0) {
                        ForEach(Array(rounds.enumerated()), id: \.element.id) { index, node in
                            timelineNode(node, task: task, isLast: index == rounds.count - 1)
                        }
                    }
                }
            }
            .padding(.bottom, isLast ? 0 : 11)
        }
        .background(alignment: .leading) { connector(isLast) }
    }

    /// The path: how the task got here. A few periods of work, oldest first, the last one current, with a
    /// pivot where the direction changed. A period opens to the turns it covers.
    @ViewBuilder
    private func pathView(_ task: TraceTask, finished: Bool) -> some View {
        let turns = pathTurns(task)
        // A question and its answer have no path to show.
        if !task.stages.isEmpty && turns.count > 3 {
            let groups = stageTurns(task.stages, turns)
            let lastStage = task.stages.lastIndex { !$0.isPivot }
            let collapseKey = task.id + "::trace-collapsed"
            let collapsed = expandedLists.contains(collapseKey)
            VStack(alignment: .leading, spacing: 0) {
                Button {
                    if collapsed { expandedLists.remove(collapseKey) } else { expandedLists.insert(collapseKey) }
                } label: {
                    HStack(spacing: 4) {
                        Image(systemName: collapsed ? "chevron.right" : "chevron.down").font(.system(size: 9, weight: .semibold))
                        Text(L("路径", "Path")).font(.caption.weight(.medium))
                        if collapsed { Text("\(task.stages.count)").font(.caption).foregroundStyle(.tertiary) }
                        Spacer(minLength: 0)
                    }
                    .foregroundStyle(.secondary)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .hoverLabel(collapsed ? L("展开路径", "Expand path") : L("收起路径", "Collapse path"))
                .padding(.bottom, collapsed ? 0 : 7)
                if !collapsed {
                ForEach(Array(task.stages.enumerated()), id: \.element.id) { index, stage in
                    stageRow(stage, task: task, turns: groups[index] ?? [], current: index == lastStage, finished: finished && index == lastStage,
                             isLast: index == task.stages.count - 1,
                             // Stages first written together share one start: their turns sit under the last of them.
                             shared: index > 0 && !stage.isPivot && task.stages[..<index].contains { !$0.isPivot && $0.startedAt == stage.startedAt })
                }
                }
            }
        }
    }

    private func pathTurns(_ task: TraceTask) -> [TraceSource] {
        task.nodes.flatMap(\.sources).sorted { traceDate($0.createdAt) < traceDate($1.createdAt) }
    }

    /// Each turn belongs to the last stage that had started by then; turns from before any start go to the first.
    private func stageTurns(_ stages: [TraceStage], _ turns: [TraceSource]) -> [Int: [TraceSource]] {
        let starts = stages.enumerated().filter { !$0.element.isPivot }
            .map { (index: $0.offset, date: traceDate($0.element.startedAt ?? "")) }
        guard let first = starts.first else { return [:] }
        let earliest = starts.last { $0.date == first.date }?.index ?? first.index
        var result: [Int: [TraceSource]] = [:]
        for turn in turns {
            let date = traceDate(turn.createdAt)
            result[starts.last { $0.date <= date }?.index ?? earliest, default: []].append(turn)
        }
        return result
    }

    private func stageRow(_ stage: TraceStage, task: TraceTask, turns: [TraceSource], current: Bool, finished: Bool, isLast: Bool, shared: Bool) -> some View {
        let key = task.id + "::stage:" + stage.title
        let readable = turns.filter { !$0.excerpt.isEmpty }
        let open = (expandedNodes.contains(key) || demoStages.contains(stage.title)) && !readable.isEmpty
        return HStack(alignment: .top, spacing: 9) {
            Group {
                if stage.isPivot {
                    // The path runs downwards, so the fork opens downwards too.
                    Image(systemName: "arrow.triangle.branch").font(.system(size: 9, weight: .semibold)).foregroundStyle(Color.secondary.opacity(0.6))
                        .rotationEffect(.degrees(180))
                } else if finished {
                    Image(systemName: "checkmark.circle.fill").font(.system(size: 9)).foregroundStyle(Color.green)
                } else {
                    Circle().fill(current ? Color.accentColor : Color.secondary.opacity(0.4)).frame(width: 7, height: 7)
                }
            }
            .frame(width: 7, height: 7).padding(.top, 5)
            .hoverLabel(stage.isPivot ? L("转向", "Pivot") : finished ? L("已完成", "Done") : current ? L("当前", "Current") : L("路径点", "Path point"))
            VStack(alignment: .leading, spacing: 7) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    if let draft = nodeDrafts[key] {
                        InlineEditor(text: Binding(get: { nodeDrafts[key] ?? draft }, set: { nodeDrafts[key] = $0 }),
                                     onCommit: { saveStage(stage, task: task, key: key) },
                                     onCancel: { nodeDrafts.removeValue(forKey: key) })
                            .frame(maxWidth: .infinity, alignment: .leading)
                    } else {
                        Text((stage.isPivot ? L("转向：", "Pivot: ") : "") + stage.title)
                            .font(current ? .callout.weight(.medium) : .callout)
                            .foregroundStyle(current ? Color.primary : Color.secondary)
                            .multilineTextAlignment(.leading)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    Text(stageMeta(stage, turns: turns, shared: shared))
                        .font(.system(size: 10)).foregroundStyle(.tertiary).monospacedDigit().fixedSize()
                    if !readable.isEmpty {
                        Image(systemName: open ? "chevron.down" : "chevron.right")
                            .font(.system(size: 8, weight: .semibold)).foregroundStyle(.tertiary)
                    }
                    Button {
                        perform { try await model.editStage(taskID: task.id, title: stage.title, fixed: !stage.isFixed) }
                    } label: {
                        Image(systemName: stage.isFixed ? "lock.fill" : "lock.open").font(.system(size: 10))
                            .foregroundStyle(stage.isFixed ? Color.accentColor : Color.secondary)
                            .frame(width: 16, height: 16).contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .opacity(hoveredItem == key ? 1 : stage.isFixed ? 0.5 : 0.011)
                    .hoverLabel(stage.isFixed ? L("解锁：AI 可以再改写它", "Unlock: AI may reword it again") : L("锁定：AI 保持原样", "Lock: AI keeps it as written"))
                    .disabled(busy || !model.isConnected)
                }
                .contentShape(Rectangle())
                .onHover { hovering in
                    if hovering { hoveredItem = key } else if hoveredItem == key { hoveredItem = nil }
                }
                // As in the list above: a single click opens the turns, a double click rewords in place.
                .taps(enabled: nodeDrafts[key] == nil,
                      single: { if !readable.isEmpty { if open { expandedNodes.remove(key) } else { expandedNodes.insert(key) } } },
                      double: { nodeDrafts[key] = stage.title })
                .help(readable.isEmpty
                      ? (turns.isEmpty ? L("双击编辑", "Double-click to edit")
                                       : L("这些轮次没有保存原话（见设置里的「会话历史」）；双击编辑", "No text was kept for these turns (see History in Settings); double-click to edit"))
                      : L("单击查看这一段的原话，双击编辑", "Click for this period's turns, double-click to edit"))
                .accessibilityAddTraits(.isButton)
                .contextMenu {
                    Button(L("编辑", "Edit")) { nodeDrafts[key] = stage.title }
                    Button(L("复制", "Copy")) { copy(stage.title, marker: key) }
                    Button(stage.isFixed ? L("解锁", "Unlock") : L("锁定", "Lock")) {
                        perform { try await model.editStage(taskID: task.id, title: stage.title, fixed: !stage.isFixed) }
                    }
                    Divider()
                    Button(L("删除", "Delete"), role: .destructive) {
                        perform { try await model.editStage(taskID: task.id, title: stage.title, delete: true) }
                    }
                }
                if open { stageTurnList(readable, key: key, task: task) }
            }
            .padding(.bottom, isLast ? 0 : 9)
        }
        .background(alignment: .leading) { connector(isLast) }
    }

    /// "9 轮 · 11/15": how many turns the period covers and when it began. A pivot shows its date only.
    private func stageMeta(_ stage: TraceStage, turns: [TraceSource], shared: Bool) -> String {
        if stage.isPivot { return stage.startedAt.map(shortTime) ?? "" }
        guard !turns.isEmpty else { return "" }
        return L("\(turns.count) 轮", turns.count == 1 ? "1 turn" : "\(turns.count) turns") + " · " + shortTime(turns[0].createdAt)
    }

    /// The turns of one period, one line each (what was asked); a turn opens to its full text.
    private func stageTurnList(_ turns: [TraceSource], key: String, task: TraceTask) -> some View {
        let allKey = key + "::all"
        let shown = expandedLists.contains(allKey) || turns.count <= 6 ? turns : Array(turns.suffix(6))
        return VStack(alignment: .leading, spacing: 5) {
            if shown.count < turns.count {
                Button(L("显示更早的 \(turns.count - shown.count) 轮", "Show \(turns.count - shown.count) earlier turns")) { expandedLists.insert(allKey) }
                    .buttonStyle(.borderless).font(.caption)
            }
            ForEach(shown) { turn in
                let turnKey = key + "::" + turn.id
                let full = expandedNodes.contains(turnKey)
                VStack(alignment: .leading, spacing: 4) {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text(turnLine(turn.excerpt)).font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.tail)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        Text(shortTime(turn.createdAt)).font(.system(size: 10)).foregroundStyle(.quaternary).monospacedDigit()
                    }
                    .contentShape(Rectangle())
                    .onTapGesture { if full { expandedNodes.remove(turnKey) } else { expandedNodes.insert(turnKey) } }
                    .accessibilityAddTraits(.isButton)
                    if full {
                        sourceView(turn, task: task)
                            .padding(8)
                            .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 6))
                    }
                }
            }
        }
        .padding(.leading, 2)
    }

    /// One line for a turn: what the person asked, or the reply when nothing was asked.
    private func turnLine(_ excerpt: String) -> String {
        let asked = "用户输入：\n", replied = "本轮回复：\n"
        var text = excerpt
        if let range = text.range(of: asked), range.lowerBound == text.startIndex {
            text = String(text[range.upperBound...])
            if let reply = text.range(of: "\n\n" + replied) { text = String(text[..<reply.lowerBound]) }
            return (text.split(whereSeparator: \.isNewline).first.map { $0.trimmingCharacters(in: .whitespaces) } ?? "")
        }
        if let range = text.range(of: replied) { text = String(text[range.upperBound...]) }
        return "AI：" + (text.split(whereSeparator: \.isNewline).first.map(String.init) ?? "")
    }

    private func saveStage(_ stage: TraceStage, task: TraceTask, key: String) {
        guard let value = nodeDrafts[key]?.trimmingCharacters(in: .whitespacesAndNewlines), !value.isEmpty, value != stage.title else {
            nodeDrafts.removeValue(forKey: key); return
        }
        perform {
            try await model.editStage(taskID: task.id, title: stage.title, newTitle: value)
            nodeDrafts.removeValue(forKey: key)
        }
    }

    @ViewBuilder
    private func trace(_ task: TraceTask) -> some View {
        let entries = pathRows(task)
        if !entries.isEmpty {
            let showAllKey = task.id + "::older"
            let collapseKey = task.id + "::trace-collapsed"
            let collapsedTrace = expandedLists.contains(collapseKey)
            let start: Int = {
                if let cut = traceCuts[task.id], let index = entries.firstIndex(where: { $0.id == cut }) { return index }
                // Without hooks there is no AI summary: each turn is a raw point, so show only the last 3.
                let recent = task.liveCapture ? 6 : 3
                if expandedLists.contains(showAllKey) || entries.count <= recent + 1 { return 0 }
                return entries.count - recent
            }()
            let shown = Array(entries[start...])
            VStack(alignment: .leading, spacing: 0) {
                HStack(spacing: 8) {
                    Button {
                        if collapsedTrace { expandedLists.remove(collapseKey) } else { expandedLists.insert(collapseKey) }
                    } label: {
                        HStack(spacing: 4) {
                            Image(systemName: collapsedTrace ? "chevron.right" : "chevron.down").font(.system(size: 9, weight: .semibold))
                            Text(L("路径", "Path")).font(.caption.weight(.medium))
                            if collapsedTrace { Text("\(entries.count)").font(.caption).foregroundStyle(.tertiary) }
                        }
                        .foregroundStyle(.secondary)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help(collapsedTrace ? L("展开路径", "Expand path") : L("收起路径", "Collapse path"))
                    Spacer(minLength: 0)
                    let practices = task.decisions.filter { $0.category == "practice" && $0.status == "accepted" }
                    if !practices.isEmpty {
                        let practiceKey = task.id + "::practices"
                        Button {
                            if expandedLists.contains(practiceKey) { expandedLists.remove(practiceKey) } else { expandedLists.insert(practiceKey) }
                        } label: {
                            Text(L("约定 \(practices.count)", "\(practices.count) agreements")).font(.caption)
                        }
                        .buttonStyle(.borderless)
                        .hoverLabel(L("工作约定：怎么测试、用什么工具等", "Working agreements: how to test, which tools"))
                    }
                }
                .padding(.bottom, collapsedTrace ? 0 : 7)
                if expandedLists.contains(task.id + "::practices") {
                    VStack(alignment: .leading, spacing: 3) {
                        ForEach(task.decisions.filter { $0.category == "practice" && $0.status == "accepted" }) { practice in
                            Text("· " + practice.statement).font(.caption).foregroundStyle(.secondary)
                                .fixedSize(horizontal: false, vertical: true)
                                .contextMenu {
                                    Button(L("删除", "Delete"), role: .destructive) {
                                        pendingDeletion = PendingDeletion(
                                            title: L("删除这条约定？", "Delete this agreement?"), message: practice.statement,
                                            action: { try await model.deleteItem(taskID: task.id, kind: "decision", itemID: practice.id) })
                                    }
                                }
                        }
                    }
                    .padding(8)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(Color.secondary.opacity(0.06), in: RoundedRectangle(cornerRadius: 6))
                    .padding(.bottom, 8)
                }
                if !collapsedTrace {
                    if start > 0 {
                        // A dashed stub above the first point: there is more before it.
                        HStack(alignment: .center, spacing: 9) {
                            DashedStub().frame(width: 7, height: 16)
                            Button(L("显示更早的 \(start) 个路径点", "Show \(start) earlier points")) {
                                traceCuts.removeValue(forKey: task.id)
                                expandedLists.insert(showAllKey)
                            }
                            .buttonStyle(.borderless).font(.caption)
                        }
                        .padding(.bottom, 2)
                    }
                    ForEach(Array(shown.enumerated()), id: \.element.id) { index, row in
                        let isLast = index == shown.count - 1
                        pathRowView(row, task: task, isLast: isLast, isTrailing: isLast)
                    }
                }
            }
        }
    }

    /// Hide every path row before the one holding `entryID`.
    private func foldBefore(_ entryID: String, task: TraceTask) {
        let rows = pathRows(task)
        guard let row = rows.first(where: { row in
            row.id == entryID || row.entries.contains { $0.id == entryID } || row.rounds.contains { $0.id == entryID }
        }) else { return }
        expandedLists.remove(task.id + "::older")
        traceCuts[task.id] = row.id
    }

    @ViewBuilder
    private func foldBeforeButton(_ entryID: String, task: TraceTask) -> some View {
        Button(L("折叠之前的路径点", "Fold earlier points")) { foldBefore(entryID, task: task) }
    }

    /// "New" means not yet summarized AND still news: unread, or from the last day.
    private func isFresh(_ node: TraceNode) -> Bool {
        node.isPending && (node.unreadCount > 0 || Date().timeIntervalSince(traceDate(node.createdAt)) < 86400)
    }

    private func dot(_ node: TraceNode) -> some View {
        Group {
            if isFresh(node) {
                Circle().strokeBorder(Color.blue, lineWidth: 1.3).frame(width: 7, height: 7)
            } else {
                Circle().fill(nodeColor(node.kind))
                    .frame(width: node.summarySource == "fold" ? 5 : 7, height: node.summarySource == "fold" ? 5 : 7)
            }
        }
        .frame(width: 7, height: 7)
        .padding(.top, 5)
    }

    private func timelineNode(_ node: TraceNode, task: TraceTask, isLast: Bool) -> some View {
        let key = task.id + "::" + node.id
        let expanded = expandedNodes.contains(key)
        let unread = node.unreadCount
        let label = isFresh(node) ? L("尚未归纳的新进展", "New progress not yet summarized") : (node.summarySource == "fold" ? L("合并的普通进展", "Merged ordinary progress") : nodeKind(node.kind))
        return HStack(alignment: .top, spacing: 9) {
            dot(node).hoverLabel(label)
            VStack(alignment: .leading, spacing: 7) {
                HStack(alignment: .top, spacing: 6) {
                    if let draft = nodeDrafts[key] {
                        InlineEditor(text: Binding(get: { nodeDrafts[key] ?? draft }, set: { nodeDrafts[key] = $0 }),
                                     onCommit: { saveNode(node, task: task, key: key) },
                                     onCancel: { nodeDrafts.removeValue(forKey: key) })
                            .frame(maxWidth: .infinity, alignment: .leading)
                    } else {
                        Text(node.summary)
                            .font(.callout)
                            .foregroundStyle(node.summarySource == "fold" ? Color.secondary : Color.primary)
                            .lineLimit(expanded ? nil : 2)
                            .multilineTextAlignment(.leading)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    Text(shortTime(node.createdAt)).font(.system(size: 10)).foregroundStyle(.quaternary)
                        .monospacedDigit().padding(.top, 2)
                    fixedToggle(task: task, target: "node:" + node.id, fixed: node.summarySource == "manual",
                                key: task.id + "::fix:node:" + node.id)
                }
                .contentShape(Rectangle())
                .onHover { hovering in
                    let fixKey = task.id + "::fix:node:" + node.id
                    if hovering { hoveredItem = fixKey } else if hoveredItem == fixKey { hoveredItem = nil }
                }
                // Double-click rewords the point in place; a single click shows its original text.
                .taps(enabled: nodeDrafts[key] == nil,
                      single: { if expanded { expandedNodes.remove(key) } else { expandedNodes.insert(key) } },
                      double: { nodeDrafts[key] = node.summary })
                .accessibilityAddTraits(.isButton)
                .help(node.summary + L("\n单击查看原文，双击编辑", "\nClick for the original text, double-click to edit"))
                .accessibilityLabel(L("\(label)：\(node.summary)，\(unread) 条未读，\(expanded ? "收起" : "展开")原文",
                                      "\(label): \(node.summary), \(unread) unread, \(expanded ? "collapse" : "expand") original text"))
                .contextMenu { nodeMenu(node, task: task) }
                if expanded {
                    VStack(alignment: .leading, spacing: 10) {
                        ForEach(Array(node.sources.enumerated()), id: \.element.id) { index, source in
                            if index > 0 { Divider() }
                            sourceView(source, task: task)
                        }
                        if node.sources.isEmpty { Text(L("没有保存原文", "No original text saved")).font(.caption).foregroundStyle(.secondary) }
                    }
                    .padding(10)
                    .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 6))
                }
            }
            .padding(.bottom, isLast ? 0 : 11)
        }
        .background(alignment: .leading) { connector(isLast) }
    }

    @ViewBuilder
    private func nodeMenu(_ node: TraceNode, task: TraceTask) -> some View {
        let locked = node.summarySource == "manual"
        Button(L("编辑", "Edit")) { nodeDrafts[task.id + "::" + node.id] = node.summary }
        Button(locked ? L("解锁", "Unlock") : L("锁定", "Lock")) {
            perform { try await model.setFixed(taskID: task.id, target: "node:" + node.id, fixed: !locked) }
        }
        Button(L("复制", "Copy")) { copy(node.summary, marker: node.id) }
        foldBeforeButton(node.id, task: task)
        if task.jump != nil {
            Button(L("在终端中恢复会话", "Resume Session in Terminal")) { openSession(task.id) }
        }
        Divider()
        Button(L("删除", "Delete"), role: .destructive) {
            pendingDeletion = PendingDeletion(
                title: L("删除这个路径点？", "Delete this point?"), message: node.summary,
                action: { try await model.deleteItem(taskID: task.id, kind: "node", itemID: node.id) })
        }
    }

    private func saveTitle(_ task: TaskSummary) {
        let key = draftKey(.title, taskID: task.id)
        guard let value = drafts[key]?.trimmingCharacters(in: .whitespacesAndNewlines), !value.isEmpty, value != task.title else {
            drafts.removeValue(forKey: key); return
        }
        perform {
            try await model.updateTask(id: task.id, changes: ["title": value])
            drafts.removeValue(forKey: key)
        }
    }

    private func saveDecision(_ decision: TraceDecision, task: TraceTask, key: String) {
        guard let value = nodeDrafts[key]?.trimmingCharacters(in: .whitespacesAndNewlines), !value.isEmpty, value != decision.statement else {
            nodeDrafts.removeValue(forKey: key); return
        }
        perform {
            try await model.editDecision(taskID: task.id, decisionID: decision.id, statement: value)
            nodeDrafts.removeValue(forKey: key)
        }
    }

    private func saveNode(_ node: TraceNode, task: TraceTask, key: String) {
        guard let value = nodeDrafts[key]?.trimmingCharacters(in: .whitespacesAndNewlines), !value.isEmpty, value != node.summary else {
            nodeDrafts.removeValue(forKey: key); return
        }
        perform {
            try await model.editNode(taskID: task.id, nodeID: node.id, summary: value)
            nodeDrafts.removeValue(forKey: key)
        }
    }

    private func connector(_ isLast: Bool) -> some View {
        Group {
            if !isLast {
                Rectangle().fill(Color.secondary.opacity(0.15))
                    .frame(width: 1).padding(.leading, 3).padding(.top, 13)
            }
        }
    }

    private func timelineDecision(_ decision: TraceDecision, task: TraceTask, isLast: Bool) -> some View {
        let key = task.id + "::decision:" + decision.id
        let expanded = expandedNodes.contains(key)
        let inactive = decision.status != "accepted"
        let replacement = task.decisions.first { $0.id == decision.supersededBy }
        let mergedFrom = task.decisions.filter { $0.merged && $0.supersededBy == decision.id }
        return HStack(alignment: .top, spacing: 9) {
            Circle().fill(Color.orange.opacity(inactive ? 0.35 : 1))
                .frame(width: 7, height: 7).padding(.top, 5)
                .hoverLabel(inactive ? (decision.status == "revoked" ? L("已撤销的决定", "Revoked decision") : L("已被替代的决定", "Superseded decision")) : L("决定", "Decision"))
            VStack(alignment: .leading, spacing: 7) {
                    HStack(alignment: .top, spacing: 6) {
                        VStack(alignment: .leading, spacing: 2) {
                            if let draft = nodeDrafts[key] {
                                InlineEditor(text: Binding(get: { nodeDrafts[key] ?? draft }, set: { nodeDrafts[key] = $0 }),
                                             onCommit: { saveDecision(decision, task: task, key: key) },
                                             onCancel: { nodeDrafts.removeValue(forKey: key) })
                            } else {
                                Text(decision.statement)
                                    .font(.callout)
                                    .strikethrough(inactive)
                                    .foregroundStyle(inactive ? Color.secondary : Color.primary)
                                    .lineLimit(expanded ? nil : 2)
                                    .multilineTextAlignment(.leading)
                            }
                            if let replacement {
                                Text(L("→ 改为：\(replacement.statement)", "→ Now: \(replacement.statement)")).font(.caption).foregroundStyle(.tertiary).lineLimit(1)
                            } else if !mergedFrom.isEmpty && !expanded {
                                Text(L("合并自 \(mergedFrom.count) 条", "Merged from \(mergedFrom.count)")).font(.caption).foregroundStyle(.tertiary)
                            } else if decision.status == "revoked" {
                                Text(L("已撤销", "Revoked") + (decision.revokedReason.isEmpty ? "" : "：\(decision.revokedReason)"))
                                    .font(.caption).foregroundStyle(.tertiary)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        Text(shortTime(decision.createdAt)).font(.system(size: 10)).foregroundStyle(.quaternary)
                            .monospacedDigit().padding(.top, 2)
                        fixedToggle(task: task, target: "decision:" + decision.id, fixed: task.manualFields.contains("decision:" + decision.id),
                                    key: task.id + "::fix:decision:" + decision.id)
                    }
                    .contentShape(Rectangle())
                    .onHover { hovering in
                        let fixKey = task.id + "::fix:decision:" + decision.id
                        if hovering { hoveredItem = fixKey } else if hoveredItem == fixKey { hoveredItem = nil }
                    }
                    .taps(enabled: nodeDrafts[key] == nil,
                          single: { if expanded { expandedNodes.remove(key) } else { expandedNodes.insert(key) } },
                          double: { nodeDrafts[key] = decision.statement })
                    .accessibilityAddTraits(.isButton)
                    .contextMenu {
                        Button(L("编辑", "Edit")) { nodeDrafts[key] = decision.statement }
                        let locked = task.manualFields.contains("decision:" + decision.id)
                        Button(locked ? L("解锁", "Unlock") : L("锁定", "Lock")) {
                            perform { try await model.setFixed(taskID: task.id, target: "decision:" + decision.id, fixed: !locked) }
                        }
                        Button(L("复制", "Copy")) { copy(decision.statement, marker: decision.id) }
                        foldBeforeButton(decision.id, task: task)
                        Divider()
                        Button(L("删除", "Delete"), role: .destructive) {
                            pendingDeletion = PendingDeletion(
                                title: L("删除这个决定？", "Delete this decision?"), message: decision.statement,
                                action: { try await model.deleteItem(taskID: task.id, kind: "decision", itemID: decision.id) })
                        }
                    }
                .help(decision.statement + L("\n单击查看理由，双击编辑", "\nClick for the rationale, double-click to edit"))
                .accessibilityLabel(L("\(inactive ? "已失效的决定" : "决定")：\(decision.statement)，\(expanded ? "收起" : "展开")依据",
                                      "\(inactive ? "Inactive decision" : "Decision"): \(decision.statement), \(expanded ? "collapse" : "expand") rationale"))
                if expanded {
                    VStack(alignment: .leading, spacing: 9) {
                        if !decision.rationale.isEmpty {
                            Text(L("理由：\(decision.rationale)", "Why: \(decision.rationale)")).font(.callout).foregroundStyle(.secondary).textSelection(.enabled)
                        }
                        if let basis = basisLabel(decision.basis) {
                            Text(L("依据：\(basis)", "Basis: \(basis)")).font(.caption).foregroundStyle(.secondary)
                        }
                        if !mergedFrom.isEmpty {
                            VStack(alignment: .leading, spacing: 3) {
                                Text(L("合并自 \(mergedFrom.count) 条：", "Merged from \(mergedFrom.count):")).font(.caption).foregroundStyle(.secondary)
                                ForEach(mergedFrom) { original in
                                    Text("· " + original.statement).font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
                                }
                            }
                        }
                        ForEach(Array(decision.alternatives.enumerated()), id: \.offset) { _, alternative in
                            Text(L("未采用：\(alternative.option)\(alternative.reason.isEmpty ? "" : "（\(alternative.reason)）")",
                                   "Not chosen: \(alternative.option)\(alternative.reason.isEmpty ? "" : " (\(alternative.reason))")"))
                                .font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
                        }
                        let previous = task.decisions.filter { decision.supersedes.contains($0.id) }
                        ForEach(previous) { old in
                            Text(L("替代了：\(old.statement)", "Replaced: \(old.statement)")).font(.caption).foregroundStyle(.tertiary)
                        }
                        ForEach(decision.evidence.prefix(2)) { evidence in
                            Divider()
                            decisionEvidence(evidence, task: task)
                        }
                    }
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 6))
                }
            }
            .padding(.bottom, isLast ? 0 : 11)
        }
        .background(alignment: .leading) { connector(isLast) }
    }

    @ViewBuilder
    private func decisionEvidence(_ evidence: TraceEvidence, task: TraceTask) -> some View {
        if let sourceID = evidence.sourceID,
           let source = task.nodes.flatMap(\.sources).first(where: { $0.id == sourceID }) {
            DisclosureGroup(L("所在轮次的原文", "Original text of that turn")) {
                sourceView(source, task: task).padding(.top, 6)
            }
            .font(.caption)
        } else if !(evidence.quote.isEmpty && evidence.text.isEmpty) {
            Text(evidence.quote.isEmpty ? evidence.text : evidence.quote)
                .font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
                .lineLimit(8)
        }
    }

    /// The saved words of one turn: what you wrote and what the AI replied.
    private func sourceView(_ source: TraceSource, task: TraceTask) -> some View {
        Text(source.excerpt.isEmpty ? L("这一轮没有保存文字。", "No text was saved for this turn.") : source.excerpt)
            .font(.callout)
            .textSelection(.enabled)
            .lineLimit(40)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func topicSuggestion(_ suggestion: TopicSuggestion, task: TraceTask) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(L("主题似乎变了，建议改名为「\(suggestion.title)」", "The topic seems to have changed; rename to “\(suggestion.title)”?")).font(.callout).textSelection(.enabled)
            if !suggestion.reason.isEmpty {
                Text(suggestion.reason).font(.caption).foregroundStyle(.secondary)
            }
            HStack(spacing: 12) {
                Button(L("改名", "Rename")) {
                    perform {
                        try await model.resolveTopic(taskID: task.id, accept: true)
                        drafts.removeValue(forKey: draftKey(.title, taskID: task.id))
                    }
                }
                Button(L("保留现在的名字", "Keep current name")) {
                    perform { try await model.resolveTopic(taskID: task.id, accept: false) }
                }
            }
            .font(.caption)
            .buttonStyle(.borderless)
            .disabled(busy || !model.isConnected)
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.accentColor.opacity(0.055), in: RoundedRectangle(cornerRadius: 7))
    }

    @ViewBuilder
    private func editableText(_ field: TraceEditableField, task: TraceTask) -> some View {
        if isEditing(field, taskID: task.id) {
            editor(field, task: task)
        } else {
            expandable(field.value(in: task), key: task.id + "::text:" + field.rawValue,
                       color: .primary, lines: field == .notes ? 6 : 3,
                       onEdit: { beginEditing(field, task: task) })
                .help(field.label + (task.manualFields.contains(field.rawValue) ? L("（已锁定，AI 不会改写）", " (locked; AI will not rewrite it)") : "") + L("，双击编辑", "; double-click to edit"))
        }
    }

    /// Long text is clamped with an explicit toggle; selectable text on macOS
    /// swallows clicks, so a tap on the text itself cannot be the control.
    /// With `onEdit`, a double-click opens the editor; copying moves to the
    /// context menu, because selectable text would swallow the clicks.
    private func expandable(_ text: String, key: String, color: Color, lines: Int = 3,
                            onEdit: (() -> Void)? = nil) -> some View {
        let expanded = expandedLists.contains(key)
        let long = text.count > lines * 34 || text.split(separator: "\n").count > lines
        return VStack(alignment: .leading, spacing: 2) {
            Text(text)
                .font(.callout)
                .foregroundStyle(color)
                .lineLimit(expanded || !long ? nil : lines)
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
                .contentShape(Rectangle())
                .onTapGesture(count: 2) { onEdit?() }
                .contextMenu {
                    Button(L("复制", "Copy")) { copy(text, marker: key) }
                    if let onEdit { Button(L("编辑", "Edit")) { onEdit() } }
                }
            if long {
                Button(expanded ? L("收起", "Collapse") : L("展开", "Expand")) {
                    if expanded { expandedLists.remove(key) } else { expandedLists.insert(key) }
                }
                .buttonStyle(.borderless)
                .font(.caption)
            }
        }
    }

    private func editor(_ field: TraceEditableField, task: TraceTask) -> some View {
        let key = draftKey(field, taskID: task.id)
        return InlineEditor(text: Binding(get: { drafts[key] ?? field.value(in: task) }, set: { drafts[key] = $0 }),
                            multiline: field != .nextStep,
                            onCommit: { save(field, task: task) },
                            onCancel: { drafts.removeValue(forKey: key) })
            .accessibilityLabel(field.label)
    }

    // MARK: - Actions

    private func toggleTask(_ id: String) {
        if model.isOpen(id) { model.closeTask(id) }
        else { expandTask(id) }
    }
    private func collapseFilteredTask() {
        // Before the first list arrives nothing is shown yet; the cards left open last time must stay open.
        guard !model.tasks.isEmpty else { return }
        let shown = Set(sections.flatMap { $0.tasks.map(\.id) })
        for id in model.openTaskIDs where !shown.contains(id) { model.closeTask(id) }
    }
    private func reconcileTasks(previous: [TaskSummary]) {
        collapseFilteredTask()
        let previousPins = Set(previous.filter(\.pinned).map(\.id))
        let newPin = pinnedTasks.first { !previousPins.contains($0.id) }
        if let newPin, !previous.isEmpty {
            initializedPinDetail = true
            collapsedSections.remove("pinned")
            expandTask(newPin.id)
        } else if !initializedPinDetail && !model.tasks.isEmpty {
            initializedPinDetail = true
            if let first = pinnedTasks.first { expandTask(first.id) }
        }
    }
    private func setTaskPin(_ task: TaskSummary, pinned: Bool) {
        perform {
            try await model.pinTask(taskID: task.id, pinned: pinned)
            if pinned {
                collapsedSections.remove("pinned")
                expandTask(task.id)
            }
        }
    }
    private func setVisibility(_ id: String, _ visibility: String) {
        perform { try await model.setVisibility(taskID: id, visibility: visibility) }
    }
    private func openSession(_ id: String) {
        perform { try await model.openSession(taskID: id) }
    }
    private func copy(_ value: String, marker: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(value, forType: .string)
        copiedValue = marker
    }
    private func expandTask(_ id: String) {
        guard model.tasks.contains(where: { $0.id == id }) else { return }
        actionError = nil
        Task { await model.selectTask(id) }
    }
    private func draftKey(_ field: TraceEditableField, taskID: String) -> String { taskID + "::" + field.rawValue }
    private func isEditing(_ field: TraceEditableField, taskID: String) -> Bool { drafts[draftKey(field, taskID: taskID)] != nil }
    private func beginEditing(_ field: TraceEditableField, task: TraceTask) {
        let key = draftKey(field, taskID: task.id)
        if drafts[key] == nil { drafts[key] = field.value(in: task) }
    }
    private func save(_ field: TraceEditableField, task: TraceTask) {
        let key = draftKey(field, taskID: task.id)
        guard var value = drafts[key] else { return }
        if value == field.value(in: task) {
            drafts.removeValue(forKey: key)  // Unchanged: nothing to save or lock.
            return
        }
        if field == .title {
            value = value.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !value.isEmpty else { actionError = L("名称不能为空。", "The name cannot be empty."); return }
        }
        perform {
            try await model.updateTask(id: task.id, changes: [field.rawValue: value])
            drafts.removeValue(forKey: key)
        }
    }
    private func perform(operation: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }
        localBusy = true
        actionError = nil
        Task { @MainActor in
            do { try await operation() }
            catch { actionError = error.localizedDescription }
            localBusy = false
        }
    }
}


private enum TraceEditableField: String, CaseIterable {
    case title, summary, status, nextStep = "next_step", notes
    var label: String {
        switch self {
        case .title: return L("名称", "Name")
        case .summary: return L("背景", "Background")
        case .status: return L("进展", "Status")
        case .nextStep: return L("下一步", "Next step")
        case .notes: return L("便签", "Note")
        }
    }
    func value(in task: TraceTask) -> String {
        switch self {
        case .title: return task.title
        case .summary: return task.summary
        case .status: return task.status
        case .nextStep: return task.nextStep
        case .notes: return task.notes
        }
    }
}

private func fieldLabel(_ field: String) -> String {
    switch field {
    case "summary": return L("背景", "Background")
    case "status": return L("进展", "Status")
    case "next_step": return L("下一步", "Next step")
    default: return field
    }
}

private func normalizedStatement(_ value: String) -> String {
    value.split(whereSeparator: \.isWhitespace).joined(separator: " ")
}

private func workStyle(_ state: String) -> (String, Color, String) {
    switch state {
    case "doing": return ("circle.lefthalf.filled", .blue, L("进行中", "In progress"))
    case "blocked": return ("exclamationmark.circle.fill", .orange, L("受阻", "Blocked"))
    case "done": return ("checkmark.circle.fill", .green.opacity(0.8), L("已完成", "Done"))
    case "dropped": return ("minus.circle", .secondary, L("已放弃", "Dropped"))
    case "paused": return ("pause.circle", .secondary, L("已暂停", "Paused"))
    default: return ("circle", .secondary, L("待做", "To do"))
    }
}

private func basisLabel(_ basis: String) -> String? {
    switch basis {
    case "user": return L("用户确认", "Confirmed by user")
    case "implemented": return L("已实施", "Implemented")
    case "verified": return L("已验证", "Verified")
    case "manual": return L("你手动设定", "Set by you")
    default: return nil
    }
}

private struct TaskTraceSettingsView: View {
    @ObservedObject var model: CompanionModel
    @Environment(\.dismiss) private var dismiss
    @State private var captureEnabled = false
    @State private var scope = "all"
    @State private var rootsText = ""
    @State private var aiEnabled = false
    @State private var titleMode = "ai"
    @State private var summaryMode = "harness"
    @State private var backgroundRunner = "auto"
    @State private var aiScope = "pinned"
    @State private var history = "prompts"
    @State private var initialized = false
    @State private var saving = false
    @State private var installing: String?
    @State private var installNote: String?
    @State private var error: String?
    @State private var storage: StorageInfo?
    @State private var confirmPrune = false
    @State private var harnessNotes: [String: (String, Bool)] = [:]
    @State private var pendingDisable: HarnessCapability?
    @State private var confirmUninstall = false
    @State private var customToolPresented = false

    @State private var language = "zh"

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Text(L("设置", "Settings")).font(.headline)
                Spacer()
                if saving { ProgressView().controlSize(.small) }
                Text(model.isConnected ? L("已连接本地服务", "Connected") : L("本地服务未连接", "Not connected"))
                    .font(.caption).foregroundStyle(model.isConnected ? Color.secondary : Color.orange)
            }
            .padding(.horizontal, 20)
            .padding(.top, 16)
            .padding(.bottom, 8)
            Form {
                Section {
                    Picker(L("语言", "Language"), selection: $language) {
                        Text("中文").tag("zh")
                        Text("English").tag("en")
                    }
                    .pickerStyle(.segmented)
                } header: { Text(L("通用", "General")) }
                Section {
                    Toggle(L("启用任务卡更新", "Update task cards"), isOn: $aiEnabled)
                    Picker(L("维护范围", "Cards for"), selection: $aiScope) {
                        Text(L("固定的任务", "Pinned tasks")).tag("pinned")
                        Text(L("所有任务", "All tasks")).tag("all")
                    }
                    .disabled(!aiEnabled)
                    Picker(L("任务名称", "Task name"), selection: $titleMode) {
                        Text(L("智能任务标题", "Smart task title")).tag("ai")
                        Text(L("原会话标题", "Original session title")).tag("session")
                    }
                    Picker(L("采集范围", "Capture"), selection: captureChoice) {
                        Text(L("所有本机项目", "All projects on this Mac")).tag("all")
                        Text(L("指定项目", "Selected projects")).tag("projects")
                    }
                    Picker(L("会话历史", "History"), selection: $history) {
                        Text(L("只存你的提问", "Your prompts only")).tag("prompts")
                        Text(L("提问和 AI 回复", "Prompts and replies")).tag("all")
                        Text(L("都不存", "Nothing")).tag("none")
                    }
                    .help(L("每一轮对话保存哪些原话到本机。只影响之后的对话；不保存时，卡片里的阶段无法展开查看原话。",
                            "Which of each turn's text is kept on this Mac. Applies to turns from now on; with nothing kept, a stage on the card cannot be opened to its turns."))
                    if scope == "projects" {
                        TextEditor(text: $rootsText)
                            .font(.system(.callout, design: .monospaced))
                            .frame(height: 70)
                            .accessibilityLabel(L("项目目录，每行一个绝对路径", "Project folders, one absolute path per line"))
                        HStack {
                            Text(L("每行一个绝对路径，或以 ~/ 开头。", "One absolute path per line, or starting with ~/.")).font(.caption).foregroundStyle(.secondary)
                            Spacer()
                            Button(L("应用", "Apply")) { save() }.controlSize(.small)
                        }
                    }
                } header: { Text(L("任务卡", "Task cards")) }
                Section { harnessPanel } header: { Text(L("AI 工具", "AI tools")) }
                Section { storagePanel } header: { Text(L("存储", "Storage")) }
                if let message = error ?? model.capture?.error ?? model.ai?.error, !message.isEmpty {
                    Section { Text(message).font(.caption).foregroundStyle(.orange).textSelection(.enabled) }
                }
            }
            .formStyle(.grouped)
            HStack {
                Spacer()
                Button(L("完成", "Done")) { dismiss() }
                    .buttonStyle(.borderedProminent)
                    .keyboardShortcut(.defaultAction)
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 12)
        }
        .frame(width: 440, height: 620)
        .onAppear(perform: initializeSettings)
        .task { storage = try? await model.storage() }
        .onChange(of: model.capture) { _, _ in initializeSettings() }
        .onChange(of: model.ai) { _, _ in initializeSettings() }
        // Choices apply at once; project folders apply with their button.
        .onChange(of: language) { _, _ in saveIfReady() }
        .onChange(of: aiEnabled) { _, _ in saveIfReady() }
        .onChange(of: aiScope) { _, _ in saveIfReady() }
        .onChange(of: titleMode) { _, _ in saveIfReady() }
        .onChange(of: history) { _, _ in saveIfReady() }
        .onChange(of: captureEnabled) { _, _ in saveIfReady() }
        .onChange(of: scope) { _, newValue in if newValue == "all" { saveIfReady() } }
    }

    private func saveIfReady() { if initialized { save() } }

    /// Capture has no off switch in the UI; choosing a scope also turns it back on.
    private var captureChoice: Binding<String> {
        Binding(get: { scope }, set: { value in captureEnabled = true; scope = value })
    }

    /// Every supported tool; the switch turns its hooks on (detect, then install) or off (remove).
    private var harnessPanel: some View {
        VStack(alignment: .leading, spacing: 10) {
            // Only tools whose session AI can keep the task card; others could only be listed.
            // Plus custom tools that already send events (Settings → Add another tool).
            ForEach(model.harnesses.filter { $0.hooksSupported || $0.verified == "custom" }) { harness in harnessRow(harness) }
            HStack {
                Button(L("重新检测", "Detect again")) {
                    Task { @MainActor in
                        do { try await model.redetect(); harnessNotes = [:] } catch { self.error = error.localizedDescription }
                    }
                }
                Spacer()
                Button(L("添加其他工具…", "Add another tool…")) { customToolPresented = true }
            }
            .controlSize(.small)
        }
        .sheet(isPresented: $customToolPresented) { CustomToolSheet(model: model) }
        .alert(L("关闭 \(pendingDisable?.label ?? "") 的 hooks？", "Turn off hooks for \(pendingDisable?.label ?? "")?"),
               isPresented: Binding(get: { pendingDisable != nil }, set: { if !$0 { pendingDisable = nil } }),
               presenting: pendingDisable) { h in
            Button(L("取消", "Cancel"), role: .cancel) {}
            Button(L("关闭", "Turn off")) { setHooks(h, false) }
        } message: { h in
            Text(L("只从 \(h.configPath ?? "") 去掉 hhhh 的 hooks，其他设置不动。之后 \(h.label) 的新会话不再实时记录，会话 AI 也不再维护任务卡；已有记录保留。",
                   "Only hhhh's hooks are taken out of \(h.configPath ?? ""); nothing else changes. New \(h.label) sessions will no longer be traced live and their AI will stop keeping task cards; existing records stay."))
        }
    }

    private func harnessRow(_ h: HarnessCapability) -> some View {
        let tag = statusTag(for: h)
        return VStack(alignment: .leading, spacing: 3) {
            HStack(alignment: .center, spacing: 6) {
                Text(h.label).font(.callout.weight(.medium)).foregroundStyle(h.detected ? Color.primary : Color.secondary)
                if let tag {
                    Text(tag.0)
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(tag.1)
                        .padding(.horizontal, 5).padding(.vertical, 1)
                        .background(tag.1.opacity(0.12), in: Capsule())
                        .fixedSize()
                        .hoverLabel(tag.2)
                }
                Spacer(minLength: 8)
                // Proof the hooks are running, not just written into the config.
                if h.hooksOn || h.lastHookAt != nil {
                    Text(L("上次 trace：", "Last trace: ") + (h.lastHookAt.map(relativeTime) ?? L("还没有", "none yet")))
                        .font(.caption).foregroundStyle(.secondary).fixedSize()
                }
                if installing == h.id { ProgressView().controlSize(.mini) }
                if h.liveHooks == "outdated" {
                    Button(L("修复", "Repair")) { setHooks(h, true) }
                        .controlSize(.small).disabled(installing != nil)
                        .hoverLabel(L("重新写入当前版本的 hooks", "Write the current hooks again"))
                }
                if h.hooksSupported {
                    Toggle("", isOn: Binding(get: { h.hooksOn }, set: { on in
                        if on { setHooks(h, true) } else { pendingDisable = h }
                    }))
                    .toggleStyle(.switch).labelsHidden().controlSize(.small)
                    .disabled(installing != nil || !model.isConnected)
                }
            }
            if h.sessions > 0 {
                Text(L("已 trace 的会话（\(h.visibleSessions)/\(h.sessions)）", "Traced sessions (\(h.visibleSessions)/\(h.sessions))"))
                    .font(.caption).foregroundStyle(.secondary)
                    .hoverLabel(L("列表中显示的 / 全部记录到的", "Shown in the list / all recorded"))
            }
            if let note = harnessNotes[h.id] {
                Text(note.0).font(.caption).foregroundStyle(note.1 ? Color.orange : Color.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func setHooks(_ h: HarnessCapability, _ enabled: Bool) {
        installing = h.id
        harnessNotes[h.id] = nil
        Task { @MainActor in
            do {
                let note = try await model.setHooks(harness: h.id, enabled: enabled)
                harnessNotes[h.id] = ((enabled ? L("已写入 \(h.configPath ?? "")（原文件已备份）。", "Written to \(h.configPath ?? "") (original backed up). ")
                                               : L("已从 \(h.configPath ?? "") 去掉 hooks。", "Hooks taken out of \(h.configPath ?? ""). ")) + (note ?? ""), false)
            } catch {
                harnessNotes[h.id] = (error.localizedDescription, true)
            }
            installing = nil
        }
    }

    @ViewBuilder
    private var storagePanel: some View {
        if let storage {
          VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline) {
                Text(L("本机数据 \(megabytes(storage.databaseBytes)) · 备份 \(storage.backups.count) 个，共 \(megabytes(storage.backupBytes))", "Data \(megabytes(storage.databaseBytes)) · \(storage.backups.count) backups, \(megabytes(storage.backupBytes)) total"))
                    .font(.caption).foregroundStyle(.secondary)
                Spacer()
                if storage.backups.count > 1 {
                    Button(L("清理旧备份…", "Clean up old backups…")) { confirmPrune = true }.controlSize(.small)
                }
            }
            if let path = storage.path {
                // One place for everything: records, backups, settings and the hooks' runtime copy.
                HStack(alignment: .firstTextBaseline) {
                    Text(path.replacingOccurrences(of: NSHomeDirectory(), with: "~"))
                        .font(.caption).foregroundStyle(.tertiary).lineLimit(1).truncationMode(.middle)
                    Spacer()
                    Button(L("打开文件夹", "Open folder")) { NSWorkspace.shared.open(URL(fileURLWithPath: path)) }.controlSize(.small)
                }
            }
            HStack {
                Spacer()
                Button(L("卸载 hhhh…", "Uninstall hhhh…"), role: .destructive) { confirmUninstall = true }
                    .controlSize(.small)
            }
            .confirmationDialog(L("卸载 hhhh？", "Uninstall hhhh?"), isPresented: $confirmUninstall) {
                Button(L("移除 hooks 并删除所有数据", "Remove hooks and delete all data"), role: .destructive) { uninstall(deleteData: true) }
                Button(L("只移除 hooks，保留数据", "Remove hooks, keep data")) { uninstall(deleteData: false) }
                Button(L("取消", "Cancel"), role: .cancel) {}
            } message: {
                Text(L("会从所有 AI 工具里移除 hhhh 的 hooks 和插件，然后把应用移到废纸篓。删除数据会同时删掉本机记录、备份，以及留在各工具目录里的配置备份。",
                       "Removes hhhh's hooks and plugins from every AI tool, then moves the app to the Trash. Deleting data also removes the local records, backups and the config backups left in each tool's folder."))
            }
          }
            .alert(L("删除较早的 \(storage.backups.count - 1) 个备份？", "Delete the \(storage.backups.count - 1) older backups?"), isPresented: $confirmPrune) {
                Button(L("取消", "Cancel"), role: .cancel) {}
                Button(L("删除，保留最新的一个", "Delete, keep the newest"), role: .destructive) {
                    Task { @MainActor in
                        do { self.storage = try await model.pruneBackups() } catch { self.error = error.localizedDescription }
                    }
                }
            } message: {
                Text(L("备份是升级或迁移前的完整数据库副本。最新的一个会保留，任务数据本身不受影响。", "Backups are full database copies made before upgrades or migrations. The newest one is kept; task data is not affected."))
            }
        }
    }

    private func uninstall(deleteData: Bool) {
        Task { @MainActor in
            do {
                let result = try await model.uninstall(deleteData: deleteData)
                if !result.failed.isEmpty {
                    error = L("这些工具的 hooks 没能移除：", "Could not remove hooks for: ") + result.failed.map { "\($0.harness)（\($0.error)）" }.joined(separator: "；")
                    return
                }
                NSWorkspace.shared.recycle([Bundle.main.bundleURL]) { _, _ in
                    DispatchQueue.main.async { NSApp.terminate(nil) }
                }
            } catch { self.error = error.localizedDescription }
        }
    }

    private func megabytes(_ bytes: Int) -> String { String(format: "%.0f MB", Double(bytes) / 1_048_576) }

    /// A tag after the tool's name, with the details on hover. Hooks simply off: no tag.
    private func statusTag(for h: HarnessCapability) -> (String, Color, String)? {
        let file = h.configPath ?? ""
        // What was looked at to decide whether the tool really runs the hooks.
        let checked = h.gateChecked.isEmpty
            ? L("\n\(h.label) 没有停用或审批 hooks 的设置，是否在运行以「上次 trace」为准。", "\n\(h.label) has no setting that turns hooks off or approves them; “Last trace” shows whether they run.")
            : L("\n已检查：\(h.gateChecked)", "\nChecked: \(h.gateChecked)")
        let note = h.gateReason.isEmpty ? "" : "\n" + h.gateReason
        switch h.liveHooks {
        case "installed":
            return (L("已安装", "Installed"), .green, L("hooks 已写入 \(file)，且没有被设置挡住。", "Hooks are in \(file) and nothing turns them off.") + note + checked)
        case "outdated":
            return (L("需要修复", "Needs repair"), .orange, L("\(file) 里的 hooks 指向旧位置或是旧写法，点「修复」重新写入。", "The hooks in \(file) point to an old location or use an old format; choose Repair.") + checked)
        case "untrusted", "modified", "mixed":
            return (L("待启用", "Not enabled"), .orange, L("hooks 已写入，但 \(h.label) 还没批准它们，暂时不会运行。", "The hooks are written but \(h.label) has not approved them, so they do not run yet.") + note + checked)
        case "disabled":
            return (L("已停用", "Disabled"), .gray, L("hooks 已写入，但被 \(h.label) 的设置关掉了，不会运行。", "The hooks are written but a \(h.label) setting turns them off, so they do not run.") + note + checked)
        case "manual":
            // A switch hhhh cannot read: events that arrived are the proof it is on.
            if h.lastHookAt != nil {
                return (L("已安装", "Installed"), .green, L("hooks 已写入 \(file)，并且已经送来过事件。", "Hooks are in \(file) and have delivered events.") + note)
            }
            return (L("需在 \(h.label) 中启用", "Enable in \(h.label)"), .orange, L("hooks 已写入 \(file)，但 \(h.label) 要在它的设置里手动启用后才会运行。", "The hooks are in \(file), but \(h.label) runs them only after you enable them in its settings.") + note)
        case "inbox":
            return (L("自建", "Custom"), .gray, L("通过 inbox 目录写入事件的自建工具。", "A custom tool writing events to the inbox folder."))
        default:
            if h.verified == "custom" { return (L("自建", "Custom"), .gray, L("通过采集命令接入的自建工具。", "A custom tool connected through the collector command.")) }
            if !h.detected { return (L("未安装", "Not installed"), .gray, L("本机没有找到 \(h.label)，装好后点「重新检测」。", "\(h.label) was not found on this Mac; install it, then choose Detect again.")) }
            return nil
        }
    }

    private var aiLabel: String {
        guard let ai = model.ai else { return L("状态待确认", "Status unknown") }
        if ai.running > 0 { return L("正在归纳", "Summarizing") }
        if !ai.enabled { return L("已关闭", "Off") }
        if let error = ai.error, !error.isEmpty { return L("归纳出错", "Summary error") }
        return ai.pending > 0 ? L("\(ai.pending) 项待处理", "\(ai.pending) pending") : L("就绪", "Ready")
    }
    private func initializeSettings() {
        guard !initialized, let capture = model.capture, let ai = model.ai else { return }
        captureEnabled = capture.enabled
        scope = capture.scope
        rootsText = capture.roots.joined(separator: "\n")
        history = capture.history ?? "prompts"
        aiEnabled = ai.enabled
        titleMode = ai.titleMode
        summaryMode = ai.summaryMode
        backgroundRunner = ai.backgroundRunner
        aiScope = ai.scope
        language = ai.language.isEmpty ? (AppLanguage.isEnglish ? "en" : "zh") : ai.language
        initialized = true
    }
    private func save() {
        let roots = rootsText.components(separatedBy: .newlines)
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty }
        if captureEnabled && scope == "projects" && roots.isEmpty {
            error = L("请填写至少一个项目目录，或选择所有本机项目。", "Add at least one project folder, or choose all projects.")
            return
        }
        if roots.contains(where: { !$0.hasPrefix("/") && !$0.hasPrefix("~/") }) {
            error = L("项目目录需要使用绝对路径，或以 ~/ 开头。", "Project folders must be absolute paths or start with ~/.")
            return
        }
        saving = true
        error = nil
        Task { @MainActor in
            do {
                try await model.updateSettings(
                    capture: CaptureSettings(enabled: captureEnabled, scope: scope, roots: roots, history: history),
                    ai: AISettings(enabled: aiEnabled, titleMode: titleMode, summaryMode: summaryMode,
                                   backgroundRunner: backgroundRunner, scope: aiScope, language: language))
            } catch { self.error = error.localizedDescription }
            saving = false
        }
    }
}

private func harnessName(_ value: String) -> String {
    switch value {
    case "codex": return "Codex"
    case "claude-code", "claude": return "Claude Code"
    case "cursor": return "Cursor"
    case "gemini-cli", "gemini": return "Gemini CLI"
    case "opencode": return "OpenCode"
    case "copilot": return "GitHub Copilot"
    case "factory-droid": return "Factory Droid"
    case "qwen-code": return "Qwen Code"
    case "iflow": return "iFlow CLI"
    case "codebuddy": return "CodeBuddy Code"
    case "devin": return "Devin"
    case "copilot-cli": return "GitHub Copilot CLI"
    case "windsurf": return "Windsurf"
    case "cline": return "Cline"
    case "kiro": return "Kiro"
    case "trae": return "Trae"
    case "augment": return "Augment"
    case "junie": return "Junie"
    case "amp": return "Amp"
    case "kilo": return "Kilo Code"
    case "goose": return "Goose"
    case "crush": return "Crush"
    default: return value
    }
}

private func harnessShort(_ value: String) -> String {
    switch value {
    case "codex": return "CX"
    case "claude-code", "claude": return "CC"
    case "cursor": return "CU"
    case "gemini-cli", "gemini": return "GM"
    case "opencode": return "OC"
    case "copilot": return "GH"
    case "factory-droid": return "FD"
    case "qwen-code": return "QW"
    case "iflow": return "IF"
    case "codebuddy": return "CB"
    case "devin": return "DV"
    case "copilot-cli": return "GC"
    case "windsurf": return "WS"
    case "cline": return "CL"
    case "kiro": return "KR"
    case "trae": return "TR"
    case "augment": return "AU"
    case "junie": return "JU"
    case "amp": return "AM"
    case "kilo": return "KI"
    case "goose": return "GO"
    case "crush": return "CR"
    default: return String(value.prefix(2)).uppercased()
    }
}

private func harnessColor(_ value: String) -> Color {
    switch value {
    case "codex": return .teal
    case "claude-code", "claude": return .orange
    case "copilot": return .indigo
    case "gemini-cli", "gemini": return .blue
    default: return .gray
    }
}

private func nodeColor(_ kind: String) -> Color {
    switch kind {
    case "decision": return .orange
    case "milestone": return .green
    case "pivot": return .purple
    case "issue": return .red
    default: return .gray
    }
}
private func nodeKind(_ kind: String) -> String {
    switch kind {
    case "decision": return L("决定", "Decision")
    case "milestone": return L("里程碑", "Milestone")
    case "pivot": return L("转向", "Pivot")
    case "issue": return L("问题或返工", "Issue or rework")
    default: return L("进展", "Status")
    }
}
private func safeSourceURL(_ value: String?) -> URL? {
    guard let value, let url = URL(string: value),
          let scheme = url.scheme?.lowercased(), ["http", "https"].contains(scheme),
          url.host != nil else { return nil }
    return url
}

/// Parsing is cached: lists sort and label hundreds of rows on every redraw.
private final class DateCache {
    static let shared = DateCache()
    private let iso = ISO8601DateFormatter()
    private var parsed: [String: Date] = [:]
    private var formatters: [String: DateFormatter] = [:]

    /// Formatters follow the app language; each pattern is built once per language.
    func formatter(_ zhPattern: String, _ enPattern: String) -> DateFormatter {
        let english = AppLanguage.isEnglish
        let key = (english ? "en:" : "zh:") + zhPattern
        if let known = formatters[key] { return known }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: english ? "en_US" : "zh_CN")
        formatter.dateFormat = english ? enPattern : zhPattern
        formatters[key] = formatter
        return formatter
    }
    var clock: DateFormatter { formatter("HH:mm", "HH:mm") }
    var weekday: DateFormatter { formatter("EEE", "EEE") }
    var day: DateFormatter { formatter("M/d", "M/d") }

    func date(_ value: String) -> Date {
        if let known = parsed[value] { return known }
        // Python writes microseconds and an explicit offset; drop the fraction.
        var trimmed = value
        if let dot = value.firstIndex(of: "."),
           let end = value[dot...].firstIndex(where: { $0 == "+" || $0 == "-" || $0 == "Z" }) {
            trimmed = String(value[..<dot]) + String(value[end...])
        }
        let result = iso.date(from: trimmed) ?? .distantPast
        if parsed.count > 20_000 { parsed.removeAll() }
        parsed[value] = result
        return result
    }
}

private func traceDate(_ value: String) -> Date { DateCache.shared.date(value) }

private func shortTime(_ value: String) -> String {
    let date = traceDate(value)
    guard date != .distantPast else { return "" }
    let cache = DateCache.shared
    return (Calendar.current.isDateInToday(date) ? cache.clock : cache.day).string(from: date)
}

private func relativeTime(_ value: String) -> String {
    let date = traceDate(value)
    guard date != .distantPast else { return "" }
    let seconds = Date().timeIntervalSince(date)
    let calendar = Calendar.current
    if seconds < 60 { return L("刚刚", "Just now") }
    if seconds < 3600 { return L("\(Int(seconds / 60)) 分钟前", "\(Int(seconds / 60)) min ago") }
    let cache = DateCache.shared
    if calendar.isDateInToday(date) { return cache.clock.string(from: date) }
    if calendar.isDateInYesterday(date) { return L("昨天", "Yesterday") }  // The time of day only for today.
    if seconds < 7 * 86400 { return cache.weekday.string(from: date) }
    return cache.day.string(from: date)
}

private func runtimeLabel(_ state: String) -> String {
    switch state {
    case "running": return L("进行中", "In progress")
    case "waiting": return L("待授权", "Needs approval")
    case "asking": return L("待回答", "Needs answer")
    case "awaiting_user": return L("已回复", "Replied")
    case "interrupted": return L("已中断", "Interrupted")
    case "failed": return L("出错", "Error")
    case "ready": return L("已打开", "Open")
    case "stale": return L("已无动静", "Quiet")
    default: return L("空闲", "Idle")
    }
}

private func runtimeColor(_ state: String) -> Color {
    switch state {
    case "running": return .blue
    case "waiting": return .orange
    case "failed": return .red
    default: return Color.secondary
    }
}

private func projectName(_ path: String) -> String {
    let name = URL(fileURLWithPath: path).lastPathComponent
    if path == NSHomeDirectory() { return L("主目录", "Home") }
    return name.isEmpty || name == "/" ? path : name
}


/// A short dashed line where earlier path points are folded away.
private struct DashedStub: View {
    var body: some View {
        GeometryReader { geometry in
            Path { path in
                path.move(to: CGPoint(x: 3.5, y: 0))
                path.addLine(to: CGPoint(x: 3.5, y: geometry.size.height))
            }
            .stroke(Color.secondary.opacity(0.45), style: StrokeStyle(lineWidth: 1, dash: [2, 2]))
        }
    }
}
