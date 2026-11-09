// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "TaskTraceDesktop",
    platforms: [.macOS(.v14)],
    products: [.executable(name: "TaskTraceDesktop", targets: ["TaskTraceDesktop"])],
    targets: [
        .executableTarget(name: "TaskTraceDesktop"),
        .testTarget(name: "TaskTraceDesktopTests", dependencies: ["TaskTraceDesktop"]),
    ]
)
