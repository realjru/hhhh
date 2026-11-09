import AppKit
import SwiftUI

/// Edits text where it is shown: Return saves, Esc cancels, clicking away saves.
/// Option-Return adds a line in multi-line text.
struct InlineEditor: View {
    @Binding var text: String
    var font: Font = .callout
    var multiline = true
    let onCommit: () -> Void
    let onCancel: () -> Void
    @FocusState private var focused: Bool
    @State private var finished = false

    var body: some View {
        TextField("", text: $text, axis: multiline ? .vertical : .horizontal)
            .textFieldStyle(.plain)
            .font(font)
            .lineLimit(multiline ? 1...14 : 1...1)
            .focused($focused)
            .padding(.horizontal, 4)
            .padding(.vertical, 2)
            .background(Color(nsColor: .textBackgroundColor), in: RoundedRectangle(cornerRadius: 4))
            .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Color.accentColor.opacity(0.7)))
            .padding(.horizontal, -4)
            .onSubmit { finish(commit: true) }
            .onExitCommand { finish(commit: false) }
            .onAppear { focused = true }
            .onChange(of: focused) { _, now in if !now { finish(commit: true) } }
            .help(L("回车保存，Esc 取消；Option-回车换行", "Return saves, Esc cancels; Option-Return adds a line"))
    }

    private func finish(commit: Bool) {
        guard !finished else { return }
        finished = true
        if commit { onCommit() } else { onCancel() }
    }
}

extension View {
    /// Single click and double-click actions that step aside while the text is being edited.
    @ViewBuilder
    func taps(enabled: Bool, single: @escaping () -> Void, double: @escaping () -> Void) -> some View {
        if enabled {
            self.onTapGesture(count: 2, perform: double).onTapGesture(perform: single)
        } else {
            self
        }
    }
}

/// The action's name, shown right away next to the pointer. It lives in its own small
/// floating window, so the edge of the app's window or list never cuts it off.
struct HoverLabel: ViewModifier {
    let text: String

    func body(content: Content) -> some View {
        content
            .onHover { inside in
                if inside { HoverLabelPanel.shared.show(text) } else { HoverLabelPanel.shared.hide(text) }
            }
            .onDisappear { HoverLabelPanel.shared.hide(text) }
            .accessibilityLabel(text)
    }
}

@MainActor
final class HoverLabelPanel {
    static let shared = HoverLabelPanel()
    private var panel: NSPanel?
    private var current: String?

    func show(_ text: String) {
        current = text
        let label = NSHostingView(rootView:
            Text(text)
                .font(.system(size: 11))
                .padding(.horizontal, 7)
                .padding(.vertical, 3)
                .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 5))
                .overlay(RoundedRectangle(cornerRadius: 5).strokeBorder(Color.secondary.opacity(0.25)))
                .fixedSize())
        let size = label.fittingSize
        let panel = self.panel ?? {
            let made = NSPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
            made.isOpaque = false
            made.backgroundColor = .clear
            made.hasShadow = false
            made.level = .popUpMenu  // Above the floating app window.
            made.ignoresMouseEvents = true
            made.collectionBehavior = [.canJoinAllSpaces, .transient]
            self.panel = made
            return made
        }()
        panel.contentView = label
        // Above and slightly right of the pointer, kept on the screen it is on.
        let mouse = NSEvent.mouseLocation
        var origin = NSPoint(x: mouse.x + 8, y: mouse.y + 14)
        if let screen = NSScreen.screens.first(where: { $0.frame.contains(mouse) })?.visibleFrame {
            origin.x = min(max(origin.x, screen.minX + 4), screen.maxX - size.width - 4)
            origin.y = min(origin.y, screen.maxY - size.height - 4)
        }
        panel.setFrame(NSRect(origin: origin, size: size), display: true)
        panel.orderFrontRegardless()
    }

    func hide(_ text: String) {
        guard current == text else { return }
        current = nil
        panel?.orderOut(nil)
    }
}

extension View {
    func hoverLabel(_ text: String) -> some View { modifier(HoverLabel(text: text)) }
}
