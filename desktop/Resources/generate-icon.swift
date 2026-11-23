// Draw the hhhh mark (the same as assets/icon.svg) as a native macOS icon set.
// Compile with swiftc, run with an output .iconset directory, then use iconutil.
import AppKit

let output = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)
let sizes: [(String, Int)] = [
    ("icon_16x16.png", 16), ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32), ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128), ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256), ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512), ("icon_512x512@2x.png", 1024),
]
for (name, size) in sizes {
    let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size,
                                  bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
                                  isPlanar: false, colorSpaceName: .deviceRGB,
                                  bytesPerRow: 0, bitsPerPixel: 0)!
    let context = NSGraphicsContext(bitmapImageRep: bitmap)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = context
    context.cgContext.clear(CGRect(x: 0, y: 0, width: size, height: size))
    context.cgContext.scaleBy(x: CGFloat(size) / 64, y: CGFloat(size) / 64)
    NSColor(srgbRed: 52 / 255, green: 52 / 255, blue: 52 / 255, alpha: 1).setFill()
    NSBezierPath(roundedRect: NSRect(x: 4, y: 4, width: 56, height: 56),
                 xRadius: 12, yRadius: 12).fill()
    NSColor(srgbRed: 166 / 255, green: 188 / 255, blue: 230 / 255, alpha: 1).setStroke()
    let trace = NSBezierPath()
    trace.lineWidth = 3
    // An "h": one point on top, the line forking down to two points (y grows upward here).
    trace.move(to: NSPoint(x: 22, y: 49))
    trace.line(to: NSPoint(x: 22, y: 15))
    trace.move(to: NSPoint(x: 22, y: 27))
    trace.curve(to: NSPoint(x: 43, y: 27), controlPoint1: NSPoint(x: 22, y: 39), controlPoint2: NSPoint(x: 43, y: 39))
    trace.line(to: NSPoint(x: 43, y: 15))
    trace.stroke()
    NSColor(srgbRed: 238 / 255, green: 238 / 255, blue: 238 / 255, alpha: 1).setFill()
    for (x, y) in [(22, 49), (22, 15), (43, 15)] {
        NSBezierPath(ovalIn: NSRect(x: x - 5, y: y - 5, width: 10, height: 10)).fill()
    }
    NSGraphicsContext.restoreGraphicsState()
    try bitmap.representation(using: .png, properties: [:])!.write(to: output.appendingPathComponent(name))
}
