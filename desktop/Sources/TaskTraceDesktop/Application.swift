import AppKit
import Carbon
import Combine
import SwiftUI

@MainActor
final class BackendSupervisor: ObservableObject {
    @Published private(set) var startupError: String?
    @Published private(set) var starting = false
    private var process: Process?
    private var logHandle: FileHandle?
    private var closing = false
    private var recoveries = 0
    private let baseURL = URL(string: "http://127.0.0.1:62679")!

    private func health() async -> Bool? {
        var request = URLRequest(url: baseURL.appendingPathComponent("api/health"))
        request.timeoutInterval = 1.5
        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            guard (response as? HTTPURLResponse)?.statusCode == 200,
                  let object = try JSONSerialization.jsonObject(with: data) as? [String: Any] else { return false }
            guard object["service"] as? String == "task-trace", object["version"] as? String == "0.7.0" else { return false }
            // A service left running by an older build of this app (after a crash or forced quit)
            // would keep serving old logic: stop it, and start this build's own.
            if let mine = bundledBuild, (object["build"] as? String ?? "") != mine,
               let pid = object["pid"] as? Int, pid > 0 {
                kill(pid_t(pid), SIGTERM)
                try? await Task.sleep(nanoseconds: 1_500_000_000)
                return nil
            }
            return true
        } catch { return nil }
    }

    private var bundledBuild: String? {
        guard let url = Bundle.main.resourceURL?.appendingPathComponent("companion/BUILD"),
              let text = try? String(contentsOf: url, encoding: .utf8) else { return nil }
        let value = text.trimmingCharacters(in: .whitespacesAndNewlines)
        return value.isEmpty ? nil : value
    }

    static func commandLineToolsInstalled() -> Bool {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/xcode-select")
        process.arguments = ["-p"]
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        do { try process.run(); process.waitUntilExit(); return process.terminationStatus == 0 } catch { return false }
    }

    func ensureRunning() async {
        guard !starting, !closing else { return }
        starting = true
        defer { starting = false }
        let compatible = await health()
        guard !closing else { return }
        if let compatible {
            startupError = compatible ? nil : L("本地服务版本不兼容或端口已占用。请退出旧版 hhhh 后重试。", "The local service is incompatible or the port is in use. Quit the old hhhh and try again.")
            return
        }
        if process?.isRunning == true { return }
        guard let resources = Bundle.main.resourceURL else {
            startupError = L("未找到应用资源。请运行安装脚本后打开 hhhh.app。", "App resources not found. Run the install script, then open hhhh.app.")
            return
        }
        let backend = resources.appendingPathComponent("companion", isDirectory: true)
        let entry = backend.appendingPathComponent("companion.py")
        guard FileManager.default.fileExists(atPath: entry.path) else {
            startupError = L("应用缺少本地采集服务。请重新构建并安装 hhhh.app。", "The app is missing its local service. Rebuild and reinstall hhhh.app.")
            return
        }
        let home = FileManager.default.homeDirectoryForCurrentUser
        let candidates = ["/usr/bin/python3", "/Library/Developer/CommandLineTools/usr/bin/python3",
                          "/opt/homebrew/bin/python3", "/usr/local/bin/python3"]
        // /usr/bin/python3 is only a stub (it opens an install dialog) until the Command Line Tools are installed.
        let tools = Self.commandLineToolsInstalled()
        guard let python = candidates.first(where: { FileManager.default.isExecutableFile(atPath: $0) && (tools || !$0.hasPrefix("/usr/bin/")) }) else {
            startupError = L("需要 Python 3：请在终端运行 xcode-select --install 安装 Apple 命令行工具（或用 Homebrew 安装 python），然后重新打开 hhhh。",
                             "Python 3 is needed: run xcode-select --install in Terminal to install Apple's Command Line Tools (or install python with Homebrew), then reopen hhhh.")
            return
        }
        do {
            let logs = home.appendingPathComponent("Library/Logs/TaskTrace", isDirectory: true)
            try FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
            let file = logs.appendingPathComponent("desktop-backend.log")
            if !FileManager.default.fileExists(atPath: file.path) {
                FileManager.default.createFile(atPath: file.path, contents: nil,
                                              attributes: [.posixPermissions: 0o600])
            }
            let handle = try FileHandle(forWritingTo: file)
            try handle.seekToEnd()
            let child = Process()
            child.executableURL = URL(fileURLWithPath: python)
            child.arguments = [entry.path, "--port", "62679"]
            child.currentDirectoryURL = backend
            var environment = ProcessInfo.processInfo.environment
            environment.removeValue(forKey: "CODEX_THREAD_ID")
            environment["TASK_TRACE_INTERNAL"] = "1"
            environment["PYTHONUNBUFFERED"] = "1"
            let localBin = home.appendingPathComponent(".local/bin").path
            environment["PATH"] = [localBin, "/opt/homebrew/bin", "/usr/local/bin",
                                   environment["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin"].joined(separator: ":")
            // No source-checkout paths: hooks use the runtime copy in the data
            // directory, so the app never needs to touch ~/Documents.
            child.environment = environment
            child.standardInput = FileHandle.nullDevice
            child.standardOutput = handle
            child.standardError = handle
            child.terminationHandler = { [weak self] _ in
                Task { @MainActor in
                    guard let self, !self.closing else { return }
                    self.startupError = L("采集服务已退出，正在尝试重新连接。日志位于 ~/Library/Logs/TaskTrace。", "The local service stopped; reconnecting. Logs are in ~/Library/Logs/TaskTrace.")
                    guard self.recoveries < 3 else { return }
                    self.recoveries += 1
                    try? await Task.sleep(nanoseconds: 3_000_000_000)
                    await self.ensureRunning()
                }
            }
            guard !closing else { try? handle.close(); return }
            try child.run()
            try? logHandle?.close()
            process = child
            logHandle = handle
            for _ in 0..<30 {
                if closing { return }
                if await health() == true { startupError = nil; return }
                if !child.isRunning { break }
                try? await Task.sleep(nanoseconds: 250_000_000)
            }
            startupError = L("采集服务尚未就绪。可从菜单栏重试启动；已有记录保留在本机。", "The local service is not ready yet. Retry from the menu bar; your records are kept on this Mac.")
        } catch {
            startupError = L("无法启动采集服务：\(error.localizedDescription)", "Could not start the local service: \(error.localizedDescription)")
        }
    }

    func retry() async { recoveries = 0; await ensureRunning() }

    /// Only terminates the process this app created, never a reused service.
    func close() async {
        closing = true
        if let child = process, child.isRunning {
            child.terminate()
            for _ in 0..<100 {
                if !child.isRunning { break }
                try? await Task.sleep(nanoseconds: 250_000_000)
            }
            if child.isRunning { kill(child.processIdentifier, SIGKILL) }
        }
        try? logHandle?.close()
    }
}

