import AppKit

/// Docks the window to a screen edge: dragged to the left, right or top edge, it snaps there and
/// slides out of sight, leaving a thin strip; touching that edge brings it back.
@MainActor
final class EdgeDock {
    enum Edge: Equatable { case left, right, top }

    /// How close to an edge a drag must end to dock.
    static let snapDistance: CGFloat = 12
    /// What stays on screen while hidden.
    static let strip: CGFloat = 4
    /// How long the pointer must stay away before the window hides.
    static let hideDelay: TimeInterval = 0.6

    private let panel: TracePanel
    private let onChange: () -> Void
    private(set) var edge: Edge?
    private(set) var hidden = false
    private var armed = false  // The pointer has been over the window since it last appeared.
    private var outsideSince: Date?
    private var mouseWatch: Timer?
    private var dragWatch: Timer?
    /// Where the pointer is and which buttons are down (replaced in tests).
    var pointer: () -> NSPoint = { NSEvent.mouseLocation }
    var buttons: () -> Int = { NSEvent.pressedMouseButtons }

    var enabled: Bool {
        didSet {
            guard enabled != oldValue else { return }
            if enabled { settle() } else { undock() }
        }
    }

    init(panel: TracePanel, enabled: Bool, onChange: @escaping () -> Void) {
        self.panel = panel
        self.enabled = enabled
        self.onChange = onChange
    }

    /// The person started dragging the window: decide where it docks once the mouse is released.
    func dragBegan() {
        guard enabled, buttons() & 1 != 0 else { return }
        dragWatch?.invalidate()
        dragWatch = Timer.scheduledTimer(withTimeInterval: 0.05, repeats: true) { [weak self] timer in
            MainActor.assumeIsolated {
                guard let self, self.buttons() & 1 == 0 else { return }
                timer.invalidate()
                self.settle()
            }
        }
    }

    /// Dock to the edge the window touches (or was hidden at), or undock if it touches none.
    func settle() {
        guard enabled, let screen = currentScreen() else { return }
        let frame = panel.frame
        guard let edge = Self.edge(of: frame, screen: screen.frame, visible: screen.visibleFrame,
                                   others: NSScreen.screens.map(\.frame).filter { $0 != screen.frame }) else {
            undock()
            return
        }
        self.edge = edge
        hidden = false
        armed = Self.trigger(at: edge, frame: frame, screen: screen.frame, visible: screen.visibleFrame)
            .union(frame).contains(pointer())
        panel.keepsFrame = true
        move(to: Self.shown(frame, at: edge, screen: screen.frame, visible: screen.visibleFrame))
        watchMouse()
        onChange()
    }

    /// Bring a hidden window back (the pointer touched the edge, or the window was summoned).
    func reveal() {
        guard let edge, hidden, let screen = currentScreen() else { return }
        hidden = false
        armed = false
        outsideSince = nil
        move(to: Self.shown(panel.frame, at: edge, screen: screen.frame, visible: screen.visibleFrame))
    }

    private func hide() {
        guard let edge, !hidden, let screen = currentScreen() else { return }
        hidden = true
        move(to: Self.hidden(panel.frame, at: edge, screen: screen.frame, visible: screen.visibleFrame))
    }

    private func undock() {
        mouseWatch?.invalidate()
        mouseWatch = nil
        let wasDocked = edge != nil
        if let edge, hidden, let screen = currentScreen() {
            move(to: Self.shown(panel.frame, at: edge, screen: screen.frame, visible: screen.visibleFrame))
        }
        edge = nil
        hidden = false
        panel.keepsFrame = false
        if wasDocked { onChange() }
    }

