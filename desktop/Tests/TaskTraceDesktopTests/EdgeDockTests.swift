import AppKit
import XCTest
@testable import TaskTraceDesktop

/// Geometry of docking the window to a screen edge (EdgeDock). Screens use AppKit coordinates:
/// origin at the bottom left, the menu bar at the top of the main screen.
@MainActor
final class EdgeDockTests: XCTestCase {
    let screen = NSRect(x: 0, y: 0, width: 1440, height: 900)
    let visible = NSRect(x: 0, y: 0, width: 1440, height: 875)  // Below a 25-point menu bar.
    let window = NSSize(width: 390, height: 520)

    func frame(x: CGFloat, y: CGFloat) -> NSRect { NSRect(origin: NSPoint(x: x, y: y), size: window) }

    func testDocksOnlyNearAnEdge() {
        XCTAssertEqual(EdgeDock.edge(of: frame(x: 6, y: 200), screen: screen, visible: visible, others: []), .left)
        XCTAssertEqual(EdgeDock.edge(of: frame(x: 1440 - 390 - 3, y: 200), screen: screen, visible: visible, others: []), .right)
        XCTAssertEqual(EdgeDock.edge(of: frame(x: 500, y: 875 - 520), screen: screen, visible: visible, others: []), .top)
        XCTAssertNil(EdgeDock.edge(of: frame(x: 40, y: 200), screen: screen, visible: visible, others: []))
    }

    func testAWindowAlreadyHiddenPastTheEdgeStillDocks() {
        // Relaunched while hidden: the saved frame is the hidden one.
        let hidden = EdgeDock.hidden(frame(x: 0, y: 200), at: .left, screen: screen, visible: visible)
        XCTAssertEqual(hidden.minX, -390 + EdgeDock.strip)
        XCTAssertEqual(EdgeDock.edge(of: hidden, screen: screen, visible: visible, others: []), .left)
    }

    func testTheNearestEdgeWinsInACorner() {
        XCTAssertEqual(EdgeDock.edge(of: frame(x: 10, y: 875 - 520 - 2), screen: screen, visible: visible, others: []), .top)
        XCTAssertEqual(EdgeDock.edge(of: frame(x: 1, y: 875 - 520 - 10), screen: screen, visible: visible, others: []), .left)
    }

    func testAnEdgeSharedWithAnotherScreenDoesNotDock() {
        // A second screen to the right: hiding there would show the window on that screen.
        let second = NSRect(x: 1440, y: 0, width: 1920, height: 1080)
        XCTAssertNil(EdgeDock.edge(of: frame(x: 1440 - 390, y: 200), screen: screen, visible: visible, others: [second]))
        // A screen to the right but lower down does not continue beside the window.
        let lower = NSRect(x: 1440, y: -1200, width: 1920, height: 1080)
        XCTAssertEqual(EdgeDock.edge(of: frame(x: 1440 - 390, y: 200), screen: screen, visible: visible, others: [lower]), .right)
    }

    func testShownIsFlushAndInsideTheVisibleArea() {
        let shown = EdgeDock.shown(frame(x: -30, y: 800), at: .left, screen: screen, visible: visible)
        XCTAssertEqual(shown.minX, 0)
        XCTAssertEqual(shown.maxY, 875, "kept below the menu bar")
        XCTAssertEqual(EdgeDock.shown(frame(x: 1200, y: 100), at: .right, screen: screen, visible: visible).maxX, 1440)
        XCTAssertEqual(EdgeDock.shown(frame(x: 300, y: 500), at: .top, screen: screen, visible: visible).maxY, 875)
    }

    func testHiddenLeavesAStripOnScreen() {
        let right = EdgeDock.hidden(frame(x: 1000, y: 100), at: .right, screen: screen, visible: visible)
        XCTAssertEqual(screen.intersection(right).width, EdgeDock.strip)
        let top = EdgeDock.hidden(frame(x: 300, y: 300), at: .top, screen: screen, visible: visible)
        XCTAssertEqual(top.minY, 875 - EdgeDock.strip, "the strip shows just below the menu bar")
        XCTAssertEqual(top.minX, 300)
    }

    func testTheTriggerIsTheEdgeBesideTheWindow() {
        let hidden = EdgeDock.hidden(frame(x: 0, y: 200), at: .left, screen: screen, visible: visible)
        let trigger = EdgeDock.trigger(at: .left, frame: hidden, screen: screen, visible: visible)
        XCTAssertTrue(trigger.contains(NSPoint(x: 0, y: 300)))
        XCTAssertFalse(trigger.contains(NSPoint(x: 0, y: 100)), "below the window")
        XCTAssertFalse(trigger.contains(NSPoint(x: 20, y: 300)))
        // At the top, pushing the pointer into the menu bar is enough.
        let top = EdgeDock.hidden(frame(x: 300, y: 300), at: .top, screen: screen, visible: visible)
        XCTAssertTrue(EdgeDock.trigger(at: .top, frame: top, screen: screen, visible: visible).contains(NSPoint(x: 400, y: 899)))
    }

    /// A real window at the right edge of this Mac's screen, with a simulated pointer.
    func testHidesWhenThePointerLeavesAndComesBackAtTheEdge() {
        _ = NSApplication.shared
        guard let display = NSScreen.main else { return }  // No display: the geometry tests above cover it.
        let start = NSRect(x: display.frame.maxX - 160, y: display.visibleFrame.midY, width: 160, height: 90)
        let others = NSScreen.screens.map(\.frame).filter { $0 != display.frame }
        guard EdgeDock.edge(of: start, screen: display.frame, visible: display.visibleFrame, others: others) == .right else { return }
        let panel = TracePanel(contentRect: start, styleMask: [.titled], backing: .buffered, defer: false)
        panel.orderFrontRegardless()
        defer { panel.orderOut(nil) }
        func wait(_ seconds: TimeInterval) { RunLoop.main.run(until: Date().addingTimeInterval(seconds)) }

        var mouse = NSPoint(x: panel.frame.midX, y: panel.frame.midY)  // Over the window, as after a drag.
        var held = 0
        let dock = EdgeDock(panel: panel, enabled: false) {}
        dock.pointer = { mouse }
        dock.buttons = { held }
        dock.enabled = true
        XCTAssertEqual(dock.edge, .right)
        XCTAssertTrue(panel.keepsFrame)

        mouse = NSPoint(x: display.frame.midX - 200, y: display.frame.midY - 200)
        held = 1  // Still dragging something elsewhere: stays out.
        wait(1.0)
        XCTAssertFalse(dock.hidden)
        held = 0
        wait(1.2)
        XCTAssertTrue(dock.hidden, "hides once the pointer has been away")
        XCTAssertEqual(display.frame.intersection(panel.frame).width, EdgeDock.strip)

        mouse = NSPoint(x: display.frame.maxX - 1, y: panel.frame.midY)  // Touches the edge beside it.
        wait(0.6)
        XCTAssertFalse(dock.hidden, "comes back at the edge")
        XCTAssertEqual(panel.frame.maxX, display.frame.maxX)

        dock.enabled = false
        XCTAssertNil(dock.edge)
        XCTAssertFalse(panel.keepsFrame)
    }
}