private struct DesktopContainer: View {
    @ObservedObject var model: CompanionModel
    @ObservedObject var backend: BackendSupervisor
    let onWindowPinChange: (Bool) -> Void
    let onEdgeDockChange: (Bool) -> Void

    var body: some View {
        VStack(spacing: 0) {
            if let error = backend.startupError {
                HStack(alignment: .top, spacing: 12) {
                    Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
                    Text(error).font(.callout).frame(maxWidth: .infinity, alignment: .leading)
                    Button(L("重试启动", "Retry")) { Task { await backend.retry(); await model.refresh() } }
                }
                .padding(12)
                .background(Color.orange.opacity(0.1))
                Divider()
            }
            TaskTraceRootView(model: model, onWindowPinChange: onWindowPinChange, onEdgeDockChange: onEdgeDockChange)
        }
    }
}

final class TracePanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { true }
    /// Docked at a screen edge, the window may sit mostly off screen; AppKit would pull it back.
    var keepsFrame = false

    override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect {
        keepsFrame ? frameRect : super.constrainFrameRect(frameRect, to: screen)
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, NSMenuDelegate {
    private let model = CompanionModel()
    private let backend = BackendSupervisor()
    private var panel: TracePanel!
    private var statusItem: NSStatusItem!
    private var floatingItem: NSMenuItem!
    private var edgeDockItem: NSMenuItem!
    private var dock: EdgeDock!
    private var connectionItem: NSMenuItem!
    private var aiItem: NSMenuItem!
    private var scopeItems: [String: NSMenuItem] = [:]
    private var iconWatch: AnyCancellable?
    private var hotKey: EventHotKeyRef?
    private var hotKeyHandler: EventHandlerRef?
    private var shortcutRegistered = false
    private var shutdownRequested = false
    private var floating: Bool {
        get { UserDefaults.standard.bool(forKey: "tasktrace.floating") }
        set { UserDefaults.standard.set(newValue, forKey: "tasktrace.floating") }
    }
    private var edgeDocking: Bool {
        get { UserDefaults.standard.bool(forKey: "tasktrace.edgeDock") }
        set { UserDefaults.standard.set(newValue, forKey: "tasktrace.edgeDock") }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        // Reopening the app should reveal the existing component, not start another service.
        let peers = NSRunningApplication.runningApplications(withBundleIdentifier: "local.tasktrace.desktop")
        if peers.contains(where: { $0.processIdentifier != ProcessInfo.processInfo.processIdentifier }) {
            DistributedNotificationCenter.default().postNotificationName(.init("local.tasktrace.desktop.show"), object: nil)
            NSApp.terminate(nil)
            return
        }
        NSApp.setActivationPolicy(.accessory)
        makeMainMenu()
        makeWindow()
        makeStatusItem()
        registerShortcut()
        DistributedNotificationCenter.default().addObserver(self, selector: #selector(showWindow),
                                                           name: .init("local.tasktrace.desktop.show"), object: nil)
        model.start()
        showWindow()
        dock.settle()  // Launched docked: the saved frame may be the hidden one.
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil,
                                               queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.dock.settle() }
        }
        Task { await backend.ensureRunning(); await model.refresh() }
    }

    private func makeWindow() {
        panel = TracePanel(contentRect: NSRect(x: 0, y: 0, width: 390, height: 520),
                           styleMask: [.titled, .closable, .miniaturizable, .resizable],
                           backing: .buffered, defer: false)
        panel.title = L("hhhh", "hhhh")
        panel.titleVisibility = .visible
        panel.identifier = NSUserInterfaceItemIdentifier("tasktrace.main")
        panel.isReleasedWhenClosed = false
        panel.hidesOnDeactivate = false
        panel.isFloatingPanel = floating
        panel.level = floating ? .floating : .normal
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.minSize = NSSize(width: 340, height: 320)
        panel.delegate = self
        panel.center()
        // Start the compact layout with its own saved frame, instead of restoring
        // a wide window from the previous two-column interface.
        panel.setFrameAutosaveName("TaskTraceTodoWindow")
        panel.contentView = NSHostingView(rootView: DesktopContainer(model: model, backend: backend,
                                                                     onWindowPinChange: { [weak self] pinned in
                                                                         self?.setFloating(pinned)
                                                                     },
                                                                     onEdgeDockChange: { [weak self] on in
                                                                         self?.setEdgeDocking(on)
                                                                     }))
        dock = EdgeDock(panel: panel, enabled: edgeDocking) { [weak self] in self?.applyLevel() }
    }

    private func makeMainMenu() {
        let main = NSMenu()
        let application = NSMenuItem()
        let appMenu = NSMenu()
        let about = NSMenuItem(title: L("关于hhhh", "About hhhh"), action: #selector(showAbout), keyEquivalent: "")
        about.target = self
        appMenu.addItem(about)
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: L("退出hhhh", "Quit hhhh"), action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        application.submenu = appMenu
        main.addItem(application)
        let edit = NSMenuItem()
        let editMenu = NSMenu(title: L("编辑", "Edit"))
        for (title, selector, key) in [(L("撤销", "Undo"), Selector(("undo:")), "z"),
                                       (L("剪切", "Cut"), #selector(NSText.cut(_:)), "x"),
                                       (L("复制", "Copy"), #selector(NSText.copy(_:)), "c"),
                                       (L("粘贴", "Paste"), #selector(NSText.paste(_:)), "v"),
                                       (L("全选", "Select All"), #selector(NSText.selectAll(_:)), "a")] {
            editMenu.addItem(withTitle: title, action: selector, keyEquivalent: key)
        }
        edit.submenu = editMenu
        main.addItem(edit)
        NSApp.mainMenu = main
    }

    private func makeStatusItem() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        statusItem.button?.image = Self.traceIcon(dashed: false)
        statusItem.button?.toolTip = L("hhhh · Control–Option–T 显示或隐藏", "hhhh · Control–Option–T to show or hide")
        statusItem.button?.setAccessibilityLabel(L("hhhh菜单", "hhhh menu"))
        // A dashed trace while session AIs are not keeping cards.
        iconWatch = model.$ai.receive(on: RunLoop.main).sink { [weak self] ai in
            self?.statusItem.button?.image = Self.traceIcon(dashed: ai?.enabled == false)
        }
        let menu = NSMenu()
        menu.delegate = self
        aiItem = NSMenuItem(title: L("启用任务卡更新", "Update task cards"), action: #selector(toggleAI), keyEquivalent: "")
        aiItem.target = self
        menu.addItem(aiItem)
        let scope = NSMenuItem(title: L("维护范围", "Cards for"), action: nil, keyEquivalent: "")
        let scopeMenu = NSMenu()
        for (value, title) in [("pinned", L("固定的任务", "Pinned tasks")), ("all", L("所有任务", "All tasks"))] {
            let item = NSMenuItem(title: title, action: #selector(chooseScope(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = value
            scopeMenu.addItem(item)
            scopeItems[value] = item
        }
        scope.submenu = scopeMenu
        menu.addItem(scope)
        menu.addItem(.separator())
        let show = NSMenuItem(title: L("显示 / 隐藏", "Show / Hide"), action: #selector(toggleWindow), keyEquivalent: "t")
        show.keyEquivalentModifierMask = [.control, .option]
        show.target = self
        menu.addItem(show)
        floatingItem = NSMenuItem(title: L("悬浮置顶", "Keep on Top"), action: #selector(toggleFloating), keyEquivalent: "")
        floatingItem.target = self
        menu.addItem(floatingItem)
        edgeDockItem = NSMenuItem(title: L("贴边自动隐藏", "Hide at Screen Edge"), action: #selector(toggleEdgeDocking), keyEquivalent: "")
        edgeDockItem.target = self
        menu.addItem(edgeDockItem)
        menu.addItem(.separator())
        for (title, action) in [(L("设置…", "Settings…"), #selector(openSettings)),
                                (L("重新检测 AI 工具", "Detect AI Tools Again"), #selector(redetectTools)),
                                (L("打开数据文件夹", "Open Data Folder"), #selector(openDataFolder))] {
            let item = NSMenuItem(title: title, action: action, keyEquivalent: action == #selector(openSettings) ? "," : "")
            item.target = self
            menu.addItem(item)
        }
        // Only when something is wrong: the service is not connected.
        connectionItem = NSMenuItem(title: L("采集服务未连接，点击重新连接", "Service not connected — reconnect"), action: #selector(reconnect), keyEquivalent: "")
        connectionItem.target = self
        menu.addItem(connectionItem)
        menu.addItem(.separator())
        menu.addItem(withTitle: L("退出", "Quit"), action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        statusItem.menu = menu
    }

    /// An "h" of three points: one on top, the line forking down to two. Dashed while task card updates are off.
    static func traceIcon(dashed: Bool) -> NSImage {
        let image = NSImage(size: NSSize(width: 18, height: 18), flipped: false) { _ in
            NSColor.black.setStroke()
            NSColor.black.setFill()
            let top = NSPoint(x: 5.5, y: 14.5), left = NSPoint(x: 5.5, y: 3.5), right = NSPoint(x: 12.5, y: 3.5)
            let line = NSBezierPath()
            line.move(to: top)
            line.line(to: left)
            line.move(to: NSPoint(x: 5.5, y: 7.5))
            line.curve(to: NSPoint(x: 12.5, y: 7.5), controlPoint1: NSPoint(x: 5.5, y: 12), controlPoint2: NSPoint(x: 12.5, y: 12))
            line.line(to: right)
            line.lineWidth = 1.5
            line.lineCapStyle = .round
            if dashed { line.setLineDash([2.2, 2.2], count: 2, phase: 0) }
            line.stroke()
            for point in [top, left, right] {
                NSBezierPath(ovalIn: NSRect(x: point.x - 2.1, y: point.y - 2.1, width: 4.2, height: 4.2)).fill()
            }
            return true
        }
        image.isTemplate = true
        return image
    }

    @objc private func toggleAI() { updateAI { $0.enabled.toggle() } }

    @objc private func chooseScope(_ item: NSMenuItem) {
        guard let value = item.representedObject as? String else { return }
        updateAI { $0.scope = value }
    }

    private func updateAI(_ change: @escaping (inout AISettings) -> Void) {
        guard let ai = model.ai, let capture = model.capture else { return }
        var settings = AISettings(enabled: ai.enabled, titleMode: ai.titleMode, summaryMode: ai.summaryMode,
                                  backgroundRunner: ai.backgroundRunner, scope: ai.scope, language: ai.language)
        change(&settings)
        let captureSettings = CaptureSettings(enabled: capture.enabled, scope: capture.scope, roots: capture.roots)
        Task { @MainActor in try? await model.updateSettings(capture: captureSettings, ai: settings) }
    }

    @objc private func openSettings() {
        showWindow()
        NotificationCenter.default.post(name: .init("tasktrace.openSettings"), object: nil)
    }

    @objc private func redetectTools() { Task { @MainActor in try? await model.redetect() } }

    @objc private func openDataFolder() {
        Task { @MainActor in
            if let path = (try? await model.storage())?.path { NSWorkspace.shared.open(URL(fileURLWithPath: path)) }
        }
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        floatingItem.state = floating ? .on : .off
        edgeDockItem.state = edgeDocking ? .on : .off
        connectionItem.isHidden = model.isConnected
        aiItem.state = model.ai?.enabled == true ? .on : .off
        aiItem.isEnabled = model.ai != nil
        for (value, item) in scopeItems {
            item.state = model.ai?.scope == value ? .on : .off
            item.isEnabled = model.ai?.enabled == true
        }
    }

    @objc func showWindow() {
        guard panel != nil else { return }
        if panel.isMiniaturized { panel.deminiaturize(nil) }
        dock?.reveal()
        panel.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc private func toggleWindow() {
        if panel.isVisible && !panel.isMiniaturized { panel.orderOut(nil) }
        else { showWindow() }
    }

    @objc private func toggleFloating() {
        setFloating(!floating)
    }

    private func setFloating(_ pinned: Bool) {
        floating = pinned
        applyLevel()
        floatingItem?.state = floating ? .on : .off
    }

    @objc private func toggleEdgeDocking() {
        setEdgeDocking(!edgeDocking)
    }

    private func setEdgeDocking(_ on: Bool) {
        edgeDocking = on
        dock.enabled = on
        edgeDockItem?.state = on ? .on : .off
    }

    /// Kept on top when pinned, and while docked: a window sliding out from an edge must not
    /// come out behind other windows.
    private func applyLevel() {
        let onTop = floating || dock?.edge != nil
        panel.level = onTop ? .floating : .normal
        panel.isFloatingPanel = onTop
    }

    @objc private func reconnect() {
        Task { await backend.retry(); await model.refresh() }
    }

    @objc private func showAbout() {
        let alert = NSAlert()
        alert.messageText = L("hhhh", "hhhh")
        alert.informativeText = L("原生桌面组件 0.7.0\n\n点击任务查看详情，图钉把任务固定在顶部；窗口顶部图钉让窗口保持在最前。\nControl–Option–T：显示或隐藏\n\n任务数据保存在本机。归纳方式可在设置中选择。", "Native desktop widget 0.7.0\n\nClick a task for details; the pin keeps a task at the top, the window pin keeps the window in front.\nControl–Option–T: show or hide\n\nTask data stays on this Mac.")
            + (shortcutRegistered ? "" : L("\n\n快捷键注册失败，可能已被其他应用占用；可使用菜单栏唤起。", "\n\nThe shortcut could not be registered (another app may use it); use the menu bar instead."))
        alert.addButton(withTitle: L("好", "OK"))
        alert.runModal()
    }

    private func registerShortcut() {
        var type = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        let handler: EventHandlerUPP = { _, event, context in
            guard let context else { return OSStatus(eventNotHandledErr) }
            let delegate = Unmanaged<AppDelegate>.fromOpaque(context).takeUnretainedValue()
            Task { @MainActor in delegate.toggleWindow() }
            return noErr
        }
        let installed = InstallEventHandler(GetApplicationEventTarget(), handler, 1, &type,
                                            Unmanaged.passUnretained(self).toOpaque(), &hotKeyHandler)
        guard installed == noErr else { return }
        let id = EventHotKeyID(signature: OSType(0x54545243), id: 1)
        shortcutRegistered = RegisterEventHotKey(UInt32(kVK_ANSI_T), UInt32(controlKey | optionKey), id,
                                                 GetApplicationEventTarget(), 0, &hotKey) == noErr
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool { sender.orderOut(nil); return false }
    func windowWillMove(_ notification: Notification) { dock?.dragBegan() }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool { showWindow(); return true }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if shutdownRequested { return .terminateNow }
        shutdownRequested = true
        model.stop()
        if let hotKey { UnregisterEventHotKey(hotKey) }
        if let hotKeyHandler { RemoveEventHandler(hotKeyHandler) }
        Task { await backend.close(); NSApp.reply(toApplicationShouldTerminate: true) }
        return .terminateLater
    }
}

@main
enum TaskTraceApplication {
    @MainActor static func main() {
        let app = NSApplication.shared
        let delegate = AppDelegate()
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }
}
