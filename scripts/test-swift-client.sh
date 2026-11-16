#!/bin/sh
# Run the repository's actual client test methods without requiring XCTest in
# Command Line Tools. The standard XCTest source remains usable by Xcode/SwiftPM.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
TASK_TRACE_SWIFT_TEST_DIR=$(mktemp -d "${TMPDIR:-/tmp}/tasktrace-swift-client.XXXXXX")
trap 'rm -rf "$TASK_TRACE_SWIFT_TEST_DIR"' EXIT HUP INT TERM
# One suite: <test class> <harness output> <swift sources…>. Each suite only compiles what it tests.
suite() {
NAME=$1 OUTPUT=$2
shift 2
python3 - "$ROOT" "$OUTPUT" "$NAME" <<'PY'
from pathlib import Path
import re
import sys

root, output, suite = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
source = (root / 'desktop/Tests/TaskTraceDesktopTests' / (suite + '.swift')).read_text()
source = source.replace('import XCTest\n', '').replace('@testable import TaskTraceDesktop\n', '')
shim = r'''
import Foundation
class XCTestCase { func setUp() {}; func tearDown() {} }
struct TestUnwrapError: Error {}
func XCTFail(_ message: String = "", file: StaticString = #file, line: UInt = #line) {
    fatalError("TEST FAILURE: \(message)", file: file, line: line)
}
func XCTAssertTrue(_ value: @autoclosure () -> Bool, _ message: String = "", file: StaticString = #file, line: UInt = #line) {
    if !value() { XCTFail(message, file: file, line: line) }
}
func XCTAssertFalse(_ value: @autoclosure () -> Bool, _ message: String = "", file: StaticString = #file, line: UInt = #line) {
    if value() { XCTFail(message, file: file, line: line) }
}
func XCTAssertEqual<T: Equatable>(_ first: @autoclosure () -> T, _ second: @autoclosure () -> T, _ message: String = "", file: StaticString = #file, line: UInt = #line) {
    let lhs = first(), rhs = second()
    if lhs != rhs { XCTFail("\(lhs) != \(rhs) \(message)", file: file, line: line) }
}
func XCTAssertNil(_ value: @autoclosure () -> Any?, _ message: String = "", file: StaticString = #file, line: UInt = #line) {
    if value() != nil { XCTFail(message, file: file, line: line) }
}
func XCTAssertNotNil(_ value: @autoclosure () -> Any?, _ message: String = "", file: StaticString = #file, line: UInt = #line) {
    if value() == nil { XCTFail(message, file: file, line: line) }
}
func XCTUnwrap<T>(_ value: T?, _ message: String = "", file: StaticString = #file, line: UInt = #line) throws -> T {
    guard let value else { throw TestUnwrapError() }
    return value
}
'''
tests = re.findall(r'^    func (test\w+)\(\)\s*(async\s*)?(throws\s*)?\{', source, re.M)
if not tests:
    raise SystemExit('No test methods found in ' + suite)
runner = ['@main struct ClientTestRunner {', '@MainActor static func main() async throws {']
for name, asynchronous, throwing in tests:
    modifiers = ('try ' if throwing else '') + ('await ' if asynchronous else '')
    runner += ['do {', f'let test = {suite}()', 'test.setUp()',
               'defer { test.tearDown() }', f'{modifiers}test.{name}()', f'print("PASS {name}")', '}']
runner += [f'print("Passed {len(tests)} {suite} tests.")', '}', '}']
output.write_text(shim + '\n' + source + '\n' + '\n'.join(runner))
PY
xcrun swiftc -parse-as-library -swift-version 5 -target "$(uname -m)-apple-macos14.0" \
  -sdk "$TASK_TRACE_SWIFT_SDK" "$@" "$OUTPUT" -o "$OUTPUT.bin"
"$OUTPUT.bin"
}
TASK_TRACE_SWIFT_SDK=${TASK_TRACE_SWIFT_SDK:-/Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk}
SOURCES="$ROOT/desktop/Sources/TaskTraceDesktop"
suite CompanionClientTests "$TASK_TRACE_SWIFT_TEST_DIR/Client.swift" "$SOURCES/CompanionModel.swift" "$SOURCES/Localization.swift"
# EdgeDock drives the app's window class; its geometry needs only a stand-in.
printf 'import AppKit\nfinal class TracePanel: NSPanel { var keepsFrame = false }\n' > "$TASK_TRACE_SWIFT_TEST_DIR/Panel.swift"
suite EdgeDockTests "$TASK_TRACE_SWIFT_TEST_DIR/Dock.swift" "$SOURCES/EdgeDock.swift" "$TASK_TRACE_SWIFT_TEST_DIR/Panel.swift"
