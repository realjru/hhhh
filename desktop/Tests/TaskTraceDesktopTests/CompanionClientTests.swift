import Foundation
import XCTest
@testable import TaskTraceDesktop

private final class MockCompanionURLProtocol: URLProtocol {
    struct Reply {
        let status: Int
        let data: Data
        var delay: TimeInterval = 0
    }

    private static let handlerLock = NSLock()
    private static var handler: ((URLRequest) throws -> Reply)?
    private let cancellationLock = NSLock()
    private var cancelled = false

    static func setHandler(_ value: @escaping (URLRequest) throws -> Reply) {
        handlerLock.lock()
        handler = value
        handlerLock.unlock()
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        Self.handlerLock.lock()
        let handle = Self.handler
        Self.handlerLock.unlock()
        do {
            let reply = try XCTUnwrap(handle)(request)
            let deliver = { [self] in
                cancellationLock.lock()
                let shouldDeliver = !cancelled
                cancellationLock.unlock()
                guard shouldDeliver else { return }
                let response = HTTPURLResponse(url: request.url!, statusCode: reply.status,
                                               httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"])!
                client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
                client?.urlProtocol(self, didLoad: reply.data)
                client?.urlProtocolDidFinishLoading(self)
            }
            if reply.delay > 0 {
                DispatchQueue.global().asyncAfter(deadline: .now() + reply.delay, execute: deliver)
            } else { deliver() }
        } catch { client?.urlProtocol(self, didFailWithError: error) }
    }

    override func stopLoading() {
        cancellationLock.lock()
        cancelled = true
        cancellationLock.unlock()
    }
}

final class CompanionClientTests: XCTestCase {
    private var session: URLSession!
    private var client: CompanionClient!

    override func setUp() {
        super.setUp()
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [MockCompanionURLProtocol.self]
        session = URLSession(configuration: configuration)
        client = CompanionClient(session: session)
    }

    override func tearDown() {
        session.invalidateAndCancel()
        session = nil
        client = nil
        super.tearDown()
    }

    private func json(_ value: Any) -> Data { try! JSONSerialization.data(withJSONObject: value) }

    private func task(_ id: String = "task_test", revision: Int = 4) -> [String: Any] {
        [
            "id": id, "title": "测试任务", "title_source": "user", "tag": "讨论决策中",
            "summary": "测试背景", "status": "等待选择方案", "notes": "个人便签",
            "topic_suggestion": ["title": "新主题", "reason": "目标变化"], "revision": revision,
            "created_at": "2026-10-19T01:02:03.123456+00:00", "updated_at": "2026-10-19T01:02:04Z",
            "unread_count": 1, "runtime_state": "awaiting_user", "summary_state": "done",
            "summary_error": NSNull(), "last_event_at": NSNull(), "thread_id": NSNull(),
            "nodes": [["id": "node_test", "summary": "进展", "kind": "progress", "pinned": false,
                       "created_at": "2026-10-19T01:02:03Z", "sources": [[
                        "id": "source_test", "event_key": "event_test", "chat_id": NSNull(),
                        "turn_id": "actual-turn", "url": NSNull(), "excerpt": "原始来源",
                        "read": false, "created_at": "2026-10-19T01:02:03Z"]]]],
        ]
    }

    private func state() -> [String: Any] {
        var summary = task()
        summary.removeValue(forKey: "nodes")
        summary.removeValue(forKey: "notes")
        summary.removeValue(forKey: "topic_suggestion")
        summary["node_count"] = 1
        return ["tasks": [summary], "revision": "state-revision", "capture": [
            "enabled": true, "scope": "all", "roots": [], "configured": true, "trust": "trusted",
            "received_count": 8, "pending_count": 0, "hook_count": 10, "spool_count": 0,
            "last_event_at": NSNull(), "error": NSNull(), "diagnostics": [],
        ], "ai": ["enabled": true, "available": true, "running": 0, "pending": 0, "error": NSNull()]]
    }

    private func toolReply(_ task: [String: Any]) -> Data {
        json(["structuredContent": ["task": task], "isError": false, "content": [["type": "text", "text": "task result"]]])
    }