    private func watchMouse() {
        guard mouseWatch == nil else { return }
        // Polled, not tracked: a window that is mostly off screen gets no tracking events. The timer
        // runs only in the default run loop mode, so nothing hides while a menu is open.
        let timer = Timer(timeInterval: 0.1, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.checkMouse() }
        }
        RunLoop.main.add(timer, forMode: .default)
        mouseWatch = timer
    }

    private func checkMouse() {
        guard let edge, panel.isVisible, let screen = currentScreen() else { return }
        let mouse = pointer()
        if hidden {
            if Self.trigger(at: edge, frame: panel.frame, screen: screen.frame, visible: screen.visibleFrame).contains(mouse) {
                reveal()
                armed = true
            }
            return
        }
        let over = panel.frame.insetBy(dx: -6, dy: -6).contains(mouse)
            || NSApp.windows.contains { $0 !== panel && $0.isVisible && $0.className != "NSStatusBarWindow" && $0.frame.contains(mouse) }
        if over { armed = true }
        // Stay out while the person types, drags, or has a sheet open.
        let busy = buttons() != 0 || panel.attachedSheet != nil
            || (panel.isKeyWindow && panel.firstResponder is NSTextView)
        if over || busy || !armed {
            outsideSince = nil
        } else if let since = outsideSince {
            if Date().timeIntervalSince(since) >= Self.hideDelay { hide() }
        } else {
            outsideSince = Date()
        }
    }

    private func move(to frame: NSRect) {
        guard panel.frame != frame else { return }
        NSAnimationContext.runAnimationGroup { context in
            context.duration = 0.18
            panel.animator().setFrame(frame, display: true)
        }
    }

    private func currentScreen() -> NSScreen? {
        // A hidden window is mostly off screen: use the screen holding most of it, or its edge strip.
        NSScreen.screens.max { $0.frame.intersection(panel.frame).area < $1.frame.intersection(panel.frame).area }
            .flatMap { $0.frame.intersects(panel.frame) ? $0 : nil } ?? panel.screen ?? NSScreen.main
    }

    // MARK: - Geometry

    /// The edge a window frame docks to: within `snapDistance` of it or past it, and an outer edge
    /// (no other screen continues there). The nearest wins when two qualify.
    static func edge(of frame: NSRect, screen: NSRect, visible: NSRect, others: [NSRect]) -> Edge? {
        func continues(_ beyond: NSRect) -> Bool { others.contains { $0.intersects(beyond) } }
        var candidates: [(Edge, CGFloat)] = []
        let left = frame.minX - screen.minX
        if left <= snapDistance,
           !continues(NSRect(x: screen.minX - 2, y: frame.minY, width: 2, height: frame.height)) {
            candidates.append((.left, max(left, 0)))
        }
        let right = screen.maxX - frame.maxX
        if right <= snapDistance,
           !continues(NSRect(x: screen.maxX, y: frame.minY, width: 2, height: frame.height)) {
            candidates.append((.right, max(right, 0)))
        }
        let top = visible.maxY - frame.maxY
        if top <= snapDistance,
           !continues(NSRect(x: frame.minX, y: screen.maxY, width: frame.width, height: 2)) {
            candidates.append((.top, max(top, 0)))
        }
        return candidates.min { $0.1 < $1.1 }?.0
    }

    /// Flush against the edge, otherwise kept inside the visible area.
    static func shown(_ frame: NSRect, at edge: Edge, screen: NSRect, visible: NSRect) -> NSRect {
        var result = frame
        result.origin.x = min(max(frame.minX, visible.minX), visible.maxX - frame.width)
        result.origin.y = min(max(frame.minY, visible.minY), visible.maxY - frame.height)
        switch edge {
        case .left: result.origin.x = screen.minX
        case .right: result.origin.x = screen.maxX - frame.width
        case .top: result.origin.y = visible.maxY - frame.height
        }
        return result
    }

    /// Slid past the edge, `strip` points still on screen.
    static func hidden(_ frame: NSRect, at edge: Edge, screen: NSRect, visible: NSRect) -> NSRect {
        var result = shown(frame, at: edge, screen: screen, visible: visible)
        switch edge {
        case .left: result.origin.x = screen.minX - frame.width + strip
        case .right: result.origin.x = screen.maxX - strip
        case .top: result.origin.y = visible.maxY - strip
        }
        return result
    }

    /// Where the pointer brings a hidden window back: the edge beside it. At the top this includes
    /// the menu bar, so pushing the pointer up is enough.
    static func trigger(at edge: Edge, frame: NSRect, screen: NSRect, visible: NSRect) -> NSRect {
        switch edge {
        case .left: return NSRect(x: screen.minX, y: frame.minY, width: strip, height: frame.height)
        case .right: return NSRect(x: screen.maxX - strip, y: frame.minY, width: strip, height: frame.height)
        case .top: return NSRect(x: frame.minX, y: visible.maxY - strip, width: frame.width, height: screen.maxY - visible.maxY + strip)
        }
    }
}

private extension NSRect {
    var area: CGFloat { isNull ? 0 : width * height }
}