    private func requestJSON(_ request: URLRequest) throws -> [String: Any] {
        let body: Data
        if let data = request.httpBody { body = data }
        else if let stream = request.httpBodyStream {
            stream.open()
            defer { stream.close() }
            var data = Data()
            var bytes = [UInt8](repeating: 0, count: 4096)
            while stream.hasBytesAvailable {
                let count = stream.read(&bytes, maxLength: bytes.count)
                if count <= 0 { break }
                data.append(contentsOf: bytes.prefix(count))
            }
            body = data
        } else { throw CompanionClientError.invalidRequest("Missing test request body") }
        return try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: Any])
    }

    func testDecodesActualSnakeCaseShapesAndNullableSourceIdentity() throws {
        let decoded = try JSONDecoder().decode(CompanionState.self, from: json(state()))
        XCTAssertEqual(decoded.tasks.first?.titleSource, "user")
        XCTAssertEqual(decoded.tasks.first?.nodeCount, 1)
        XCTAssertNil(decoded.tasks.first?.threadID)
        XCTAssertEqual(decoded.tasks.first?.pinned, false)
        XCTAssertNil(decoded.tasks.first?.harness)
        XCTAssertNil(decoded.tasks.first?.sessionID)
        XCTAssertEqual(decoded.capture.receivedCount, 8)
        XCTAssertNil(decoded.capture.lastEventAt)
        let full = try JSONDecoder().decode(TraceTask.self, from: json(task()))
        XCTAssertEqual(full.topicSuggestion?.reason, "目标变化")
        XCTAssertNil(full.nodes.first?.sources.first?.chatID)
        XCTAssertEqual(full.nodes.first?.sources.first?.turnID, "actual-turn")
        XCTAssertEqual(full.nodes.first?.unreadCount, 1)
        XCTAssertEqual(full.createdAt, "2026-10-19T01:02:03.123456+00:00")
        XCTAssertFalse(full.pinned)
        XCTAssertTrue(full.decisions.isEmpty)
        XCTAssertTrue(full.workItems.isEmpty)
        XCTAssertNil(full.harness)
        XCTAssertNil(full.sessionID)
    }

    func testFetchTaskDecodesV2DecisionsWorkItemsAndEvidenceIdentities() async throws {
        var value = task()
        let sourceEvidence: [String: Any] = [
            "id": "source:source_test", "quote": "采用本地记录", "text": "用户明确采用本地记录。",
            "kind": "source", "source_id": "source_test", "event_id": NSNull(),
            "created_at": "2026-10-24T01:00:00Z",
        ]
        let toolEvidence: [String: Any] = [
            "id": "event:hook_test", "quote": "离线测试通过", "text": "工具结果：离线测试通过。",
            "kind": "event", "event_id": "hook_test", "source_id": NSNull(), "created_at": NSNull(),
        ]
        let old: [String: Any] = [
            "id": "decision_old", "statement": "采用远程记录", "rationale": "最初需要共享",
            "alternatives": [], "evidence": [sourceEvidence], "supersedes": [],
            "superseded_by": "decision_local", "status": "superseded",
            "created_at": "2026-10-23T01:00:00Z", "updated_at": "2026-10-24T01:00:00Z",
        ]
        let current: [String: Any] = [
            "id": "decision_local", "statement": "采用本地记录", "rationale": "需要离线访问",
            "alternatives": [["option": "远程服务", "reason": "离线不可用"]],
            "evidence": [sourceEvidence], "supersedes": ["decision_old"],
            "superseded_by": NSNull(), "status": "accepted",
            "created_at": "2026-10-24T01:00:00Z", "updated_at": "2026-10-24T01:00:00Z",
        ]
        value["decisions"] = [old, current]
        value["work_items"] = [[
            "id": "work_offline", "text": "验证离线记录", "state": "done", "evidence": [toolEvidence],
            "reopen_reason": "", "created_at": "2026-10-24T01:00:00Z", "updated_at": "2026-10-24T01:02:00Z",
        ]]
        let response = toolReply(value)
        MockCompanionURLProtocol.setHandler { [self] request in
            let body = try requestJSON(request)
            XCTAssertEqual(body["name"] as? String, "task_get")
            return .init(status: 200, data: response)
        }
        let result = try await client.fetchTask(id: "task_test")
        XCTAssertEqual(result.decisions.count, 2)
        XCTAssertEqual(result.decisions[0].supersededBy, "decision_local")
        XCTAssertEqual(result.decisions[0].status, "superseded")
        XCTAssertEqual(result.decisions[1].supersedes, ["decision_old"])
        XCTAssertNil(result.decisions[1].supersededBy)
        XCTAssertEqual(result.decisions[1].alternatives.first?.reason, "离线不可用")
        XCTAssertEqual(result.decisions[1].evidence.first?.sourceID, "source_test")
        XCTAssertNil(result.decisions[1].evidence.first?.eventID)
        XCTAssertEqual(result.workItems.first?.state, "done")
        XCTAssertEqual(result.workItems.first?.reopenReason, "")
        XCTAssertEqual(result.workItems.first?.evidence.first?.eventID, "hook_test")
        XCTAssertNil(result.workItems.first?.evidence.first?.sourceID)
        XCTAssertNil(result.workItems.first?.evidence.first?.createdAt)
        XCTAssertEqual(result.nodes.first?.sources.first?.read, false)
    }

    func testAISettingsDefaultsDecodeOldPayloadAndEncodeExactModeKeys() throws {
        let legacy = try JSONDecoder().decode(AISettings.self, from: json(["enabled": false]))
        XCTAssertFalse(legacy.enabled)
        XCTAssertEqual(legacy.titleMode, "ai")
        XCTAssertEqual(legacy.summaryMode, "harness")
        let oldState = try JSONDecoder().decode(CompanionState.self, from: json(state()))
        XCTAssertEqual(oldState.ai.settings, AISettings(enabled: true))
        var stateValue = state()
        stateValue["ai"] = ["enabled": true, "available": true, "running": 0, "pending": 0,
                            "error": NSNull(), "title_mode": "session", "summary_mode": "background"]
        let fresh = try JSONDecoder().decode(CompanionState.self, from: json(stateValue))
        XCTAssertEqual(fresh.ai.settings, AISettings(enabled: true, titleMode: "session", summaryMode: "background"))
        let encoded = try JSONEncoder().encode(fresh.ai.settings)
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: encoded) as? [String: Any])
        XCTAssertEqual(Set(object.keys), ["enabled", "title_mode", "summary_mode", "background_runner", "scope", "language"])
        XCTAssertEqual(object["title_mode"] as? String, "session")
        XCTAssertEqual(object["summary_mode"] as? String, "background")
    }

    func testUpdateSettingsPostsTitleAndSummaryModesAndReturnsThem() async throws {
        let capture = CaptureSettings(enabled: true, scope: "projects", roots: ["/work/project"])
        let ai = AISettings(enabled: false, titleMode: "session", summaryMode: "background")
        let response = try JSONEncoder().encode(CompanionSettings(capture: capture, ai: ai))
        MockCompanionURLProtocol.setHandler { [self] request in
            XCTAssertEqual(request.url?.path, "/api/settings")
            XCTAssertEqual(request.httpMethod, "POST")
            XCTAssertEqual(request.value(forHTTPHeaderField: "Origin"), "http://127.0.0.1:62679")
            let body = try requestJSON(request)
            XCTAssertEqual(Set(body.keys), ["capture", "ai"])
            let postedAI = try XCTUnwrap(body["ai"] as? [String: Any])
            // The whole AI section is posted, so language and scope are never dropped.
            XCTAssertEqual(Set(postedAI.keys), ["enabled", "title_mode", "summary_mode", "background_runner", "scope", "language"])
            XCTAssertEqual(postedAI["enabled"] as? Bool, false)
            XCTAssertEqual(postedAI["title_mode"] as? String, "session")
            XCTAssertEqual(postedAI["summary_mode"] as? String, "background")
            let postedCapture = try XCTUnwrap(body["capture"] as? [String: Any])
            XCTAssertEqual(postedCapture["roots"] as? [String], ["/work/project"])
            return .init(status: 200, data: response)
        }
        let result = try await client.updateSettings(capture: capture, ai: ai)
        XCTAssertEqual(result.ai, ai)
        XCTAssertEqual(result.capture, capture)
    }

    func testDecodesTaskPinAndHarnessSessionIdentityWithoutInventingThreadID() throws {
        var value = task()
        value["pinned"] = true
        value["harness"] = "claude-code"
        value["session_id"] = "source-session"
        let full = try JSONDecoder().decode(TraceTask.self, from: json(value))
        XCTAssertTrue(full.pinned)
        XCTAssertEqual(full.harness, "claude-code")
        XCTAssertEqual(full.sessionID, "source-session")
        XCTAssertNil(full.threadID)
        value["node_count"] = 1
        let summary = try JSONDecoder().decode(TaskSummary.self, from: json(value))
        XCTAssertTrue(summary.pinned)
        XCTAssertEqual(summary.harness, full.harness)
        XCTAssertEqual(summary.sessionID, full.sessionID)
        XCTAssertNil(summary.threadID)
    }

    func testTaskPinUsesSeparateToolAndReturnsFullTaskWithoutChangingNodePin() async throws {
        var value = task()
        value["pinned"] = true
        let response = toolReply(value)
        MockCompanionURLProtocol.setHandler { [self] request in
            XCTAssertEqual(request.url?.path, "/api/call")
            XCTAssertEqual(request.value(forHTTPHeaderField: "Origin"), "http://127.0.0.1:62679")
            let body = try requestJSON(request)
            XCTAssertEqual(body["name"] as? String, "task_pin")
            let arguments = try XCTUnwrap(body["arguments"] as? [String: Any])
            XCTAssertEqual(Set(arguments.keys), ["task_id", "pinned"])
            XCTAssertEqual(arguments["task_id"] as? String, "task_test")
            XCTAssertEqual(arguments["pinned"] as? Bool, true)
            return .init(status: 200, data: response)
        }
        let result = try await client.pinTask(taskID: "task_test", pinned: true)
        XCTAssertTrue(result.pinned)
        XCTAssertEqual(result.nodes.first?.pinned, false)
        XCTAssertEqual(result.nodes.first?.sources.first?.read, false)
    }

    func testFetchStateUsesLocalGetAndReturnsTaskMetadata() async throws {
        let response = json(state())
        MockCompanionURLProtocol.setHandler { request in
            XCTAssertEqual(request.url?.absoluteString, "http://127.0.0.1:62679/api/state")
            XCTAssertEqual(request.httpMethod, "GET")
            XCTAssertNil(request.httpBody)
            return .init(status: 200, data: response)
        }
        let result = try await client.fetchState()
        XCTAssertEqual(result.tasks.first?.id, "task_test")
    }

    func testTaskPostSetsExactOriginAndJSONBodyWithoutMarkingRead() async throws {
        let response = toolReply(task())
        MockCompanionURLProtocol.setHandler { [self] request in
            XCTAssertEqual(request.url?.path, "/api/call")
            XCTAssertEqual(request.httpMethod, "POST")
            XCTAssertEqual(request.value(forHTTPHeaderField: "Origin"), "http://127.0.0.1:62679")
            XCTAssertEqual(request.value(forHTTPHeaderField: "Content-Type"), "application/json")
            let body = try requestJSON(request)
            XCTAssertEqual(body["name"] as? String, "task_get")
            XCTAssertEqual((body["arguments"] as? [String: String])?["task_id"], "task_test")
            return .init(status: 200, data: response)
        }
        let result = try await client.fetchTask(id: "task_test")
        XCTAssertEqual(result.nodes.first?.sources.first?.read, false)
    }

    func testHTTPErrorAndToolErrorAreDistinctAndReadable() async {
        MockCompanionURLProtocol.setHandler { _ in .init(status: 403, data: Data(#"{"error":"Same-origin requests only"}"#.utf8)) }
        do { _ = try await client.fetchState(); XCTFail("Expected HTTP error") }
        catch { XCTAssertEqual(error as? CompanionClientError, .http(status: 403, message: "Same-origin requests only")) }
        MockCompanionURLProtocol.setHandler { _ in
            .init(status: 200, data: Data(#"{"isError":true,"content":[{"type":"text","text":"Node not found in this task."}]}"#.utf8))
        }
        do { _ = try await client.pinNode(taskID: "task_test", nodeID: "missing", pinned: true); XCTFail("Expected tool error") }
        catch { XCTAssertEqual(error as? CompanionClientError, .tool("Node not found in this task.")) }
    }

    func testInvalidPayloadAndRemoteBaseURLAreRejected() async {
        MockCompanionURLProtocol.setHandler { _ in .init(status: 200, data: Data("not json".utf8)) }
        do { _ = try await client.fetchState(); XCTFail("Expected decoding error") }
        catch { XCTAssertEqual(error as? CompanionClientError, .invalidPayload) }
        MockCompanionURLProtocol.setHandler { _ in XCTFail("Remote request must not be sent"); throw URLError(.badURL) }
        let remote = CompanionClient(baseURL: URL(string: "https://example.com:62679")!, session: session)
        do { _ = try await remote.fetchState(); XCTFail("Expected local-only validation") }
        catch { XCTAssertEqual(error as? CompanionClientError, .invalidBaseURL) }
    }

    func testSettingsToggleChangesOnlyRequestedSectionAndSummaryUsesRealEndpoint() async throws {
        let settings = json(["capture": ["enabled": false, "scope": "projects", "roots": ["/work/project"]], "ai": ["enabled": true]])
        MockCompanionURLProtocol.setHandler { [self] request in
            XCTAssertEqual(request.url?.path, "/api/settings")
            let body = try requestJSON(request)
            XCTAssertEqual(Set(body.keys), ["capture"])
            XCTAssertEqual(body["capture"] as? [String: Bool], ["enabled": false])
            return .init(status: 200, data: settings)
        }
        let result = try await client.setCaptureEnabled(false)
        XCTAssertEqual(result.capture.roots, ["/work/project"])
        XCTAssertTrue(result.ai.enabled)
        MockCompanionURLProtocol.setHandler { [self] request in
            XCTAssertEqual(request.url?.path, "/api/summarize")
            let body = try requestJSON(request)
            XCTAssertEqual(body["task_id"] as? String, "task_test")
            XCTAssertEqual(request.value(forHTTPHeaderField: "Origin"), "http://127.0.0.1:62679")
            return .init(status: 200, data: Data(#"{"queued":true}"#.utf8))
        }
        let queued = try await client.summarize(taskID: "task_test")
        XCTAssertTrue(queued)
    }

    @MainActor
    func testModelKeepsLoadedTaskWhenOfflineAndReconnectsWithoutAutomaticRead() async throws {
        let suite = "TaskTraceTests." + UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set(["task_test"], forKey: "tasktrace.openTaskIDs")
        // A language is already chosen, so no first-launch settings save races the refresh.
        var stateValue = state()
        var aiValue = try XCTUnwrap(stateValue["ai"] as? [String: Any])
        aiValue["language"] = "zh"
        stateValue["ai"] = aiValue
        let stateResponse = json(stateValue)
        let taskResponse = toolReply(task())
        MockCompanionURLProtocol.setHandler { [self] request in
            if request.url?.path == "/api/state" { return .init(status: 200, data: stateResponse) }
            let body = try requestJSON(request)
            XCTAssertEqual(body["name"] as? String, "task_get")
            return .init(status: 200, data: taskResponse)
        }
        let model = CompanionModel(client: client, defaults: defaults)
        await model.refresh()
        XCTAssertTrue(model.isConnected)
        XCTAssertEqual(model.details["task_test"]?.id, "task_test")
        XCTAssertEqual(model.details["task_test"]?.nodes.first?.sources.first?.read, false)
        MockCompanionURLProtocol.setHandler { _ in throw URLError(.cannotConnectToHost) }
        await model.refresh()
        XCTAssertFalse(model.isConnected)
        XCTAssertNotNil(model.errorMessage)
        XCTAssertEqual(model.details["task_test"]?.notes, "个人便签")
        XCTAssertEqual(model.tasks.count, 1)
        MockCompanionURLProtocol.setHandler { request in .init(status: 200, data: request.url?.path == "/api/state" ? stateResponse : taskResponse) }
        await model.refresh()
        XCTAssertTrue(model.isConnected)
        XCTAssertNil(model.errorMessage)
        let reopened = CompanionModel(client: client, defaults: defaults)
        XCTAssertTrue(reopened.isOpen("task_test"))
    }

    @MainActor
    func testSlowEarlierOpenCannotOverwriteALaterOne() async throws {
        let suite = "TaskTraceTests." + UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let first = toolReply(task("task_first"))
        let second = toolReply(task("task_second"))
        MockCompanionURLProtocol.setHandler { [self] request in
            let id = (try requestJSON(request)["arguments"] as? [String: String])?["task_id"]
            return .init(status: 200, data: id == "task_first" ? first : second, delay: id == "task_first" ? 0.12 : 0)
        }
        let model = CompanionModel(client: client, defaults: defaults)
        let oldRequest = Task { await model.selectTask("task_first") }
        try await Task.sleep(nanoseconds: 20_000_000)
        await model.selectTask("task_second")
        await oldRequest.value
        // Several cards can be open; the slow, older reply must not land over the newer one.
        XCTAssertTrue(model.isOpen("task_first") && model.isOpen("task_second"))
        XCTAssertEqual(model.details["task_second"]?.id, "task_second")
        XCTAssertEqual(Set(defaults.stringArray(forKey: "tasktrace.openTaskIDs") ?? []), ["task_first", "task_second"])
        XCTAssertFalse(model.isLoading)
    }
}
