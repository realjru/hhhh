import AppKit
import Combine
import Foundation

// Dates remain ISO-8601 strings at this boundary, matching the Python service.
// Views can format them without making successful synchronization depend on a
// particular fractional-second format.
struct TopicSuggestion: Codable, Equatable, Sendable {
    let title: String
    let reason: String
}

struct TraceSource: Codable, Identifiable, Equatable, Sendable {
    let id: String
    let eventKey: String
    let chatID: String?
    let turnID: String?
    let url: String?
    let excerpt: String
    let read: Bool
    let createdAt: String

    enum CodingKeys: String, CodingKey {
        case id, url, excerpt, read
        case eventKey = "event_key", chatID = "chat_id", turnID = "turn_id", createdAt = "created_at"
    }
}

struct FoldedItem: Codable, Equatable, Sendable {
    let summary: String
    let createdAt: String?
    enum CodingKeys: String, CodingKey { case summary; case createdAt = "created_at" }
}

struct TraceNode: Codable, Identifiable, Equatable, Sendable {
    let id: String
    let summary: String
    let kind: String
    let pinned: Bool
    let sources: [TraceSource]
    let createdAt: String
    let summarySource: String?
    let importance: String
    let summarizedAt: String?
    let folded: [FoldedItem]
    let phaseID: String?

    var unreadCount: Int { sources.filter { !$0.read }.count }
    /// Captured but not yet described by an AI checkpoint.
    var isPending: Bool { summarizedAt == nil && (summarySource ?? "capture") == "capture" }

    enum CodingKeys: String, CodingKey {
        case id, summary, kind, pinned, sources, importance, folded
        case createdAt = "created_at", summarySource = "summary_source", summarizedAt = "summarized_at"
        case phaseID = "phase_id"
    }

    init(from decoder: Decoder) throws {
        let v = try decoder.container(keyedBy: CodingKeys.self)
        id = try v.decode(String.self, forKey: .id)
        summary = try v.decode(String.self, forKey: .summary)
        kind = try v.decode(String.self, forKey: .kind)
        pinned = try v.decodeIfPresent(Bool.self, forKey: .pinned) ?? false
        sources = try v.decodeIfPresent([TraceSource].self, forKey: .sources) ?? []
        createdAt = try v.decode(String.self, forKey: .createdAt)
        summarySource = try v.decodeIfPresent(String.self, forKey: .summarySource)
        importance = try v.decodeIfPresent(String.self, forKey: .importance) ?? "normal"
        summarizedAt = try v.decodeIfPresent(String.self, forKey: .summarizedAt)
        folded = try v.decodeIfPresent([FoldedItem].self, forKey: .folded) ?? []
        phaseID = try v.decodeIfPresent(String.self, forKey: .phaseID)
    }
}

struct TraceEvidence: Codable, Identifiable, Equatable, Sendable {
    let id: String
    let quote: String
    let text: String
    let kind: String
    let sourceID: String?
    let eventID: String?
    let createdAt: String?
    enum CodingKeys: String, CodingKey {
        case id, quote, text, kind
        case sourceID = "source_id", eventID = "event_id", createdAt = "created_at"
    }
    init(from decoder: Decoder) throws {
        let v = try decoder.container(keyedBy: CodingKeys.self)
        id = try v.decode(String.self, forKey: .id)
        quote = try v.decodeIfPresent(String.self, forKey: .quote) ?? ""
        text = try v.decodeIfPresent(String.self, forKey: .text) ?? ""
        kind = try v.decodeIfPresent(String.self, forKey: .kind) ?? "source"
        sourceID = try v.decodeIfPresent(String.self, forKey: .sourceID)
        eventID = try v.decodeIfPresent(String.self, forKey: .eventID)
        createdAt = try v.decodeIfPresent(String.self, forKey: .createdAt)
    }
}

struct DecisionAlternative: Codable, Equatable, Sendable {
    let option: String
    let reason: String
}

struct TraceDecision: Codable, Identifiable, Equatable, Sendable {
    let id: String
    let statement: String
    let rationale: String
    let alternatives: [DecisionAlternative]
    let evidence: [TraceEvidence]
    let supersedes: [String]
    let supersededBy: String?
    let position: Int?
    let status: String
    let createdAt: String
    let updatedAt: String
    let basis: String
    let nodeID: String?
    let refines: [String]
    let revokedReason: String
    /// "product" (what is built) or "practice" (a working agreement: how to test, which tools).
    let category: String
    /// Folded into a same-topic decision (not a changed mind): listed under it, not in the path.
    let merged: Bool
    enum CodingKeys: String, CodingKey {
        case id, statement, rationale, alternatives, evidence, supersedes, position, status, basis, refines, category, merged
        case supersededBy = "superseded_by", createdAt = "created_at", updatedAt = "updated_at"
        case nodeID = "node_id", revokedReason = "revoked_reason"
    }
    init(from decoder: Decoder) throws {
        let v = try decoder.container(keyedBy: CodingKeys.self)
        id = try v.decode(String.self, forKey: .id)
        statement = try v.decode(String.self, forKey: .statement)
        rationale = try v.decodeIfPresent(String.self, forKey: .rationale) ?? ""
        alternatives = try v.decodeIfPresent([DecisionAlternative].self, forKey: .alternatives) ?? []
        evidence = try v.decodeIfPresent([TraceEvidence].self, forKey: .evidence) ?? []
        supersedes = try v.decodeIfPresent([String].self, forKey: .supersedes) ?? []
        supersededBy = try v.decodeIfPresent(String.self, forKey: .supersededBy)
        position = try v.decodeIfPresent(Int.self, forKey: .position)
        status = try v.decodeIfPresent(String.self, forKey: .status) ?? "accepted"
        createdAt = try v.decode(String.self, forKey: .createdAt)
        updatedAt = try v.decodeIfPresent(String.self, forKey: .updatedAt) ?? createdAt
        basis = try v.decodeIfPresent(String.self, forKey: .basis) ?? ""
        nodeID = try v.decodeIfPresent(String.self, forKey: .nodeID)
        refines = try v.decodeIfPresent([String].self, forKey: .refines) ?? []
        revokedReason = try v.decodeIfPresent(String.self, forKey: .revokedReason) ?? ""
        category = try v.decodeIfPresent(String.self, forKey: .category) ?? "product"
        merged = try v.decodeIfPresent(Bool.self, forKey: .merged) ?? false
    }
}

/// One of the task's major periods of work, as the session AI names it; the last one is current.
/// A change of direction ("pivot") sits between two stages and covers no turns.
struct TraceStage: Codable, Identifiable, Equatable, Sendable {
    let title: String
    let startedAt: String?
    let kind: String?
    let fixed: Bool?
    var id: String { title }
    var isPivot: Bool { kind == "pivot" }
    var isFixed: Bool { fixed == true }
    enum CodingKeys: String, CodingKey { case title, kind, fixed, startedAt = "started_at" }
}

/// A finished sub-goal: its steps collapse into one line in the path.
struct TracePhase: Codable, Identifiable, Equatable, Sendable {
    let id: String
    let title: String
    let state: String
    let summarySource: String?
    enum CodingKeys: String, CodingKey { case id, title, state; case summarySource = "summary_source" }
}

struct TraceWorkItem: Codable, Identifiable, Equatable, Sendable {
    let id: String
    let text: String
    let state: String
    let evidence: [TraceEvidence]
    let reopenReason: String
    let createdAt: String
    let updatedAt: String
    let basis: String
    let note: String
    enum CodingKeys: String, CodingKey {
        case id, text, state, evidence, basis, note
        case reopenReason = "reopen_reason", createdAt = "created_at", updatedAt = "updated_at"
    }
    init(from decoder: Decoder) throws {
        let v = try decoder.container(keyedBy: CodingKeys.self)
        id = try v.decode(String.self, forKey: .id)
        text = try v.decode(String.self, forKey: .text)
        state = try v.decode(String.self, forKey: .state)
        evidence = try v.decodeIfPresent([TraceEvidence].self, forKey: .evidence) ?? []
        reopenReason = try v.decodeIfPresent(String.self, forKey: .reopenReason) ?? ""
        createdAt = try v.decode(String.self, forKey: .createdAt)
        updatedAt = try v.decodeIfPresent(String.self, forKey: .updatedAt) ?? createdAt
        basis = try v.decodeIfPresent(String.self, forKey: .basis) ?? ""
        note = try v.decodeIfPresent(String.self, forKey: .note) ?? ""
    }
}

/// Where "open the original session" can actually go (session granularity).
struct JumpTarget: Codable, Equatable, Sendable {
    let label: String
    let granularity: String
    let url: String?
    let command: String?
}

struct HarnessCapability: Codable, Identifiable, Equatable, Sendable {
    let id: String
    let label: String
    let detected: Bool
    let history: String
    let historyFiles: Int
    let liveHooks: String
    let sessionAI: Bool
    let jump: String
    let verified: String
    let sessions: Int
    let visibleSessions: Int
    let hooksSupported: Bool
    let configPath: String?
    /// When a hook last delivered an event: proof that the hooks are really running.
    let lastHookAt: String?
    /// Why the tool will not run the hooks (a setting or a missing approval), and what was checked.
    let gateReason: String
    let gateChecked: String
    enum CodingKeys: String, CodingKey {
        case id, label, detected, history, jump, verified, sessions
        case historyFiles = "history_files", liveHooks = "live_hooks", sessionAI = "session_ai"
        case visibleSessions = "visible_sessions", hooksSupported = "hooks_supported", configPath = "config_path"
        case lastHookAt = "last_hook_at", gateReason = "gate_reason", gateChecked = "gate_checked"
    }
    /// The switch in Settings: on once our hooks are in the tool's config, whatever the host's review state.
    var hooksOn: Bool { ["installed", "outdated", "untrusted", "modified", "mixed", "disabled", "manual"].contains(liveHooks) }
    init(from decoder: Decoder) throws {
        let v = try decoder.container(keyedBy: CodingKeys.self)
        id = try v.decode(String.self, forKey: .id)
        label = try v.decode(String.self, forKey: .label)
        detected = try v.decodeIfPresent(Bool.self, forKey: .detected) ?? false
        history = try v.decodeIfPresent(String.self, forKey: .history) ?? "unsupported"
        historyFiles = try v.decodeIfPresent(Int.self, forKey: .historyFiles) ?? 0
        liveHooks = try v.decodeIfPresent(String.self, forKey: .liveHooks) ?? "unknown"
        sessionAI = try v.decodeIfPresent(Bool.self, forKey: .sessionAI) ?? false
        jump = try v.decodeIfPresent(String.self, forKey: .jump) ?? "none"
        verified = try v.decodeIfPresent(String.self, forKey: .verified) ?? ""
        sessions = try v.decodeIfPresent(Int.self, forKey: .sessions) ?? 0
        visibleSessions = try v.decodeIfPresent(Int.self, forKey: .visibleSessions) ?? 0
        hooksSupported = try v.decodeIfPresent(Bool.self, forKey: .hooksSupported) ?? false
        configPath = try v.decodeIfPresent(String.self, forKey: .configPath)
        lastHookAt = try v.decodeIfPresent(String.self, forKey: .lastHookAt)
        gateReason = try v.decodeIfPresent(String.self, forKey: .gateReason) ?? ""
        gateChecked = try v.decodeIfPresent(String.self, forKey: .gateChecked) ?? ""
    }
}

struct TaskSummary: Codable, Identifiable, Equatable, Sendable {
    let id: String
    let title: String
    let titleSource: String
    let pinned: Bool
    let tag: String
    let summary: String
    let status: String
    let revision: Int
    let createdAt: String
    let updatedAt: String
    let unreadCount: Int
    let nodeCount: Int
    let runtimeState: String
    let summaryState: String
    let summaryError: String?
    let lastEventAt: String?
    let cwd: String?
    let threadID: String?
    let harness: String?
    let sessionID: String?
    let headline: String?
    let visibility: String
    let hidden: Bool
    let automated: Bool
    let titleDisplaySource: String
    let nextStep: String
    let openWorkCount: Int
    let jump: JumpTarget?
    let liveCapture: Bool
    let activeSubagents: Int
    /// "user" when the card's next step waits on the person.
    let nextOwner: String?

    enum CodingKeys: String, CodingKey {
        case id, title, pinned, tag, summary, status, revision, cwd, harness, headline, visibility, hidden, automated, jump
        case activeSubagents = "active_subagents", nextOwner = "next_owner"
        case titleSource = "title_source", createdAt = "created_at", updatedAt = "updated_at"
        case unreadCount = "unread_count", nodeCount = "node_count", runtimeState = "runtime_state"
        case summaryState = "summary_state", summaryError = "summary_error", lastEventAt = "last_event_at"
        case threadID = "thread_id", sessionID = "session_id", titleDisplaySource = "title_display_source"
        case nextStep = "next_step", openWorkCount = "open_work_count", liveCapture = "live_capture"
    }

    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        id = try values.decode(String.self, forKey: .id)
        title = try values.decode(String.self, forKey: .title)
        titleSource = try values.decode(String.self, forKey: .titleSource)
        pinned = try values.decodeIfPresent(Bool.self, forKey: .pinned) ?? false
        tag = try values.decode(String.self, forKey: .tag)
        summary = try values.decode(String.self, forKey: .summary)
        status = try values.decode(String.self, forKey: .status)
        revision = try values.decode(Int.self, forKey: .revision)
        createdAt = try values.decode(String.self, forKey: .createdAt)
        updatedAt = try values.decode(String.self, forKey: .updatedAt)
        unreadCount = try values.decode(Int.self, forKey: .unreadCount)
        nodeCount = try values.decode(Int.self, forKey: .nodeCount)
        runtimeState = try values.decodeIfPresent(String.self, forKey: .runtimeState) ?? "idle"
        summaryState = try values.decodeIfPresent(String.self, forKey: .summaryState) ?? "not_summarized"
        summaryError = try values.decodeIfPresent(String.self, forKey: .summaryError)
        lastEventAt = try values.decodeIfPresent(String.self, forKey: .lastEventAt)
        activeSubagents = try values.decodeIfPresent(Int.self, forKey: .activeSubagents) ?? 0
        nextOwner = try values.decodeIfPresent(String.self, forKey: .nextOwner)
        cwd = try values.decodeIfPresent(String.self, forKey: .cwd)
        threadID = try values.decodeIfPresent(String.self, forKey: .threadID)
        harness = try values.decodeIfPresent(String.self, forKey: .harness)
        sessionID = try values.decodeIfPresent(String.self, forKey: .sessionID)
        headline = try values.decodeIfPresent(String.self, forKey: .headline)
        visibility = try values.decodeIfPresent(String.self, forKey: .visibility) ?? "auto"
        hidden = try values.decodeIfPresent(Bool.self, forKey: .hidden) ?? false
        automated = try values.decodeIfPresent(Bool.self, forKey: .automated) ?? false
        titleDisplaySource = try values.decodeIfPresent(String.self, forKey: .titleDisplaySource) ?? titleSource
        nextStep = try values.decodeIfPresent(String.self, forKey: .nextStep) ?? ""
        openWorkCount = try values.decodeIfPresent(Int.self, forKey: .openWorkCount) ?? 0
        jump = try values.decodeIfPresent(JumpTarget.self, forKey: .jump)
        liveCapture = try values.decodeIfPresent(Bool.self, forKey: .liveCapture) ?? false
    }

    /// Most recent activity, used for ordering and relative times.
    var activityAt: String { lastEventAt ?? updatedAt }
}

struct TraceTask: Codable, Identifiable, Equatable, Sendable {
    let id: String
    let title: String
    let titleSource: String
    let pinned: Bool
    let tag: String
    let summary: String
    let status: String
    let notes: String
    let topicSuggestion: TopicSuggestion?
    let revision: Int
    let createdAt: String
    let updatedAt: String
    let unreadCount: Int
    let nodes: [TraceNode]
    let decisions: [TraceDecision]
    let workItems: [TraceWorkItem]
    let runtimeState: String
    let summaryState: String
    let summaryError: String?
    let lastEventAt: String?
    let cwd: String?
    let threadID: String?
    let harness: String?
    let sessionID: String?
    let visibility: String
    let hidden: Bool
    let lastSummaryAt: String?
    let nextStep: String
    let aiTitle: String?
    let titleDisplaySource: String
    let aiSuggestions: [String: String]
    let manualFields: [String]
    let jump: JumpTarget?
    let origin: String?
    let hostRecap: String?
    let sessionTitle: String?
    let summarizedAt: String?
    let liveCapture: Bool
    let firstRequest: String
    let phases: [TracePhase]
    let stages: [TraceStage]

    enum CodingKeys: String, CodingKey {
        case id, title, pinned, tag, summary, status, notes, revision, nodes, decisions, cwd, harness, visibility, hidden, jump, origin
        case firstRequest = "first_request", phases, stages
        case workItems = "work_items", lastSummaryAt = "last_summary_at", nextStep = "next_step", aiTitle = "ai_title"
        case titleDisplaySource = "title_display_source", aiSuggestions = "ai_suggestions", manualFields = "manual_fields"
        case hostRecap = "host_recap", sessionTitle = "session_title", summarizedAt = "summarized_at", liveCapture = "live_capture"
        case titleSource = "title_source", topicSuggestion = "topic_suggestion"
        case createdAt = "created_at", updatedAt = "updated_at", unreadCount = "unread_count"
        case runtimeState = "runtime_state", summaryState = "summary_state", summaryError = "summary_error"
        case lastEventAt = "last_event_at", threadID = "thread_id", sessionID = "session_id"
    }

    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        id = try values.decode(String.self, forKey: .id)
        title = try values.decode(String.self, forKey: .title)
        titleSource = try values.decode(String.self, forKey: .titleSource)
        pinned = try values.decodeIfPresent(Bool.self, forKey: .pinned) ?? false
        tag = try values.decode(String.self, forKey: .tag)
        summary = try values.decode(String.self, forKey: .summary)
        status = try values.decode(String.self, forKey: .status)
        notes = try values.decode(String.self, forKey: .notes)
        topicSuggestion = try values.decodeIfPresent(TopicSuggestion.self, forKey: .topicSuggestion)
        revision = try values.decode(Int.self, forKey: .revision)
        createdAt = try values.decode(String.self, forKey: .createdAt)
        updatedAt = try values.decode(String.self, forKey: .updatedAt)
        unreadCount = try values.decode(Int.self, forKey: .unreadCount)
        nodes = try values.decode([TraceNode].self, forKey: .nodes)
        decisions = try values.decodeIfPresent([TraceDecision].self, forKey: .decisions) ?? []
        workItems = try values.decodeIfPresent([TraceWorkItem].self, forKey: .workItems) ?? []
        runtimeState = try values.decodeIfPresent(String.self, forKey: .runtimeState) ?? "idle"
        summaryState = try values.decodeIfPresent(String.self, forKey: .summaryState) ?? "not_summarized"
        summaryError = try values.decodeIfPresent(String.self, forKey: .summaryError)
        lastEventAt = try values.decodeIfPresent(String.self, forKey: .lastEventAt)
        cwd = try values.decodeIfPresent(String.self, forKey: .cwd)
        threadID = try values.decodeIfPresent(String.self, forKey: .threadID)
        harness = try values.decodeIfPresent(String.self, forKey: .harness)
        sessionID = try values.decodeIfPresent(String.self, forKey: .sessionID)
        visibility = try values.decodeIfPresent(String.self, forKey: .visibility) ?? "auto"
        hidden = try values.decodeIfPresent(Bool.self, forKey: .hidden) ?? false
        lastSummaryAt = try values.decodeIfPresent(String.self, forKey: .lastSummaryAt)
        nextStep = try values.decodeIfPresent(String.self, forKey: .nextStep) ?? ""
        aiTitle = try values.decodeIfPresent(String.self, forKey: .aiTitle)
        titleDisplaySource = try values.decodeIfPresent(String.self, forKey: .titleDisplaySource) ?? titleSource
        aiSuggestions = (try? values.decodeIfPresent([String: String].self, forKey: .aiSuggestions)) ?? [:]
        manualFields = try values.decodeIfPresent([String].self, forKey: .manualFields) ?? []
        jump = try values.decodeIfPresent(JumpTarget.self, forKey: .jump)
        origin = try values.decodeIfPresent(String.self, forKey: .origin)
        hostRecap = try values.decodeIfPresent(String.self, forKey: .hostRecap)
        sessionTitle = try values.decodeIfPresent(String.self, forKey: .sessionTitle)
        summarizedAt = try values.decodeIfPresent(String.self, forKey: .summarizedAt)
        liveCapture = try values.decodeIfPresent(Bool.self, forKey: .liveCapture) ?? false
        firstRequest = try values.decodeIfPresent(String.self, forKey: .firstRequest) ?? ""
        phases = try values.decodeIfPresent([TracePhase].self, forKey: .phases) ?? []
        stages = try values.decodeIfPresent([TraceStage].self, forKey: .stages) ?? []
    }
}

struct CaptureSettings: Codable, Equatable, Sendable {
    var enabled: Bool
    var scope: String
    var roots: [String]
    /// What is kept of each turn's text: prompts, all or none. Nil leaves the stored choice as it is.
    var history: String? = nil
}

struct AISettings: Codable, Equatable, Sendable {
    var enabled: Bool
    var titleMode: String
    var summaryMode: String
    var backgroundRunner: String
    var scope: String
    var language: String

    enum CodingKeys: String, CodingKey {
        case enabled, scope, language
        case titleMode = "title_mode", summaryMode = "summary_mode", backgroundRunner = "background_runner"
    }

    init(enabled: Bool, titleMode: String = "ai", summaryMode: String = "harness", backgroundRunner: String = "auto",
         scope: String = "all", language: String = "") {
        self.enabled = enabled
        self.titleMode = titleMode
        self.summaryMode = summaryMode
        self.backgroundRunner = backgroundRunner
        self.scope = scope
        self.language = language
    }

    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        enabled = try values.decode(Bool.self, forKey: .enabled)
        titleMode = try values.decodeIfPresent(String.self, forKey: .titleMode) ?? "ai"
        summaryMode = try values.decodeIfPresent(String.self, forKey: .summaryMode) ?? "harness"
        backgroundRunner = try values.decodeIfPresent(String.self, forKey: .backgroundRunner) ?? "auto"
        scope = try values.decodeIfPresent(String.self, forKey: .scope) ?? "all"
        language = try values.decodeIfPresent(String.self, forKey: .language) ?? ""
    }
}

struct CompanionSettings: Codable, Equatable, Sendable {
    let capture: CaptureSettings
    let ai: AISettings
}

struct CaptureState: Decodable, Equatable, Sendable {
    let enabled: Bool
    let scope: String
    let roots: [String]
    let history: String?
    let configured: Bool
    let trust: String
    let receivedCount: Int
    let pendingCount: Int
    let hookCount: Int
    let spoolCount: Int
    let lastEventAt: String?
    let error: String?

    var settings: CaptureSettings { CaptureSettings(enabled: enabled, scope: scope, roots: roots) }

    enum CodingKeys: String, CodingKey {
        case enabled, scope, roots, history, configured, trust, error
        case receivedCount = "received_count", pendingCount = "pending_count", hookCount = "hook_count"
        case spoolCount = "spool_count", lastEventAt = "last_event_at"
    }

    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        enabled = try values.decode(Bool.self, forKey: .enabled)
        scope = try values.decode(String.self, forKey: .scope)
        roots = try values.decode([String].self, forKey: .roots)
        history = try values.decodeIfPresent(String.self, forKey: .history)
        configured = try values.decodeIfPresent(Bool.self, forKey: .configured) ?? false
        trust = try values.decodeIfPresent(String.self, forKey: .trust) ?? "unknown"
        receivedCount = try values.decodeIfPresent(Int.self, forKey: .receivedCount) ?? 0
        pendingCount = try values.decodeIfPresent(Int.self, forKey: .pendingCount) ?? 0
        hookCount = try values.decodeIfPresent(Int.self, forKey: .hookCount) ?? 0
        spoolCount = try values.decodeIfPresent(Int.self, forKey: .spoolCount) ?? 0
        lastEventAt = try values.decodeIfPresent(String.self, forKey: .lastEventAt)
        error = try values.decodeIfPresent(String.self, forKey: .error)
    }
}

struct AIState: Decodable, Equatable, Sendable {
    let enabled: Bool
    let available: Bool
    let running: Int
    let pending: Int
    let error: String?
    let titleMode: String
    let summaryMode: String
    let backgroundRunner: String
    let scope: String
    let language: String

    var settings: AISettings { AISettings(enabled: enabled, titleMode: titleMode, summaryMode: summaryMode,
                                          backgroundRunner: backgroundRunner, scope: scope, language: language) }

    enum CodingKeys: String, CodingKey {
        case enabled, available, running, pending, error, scope, language
        case titleMode = "title_mode", summaryMode = "summary_mode", backgroundRunner = "background_runner"
    }

    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        enabled = try values.decode(Bool.self, forKey: .enabled)
        available = try values.decode(Bool.self, forKey: .available)
        running = try values.decode(Int.self, forKey: .running)
        pending = try values.decode(Int.self, forKey: .pending)
        error = try values.decodeIfPresent(String.self, forKey: .error)
        titleMode = try values.decodeIfPresent(String.self, forKey: .titleMode) ?? "ai"
        summaryMode = try values.decodeIfPresent(String.self, forKey: .summaryMode) ?? "harness"
        backgroundRunner = try values.decodeIfPresent(String.self, forKey: .backgroundRunner) ?? "auto"
        scope = try values.decodeIfPresent(String.self, forKey: .scope) ?? "all"
        language = try values.decodeIfPresent(String.self, forKey: .language) ?? ""
    }
}

struct CompanionState: Decodable, Equatable, Sendable {
    let tasks: [TaskSummary]
    let capture: CaptureState
    let ai: AIState
    let revision: String
    let harnesses: [HarnessCapability]

    enum CodingKeys: String, CodingKey { case tasks, capture, ai, revision, harnesses }

    init(from decoder: Decoder) throws {
        let v = try decoder.container(keyedBy: CodingKeys.self)
        tasks = try v.decode([TaskSummary].self, forKey: .tasks)
        capture = try v.decode(CaptureState.self, forKey: .capture)
        ai = try v.decode(AIState.self, forKey: .ai)
        revision = try v.decode(String.self, forKey: .revision)
        harnesses = try v.decodeIfPresent([HarnessCapability].self, forKey: .harnesses) ?? []
    }
}

enum CompanionClientError: LocalizedError, Equatable {
    case invalidBaseURL
    case invalidResponse
    case invalidPayload
    case invalidRequest(String)
    case http(status: Int, message: String)
    case tool(String)

    var errorDescription: String? {
        switch self {
        case .invalidBaseURL: return L("hhhh 只能连接本机服务地址。", "hhhh can only connect to a local service address.")
        case .invalidResponse: return L("本机服务没有返回有效的 HTTP 响应。", "The local service did not return a valid HTTP response.")
        case .invalidPayload: return L("无法读取本机服务返回的数据，请检查组件版本。", "Could not read the local service's response; check the app version.")
        case .invalidRequest(let message), .tool(let message): return message
        case .http(let status, let message): return L("本机服务错误（\(status)）：\(message)", "Local service error (\(status)): \(message)")
        }
    }
}

private enum RequestValue: Encodable {
    case string(String)
    case bool(Bool)
    case strings([String])
    case object([String: RequestValue])

    func encode(to encoder: Encoder) throws {
        var value = encoder.singleValueContainer()
        switch self {
        case .string(let string): try value.encode(string)
        case .bool(let bool): try value.encode(bool)
        case .strings(let strings): try value.encode(strings)
        case .object(let object): try value.encode(object)
        }
    }
}

private struct ToolRequest: Encodable {
    let name: String
    let arguments: [String: RequestValue]
}

private struct ToolText: Decodable {
    let type: String?
    let text: String?
}

private struct ToolResult<Payload: Decodable>: Decodable {
    let content: [ToolText]?
    let structuredContent: Payload?
    let isError: Bool?
}

private struct TaskPayload: Decodable { let task: TraceTask }
private struct ErrorPayload: Decodable { let error: String }
private struct SummaryResponse: Decodable { let queued: Bool }
private struct OpenResponse: Decodable { let opened: String }
private struct StateProbe: Decodable { let revision: String?; let unchanged: Bool? }
struct HooksResponse: Decodable { let harness: String; let enabled: Bool; let note: String?; let file: String? }
struct RedetectResponse: Decodable { let harnesses: [HarnessCapability] }
struct UninstallResult: Decodable, Sendable {
    struct Failure: Decodable, Sendable { let harness: String; let error: String }
    let removed: [String]
    let failed: [Failure]
    enum CodingKeys: String, CodingKey { case removed, failed, dataDeleted = "data_deleted" }
    let dataDeleted: Bool
}
struct IntegrationInfo: Decodable, Sendable { let python: String; let collector: String; let inbox: String; let events: [String] }

struct StorageInfo: Decodable, Equatable, Sendable {
    struct Backup: Decodable, Equatable, Sendable { let name: String; let bytes: Int }
    let path: String?
    let databaseBytes: Int
    let backups: [Backup]
    let backupBytes: Int
    enum CodingKeys: String, CodingKey {
        case backups, path
        case databaseBytes = "database_bytes", backupBytes = "backup_bytes"
    }
}

private final class RejectRedirects: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

struct CompanionClient: Sendable {
    let baseURL: URL
    let session: URLSession

    init(baseURL: URL = URL(string: "http://127.0.0.1:62679")!, session: URLSession = .shared) {
        self.baseURL = baseURL
        self.session = session
    }

    func fetchState() async throws -> CompanionState {
        try await request(path: "/api/state")
    }

    /// nil when the service reports that nothing changed since `revision`.
    func fetchState(ifChangedFrom revision: String?) async throws -> CompanionState? {
        guard let revision, revision.allSatisfy({ $0.isHexDigit }) else { return try await fetchState() }
        let probe: StateProbe = try await request(path: "/api/state?revision=" + revision)
        if probe.unchanged == true { return nil }
        return try await fetchState()
    }

    func fetchTask(id: String) async throws -> TraceTask {
        try await taskCall("task_get", arguments: ["task_id": .string(id)])
    }

    func updateTask(id: String, changes: [String: String]) async throws -> TraceTask {
        let allowed: Set<String> = ["title", "tag", "summary", "status", "notes", "next_step"]
        guard Set(changes.keys).isSubset(of: allowed) else {
            throw CompanionClientError.invalidRequest(L("请求包含不支持的任务字段。", "The request contains an unsupported task field."))
        }
        var arguments = changes.mapValues(RequestValue.string)
        arguments["task_id"] = .string(id)
        return try await taskCall("task_update", arguments: arguments)
    }

    func markRead(taskID: String, sourceIDs: [String]) async throws -> TraceTask {
        try await taskCall("task_mark_read", arguments: ["task_id": .string(taskID), "source_ids": .strings(sourceIDs)])
    }

    func pinNode(taskID: String, nodeID: String, pinned: Bool) async throws -> TraceTask {
        try await taskCall("task_pin_node", arguments: ["task_id": .string(taskID), "node_id": .string(nodeID), "pinned": .bool(pinned)])
    }

    func pinTask(taskID: String, pinned: Bool) async throws -> TraceTask {
        try await taskCall("task_pin", arguments: ["task_id": .string(taskID), "pinned": .bool(pinned)])
    }

    func resolveTopic(taskID: String, accept: Bool) async throws -> TraceTask {
        try await taskCall("task_resolve_topic", arguments: ["task_id": .string(taskID), "accept": .bool(accept)])
    }

    func setVisibility(taskID: String, visibility: String) async throws -> TraceTask {
        guard ["auto", "shown", "hidden"].contains(visibility) else {
            throw CompanionClientError.invalidRequest(L("不支持的显示设置。", "Unsupported visibility setting."))
        }
        return try await taskCall("task_set_visibility", arguments: ["task_id": .string(taskID), "visibility": .string(visibility)])
    }

    func resetTitle(taskID: String) async throws -> TraceTask {
        try await taskCall("task_reset_title", arguments: ["task_id": .string(taskID)])
    }

    func releaseField(taskID: String, field: String, accept: Bool) async throws -> TraceTask {
        try await taskCall("task_release_field", arguments: ["task_id": .string(taskID), "field": .string(field), "accept_suggestion": .bool(accept)])
    }

    func dismissSuggestion(taskID: String, field: String) async throws -> TraceTask {
        try await taskCall("task_dismiss_suggestion", arguments: ["task_id": .string(taskID), "field": .string(field)])
    }

    func editNode(taskID: String, nodeID: String, summary: String) async throws -> TraceTask {
        try await taskCall("task_edit_node", arguments: ["task_id": .string(taskID), "node_id": .string(nodeID), "summary": .string(summary)])
    }

    func editDecision(taskID: String, decisionID: String, statement: String) async throws -> TraceTask {
        try await taskCall("task_edit_decision", arguments: ["task_id": .string(taskID), "decision_id": .string(decisionID), "statement": .string(statement)])
    }

    func deleteItem(taskID: String, kind: String, itemID: String) async throws -> TraceTask {
        try await taskCall("task_delete_item", arguments: ["task_id": .string(taskID), "kind": .string(kind), "item_id": .string(itemID)])
    }

    func deleteTask(taskID: String) async throws -> TraceTask {
        try await taskCall("task_delete", arguments: ["task_id": .string(taskID)])
    }

    func setFixed(taskID: String, target: String, fixed: Bool) async throws -> TraceTask {
        try await taskCall("task_set_fixed", arguments: ["task_id": .string(taskID), "target": .string(target), "fixed": .bool(fixed)])
    }

    func editStage(taskID: String, title: String, newTitle: String? = nil, delete: Bool = false, fixed: Bool? = nil) async throws -> TraceTask {
        var arguments: [String: RequestValue] = ["task_id": .string(taskID), "title": .string(title), "delete": .bool(delete)]
        if let newTitle { arguments["new_title"] = .string(newTitle) }
        if let fixed { arguments["fixed"] = .bool(fixed) }
        return try await taskCall("task_edit_stage", arguments: arguments)
    }

    func editWork(taskID: String, workID: String, text: String) async throws -> TraceTask {
        try await taskCall("task_edit_work", arguments: ["task_id": .string(taskID), "work_id": .string(workID), "text": .string(text)])
    }

    func setWorkState(taskID: String, workID: String, state: String) async throws -> TraceTask {
        try await taskCall("task_set_work_state", arguments: ["task_id": .string(taskID), "work_id": .string(workID), "state": .string(state)])
    }

    func openSession(taskID: String) async throws {
        let _: OpenResponse = try await request(path: "/api/open", body: JSONEncoder().encode(["task_id": taskID]))
    }

    func storage() async throws -> StorageInfo { try await request(path: "/api/storage") }

    func integration() async throws -> IntegrationInfo { try await request(path: "/api/integration") }

    func uninstall(deleteData: Bool) async throws -> UninstallResult {
        try await request(path: "/api/uninstall", body: JSONEncoder().encode(["delete_data": deleteData]))
    }

    func pruneBackups() async throws -> StorageInfo {
        try await request(path: "/api/backups/prune", body: JSONEncoder().encode(["confirm": true]))
    }

    func setHooks(harness: String, enabled: Bool) async throws -> HooksResponse {
        try await request(path: "/api/hooks", body: JSONEncoder().encode(["harness": RequestValue.string(harness), "enabled": .bool(enabled)]))
    }

    func redetect() async throws -> RedetectResponse {
        try await request(path: "/api/redetect", body: JSONEncoder().encode([String: RequestValue]()))
    }

    func updateSettings(capture: CaptureSettings, ai: AISettings) async throws -> CompanionSettings {
        var captureBody: [String: RequestValue] = ["enabled": .bool(capture.enabled), "scope": .string(capture.scope), "roots": .strings(capture.roots)]
        if let history = capture.history { captureBody["history"] = .string(history) }
        let body: [String: RequestValue] = [
            "capture": .object(captureBody),
            "ai": .object(["enabled": .bool(ai.enabled), "title_mode": .string(ai.titleMode), "summary_mode": .string(ai.summaryMode),
                           "background_runner": .string(ai.backgroundRunner), "scope": .string(ai.scope),
                           "language": .string(ai.language)]),
        ]
        return try await request(path: "/api/settings", body: JSONEncoder().encode(body))
    }

    func setCaptureEnabled(_ enabled: Bool) async throws -> CompanionSettings {
        let body: [String: RequestValue] = ["capture": .object(["enabled": .bool(enabled)])]
        return try await request(path: "/api/settings", body: JSONEncoder().encode(body))
    }

    func setAIEnabled(_ enabled: Bool) async throws -> CompanionSettings {
        let body: [String: RequestValue] = ["ai": .object(["enabled": .bool(enabled)])]
        return try await request(path: "/api/settings", body: JSONEncoder().encode(body))
    }

    @discardableResult
    func summarize(taskID: String, now: Bool = false) async throws -> Bool {
        var body: [String: RequestValue] = ["task_id": .string(taskID)]
        if now { body["now"] = .bool(true) }
        let result: SummaryResponse = try await request(path: "/api/summarize", body: JSONEncoder().encode(body))
        return result.queued
    }

    private func taskCall(_ name: String, arguments: [String: RequestValue]) async throws -> TraceTask {
        let result: ToolResult<TaskPayload> = try await request(
            path: "/api/call", body: JSONEncoder().encode(ToolRequest(name: name, arguments: arguments)))
        if result.isError == true {
            let message = result.content?.compactMap { $0.type == "text" ? $0.text : nil }.joined(separator: "\n")
            throw CompanionClientError.tool(message?.isEmpty == false ? message! : L("任务操作未完成，请重试。", "The task operation did not finish; please retry."))
        }
        guard let task = result.structuredContent?.task else { throw CompanionClientError.invalidPayload }
        return task
    }

    private func request<Response: Decodable>(path: String, body: Data? = nil) async throws -> Response {
        guard baseURL.scheme == "http", ["127.0.0.1", "localhost"].contains(baseURL.host ?? ""),
              let port = baseURL.port, (1...65535).contains(port),
              baseURL.user == nil, baseURL.password == nil, baseURL.query == nil, baseURL.fragment == nil,
              baseURL.path.isEmpty || baseURL.path == "/" else { throw CompanionClientError.invalidBaseURL }
        let origin = "http://\(baseURL.host!):\(port)"
        guard let url = URL(string: origin + path) else { throw CompanionClientError.invalidBaseURL }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 8)
        request.httpMethod = body == nil ? "GET" : "POST"
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let body {
            request.httpBody = body
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            // The local server intentionally requires an exact Origin on POST.
            request.setValue(origin, forHTTPHeaderField: "Origin")
        }
        let (data, response) = try await session.data(for: request, delegate: RejectRedirects())
        guard let response = response as? HTTPURLResponse else { throw CompanionClientError.invalidResponse }
        guard (200..<300).contains(response.statusCode) else {
            let message = (try? JSONDecoder().decode(ErrorPayload.self, from: data).error)
                ?? HTTPURLResponse.localizedString(forStatusCode: response.statusCode)
            throw CompanionClientError.http(status: response.statusCode, message: message)
        }
        do { return try JSONDecoder().decode(Response.self, from: data) }
        catch { throw CompanionClientError.invalidPayload }
    }
}

@MainActor
final class CompanionModel: ObservableObject {
    @Published private(set) var tasks: [TaskSummary] = []
    /// Details of every opened card; several cards can be open at once.
    @Published private(set) var details: [String: TraceTask] = [:]
    @Published private(set) var openTaskIDs: Set<String> = []
    @Published private(set) var capture: CaptureState?
    @Published private(set) var ai: AIState?
    @Published private(set) var harnesses: [HarnessCapability] = []
    /// Bumped when the language changes, so every view re-renders its text.
    @Published private(set) var languageRevision = 0
    @Published private(set) var isConnected = false
    @Published private(set) var isLoading = false
    @Published private(set) var isBusy = false
    @Published private(set) var errorMessage: String?

    private let client: CompanionClient
    private let pollInterval: TimeInterval
    private let defaults: UserDefaults
    private static let openDefaultsKey = "tasktrace.openTaskIDs"
    private var pollingTask: Task<Void, Never>?
    private var refreshInFlight = false
    private var selectionGeneration = 0
    private var mutationGeneration = 0
    private var mutationCount = 0
    private var connectionErrorVisible = false
    private var lastRevision: String?

    init(client: CompanionClient = CompanionClient(), pollInterval: TimeInterval = 3,
         defaults: UserDefaults = .standard) {
        self.client = client
        self.pollInterval = max(2, min(5, pollInterval))
        self.defaults = defaults
        self.openTaskIDs = Set(defaults.stringArray(forKey: Self.openDefaultsKey) ?? [])
    }

    deinit { pollingTask?.cancel() }

    func start() {
        guard pollingTask == nil else { return }
        let interval = pollInterval
        pollingTask = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refresh()
                guard self != nil else { return }
                // Hidden window: refresh rarely; the list catches up when shown.
                let visible = NSApplication.shared.windows.contains { $0.isVisible && $0.canBecomeKey }
                let seconds = visible ? interval : 15
                do { try await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000)) }
                catch { return }
            }
        }
    }

    func stop() {
        pollingTask?.cancel()
        pollingTask = nil
    }

    func clearError() {
        errorMessage = nil
        connectionErrorVisible = false
    }

    func refresh(force: Bool = false) async {
        guard !refreshInFlight else { return }
        refreshInFlight = true
        let mutationAtStart = mutationGeneration
        defer { refreshInFlight = false }
        do {
            guard let state = try await client.fetchState(ifChangedFrom: force ? nil : lastRevision) else {
                connected()
                // An open card whose details were skipped (a selection interrupted the last pass) still needs them.
                for id in openTaskIDs where details[id] == nil {
                    let task = try await client.fetchTask(id: id)
                    guard !Task.isCancelled else { return }
                    apply(task)
                }
                return
            }
            guard !Task.isCancelled, mutationAtStart == mutationGeneration else { return }
            lastRevision = state.revision
            tasks = state.tasks
            capture = state.capture
            ai = state.ai
            if state.ai.language.isEmpty {
                // Not chosen yet: Chinese systems start in Chinese, every other system in English.
                // The first-launch window lets the person change it.
                let system = (Locale.preferredLanguages.first ?? "en").hasPrefix("zh") ? "zh" : "en"
                let ai = state.ai, capture = state.capture
                Task { @MainActor in
                    try? await self.updateSettings(
                        capture: CaptureSettings(enabled: capture.enabled, scope: capture.scope, roots: capture.roots),
                        ai: AISettings(enabled: ai.enabled, titleMode: ai.titleMode, summaryMode: ai.summaryMode,
                                       backgroundRunner: ai.backgroundRunner, scope: ai.scope, language: system))
                }
            } else if UserDefaults.standard.string(forKey: AppLanguage.key) != state.ai.language {
                UserDefaults.standard.set(state.ai.language, forKey: AppLanguage.key)
                languageRevision += 1
            }
            if harnesses != state.harnesses { harnesses = state.harnesses }
            connected()
            let known = Set(state.tasks.map(\.id))
            let gone = openTaskIDs.subtracting(known)
            if !gone.isEmpty {
                openTaskIDs.subtract(gone)
                for id in gone { details.removeValue(forKey: id) }
                saveOpen()
            }
            // Only opened cards fetch their details; collapsed ones cost nothing.
            for id in openTaskIDs {
                let selectionAtStart = selectionGeneration
                let task = try await client.fetchTask(id: id)
                guard !Task.isCancelled, selectionAtStart == selectionGeneration,
                      mutationAtStart == mutationGeneration else { return }
                apply(task)
            }
        } catch {
            guard !Task.isCancelled, !isCancellation(error) else { return }
            disconnected(error)
        }
    }

    func isOpen(_ id: String) -> Bool { openTaskIDs.contains(id) }

    func closeTask(_ id: String) {
        openTaskIDs.remove(id)
        details.removeValue(forKey: id)
        saveOpen()
    }

    private func saveOpen() { defaults.set(Array(openTaskIDs), forKey: Self.openDefaultsKey) }

    func selectTask(_ id: String) async {
        selectionGeneration += 1
        let generation = selectionGeneration
        openTaskIDs.insert(id)
        saveOpen()
        isLoading = true
        defer { if generation == selectionGeneration { isLoading = false } }
        do {
            let task = try await client.fetchTask(id: id)
            guard generation == selectionGeneration, !Task.isCancelled else { return }
            apply(task)
            connected()
        } catch {
            guard generation == selectionGeneration, !isCancellation(error) else { return }
            if error is URLError { disconnected(error) }
            else { errorMessage = error.localizedDescription }
        }
    }

    func updateTask(id: String, changes: [String: String]) async throws {
        let task = try await mutate { try await client.updateTask(id: id, changes: changes) }
        apply(task)
        await refresh()
    }

    func markRead(taskID: String, sourceIDs: [String]) async throws {
        let task = try await mutate { try await client.markRead(taskID: taskID, sourceIDs: sourceIDs) }
        apply(task)
        await refresh()
    }

    func pinNode(taskID: String, nodeID: String, pinned: Bool) async throws {
        let task = try await mutate { try await client.pinNode(taskID: taskID, nodeID: nodeID, pinned: pinned) }
        apply(task)
        await refresh()
    }

    func pinTask(taskID: String, pinned: Bool) async throws {
        let task = try await mutate { try await client.pinTask(taskID: taskID, pinned: pinned) }
        apply(task)
        await refresh()
    }

    func resolveTopic(taskID: String, accept: Bool) async throws {
        let task = try await mutate { try await client.resolveTopic(taskID: taskID, accept: accept) }
        apply(task)
        await refresh()
    }

    func setVisibility(taskID: String, visibility: String) async throws {
        let task = try await mutate { try await client.setVisibility(taskID: taskID, visibility: visibility) }
        apply(task)
        await refresh()
    }

    func setCaptureEnabled(_ enabled: Bool) async throws {
        _ = try await mutate { try await client.setCaptureEnabled(enabled) }
        await refresh()
    }

    func setAIEnabled(_ enabled: Bool) async throws {
        _ = try await mutate { try await client.setAIEnabled(enabled) }
        await refresh()
    }

    func updateSettings(capture: CaptureSettings, ai: AISettings) async throws {
        _ = try await mutate { try await client.updateSettings(capture: capture, ai: ai) }
        await refresh()
    }

    func resetTitle(taskID: String) async throws {
        apply(try await mutate { try await client.resetTitle(taskID: taskID) }); await refresh()
    }

    func releaseField(taskID: String, field: String, accept: Bool) async throws {
        apply(try await mutate { try await client.releaseField(taskID: taskID, field: field, accept: accept) }); await refresh()
    }

    func dismissSuggestion(taskID: String, field: String) async throws {
        apply(try await mutate { try await client.dismissSuggestion(taskID: taskID, field: field) }); await refresh()
    }

    func editNode(taskID: String, nodeID: String, summary: String) async throws {
        apply(try await mutate { try await client.editNode(taskID: taskID, nodeID: nodeID, summary: summary) }); await refresh()
    }

    func editDecision(taskID: String, decisionID: String, statement: String) async throws {
        apply(try await mutate { try await client.editDecision(taskID: taskID, decisionID: decisionID, statement: statement) }); await refresh()
    }

    func deleteItem(taskID: String, kind: String, itemID: String) async throws {
        apply(try await mutate { try await client.deleteItem(taskID: taskID, kind: kind, itemID: itemID) }); await refresh()
    }

    func deleteTask(taskID: String) async throws {
        _ = try await mutate { try await client.deleteTask(taskID: taskID) }
        closeTask(taskID)
        await refresh(force: true)
    }

    func setFixed(taskID: String, target: String, fixed: Bool) async throws {
        apply(try await mutate { try await client.setFixed(taskID: taskID, target: target, fixed: fixed) }); await refresh()
    }

    func editStage(taskID: String, title: String, newTitle: String? = nil, delete: Bool = false, fixed: Bool? = nil) async throws {
        apply(try await mutate { try await client.editStage(taskID: taskID, title: title, newTitle: newTitle, delete: delete, fixed: fixed) }); await refresh()
    }

    func editWork(taskID: String, workID: String, text: String) async throws {
        apply(try await mutate { try await client.editWork(taskID: taskID, workID: workID, text: text) }); await refresh()
    }

    func setWorkState(taskID: String, workID: String, state: String) async throws {
        apply(try await mutate { try await client.setWorkState(taskID: taskID, workID: workID, state: state) }); await refresh()
    }

    func openSession(taskID: String) async throws {
        _ = try await mutate { try await client.openSession(taskID: taskID) }
    }

    func storage() async throws -> StorageInfo { try await client.storage() }

    func integration() async throws -> IntegrationInfo { try await client.integration() }

    func uninstall(deleteData: Bool) async throws -> UninstallResult { try await client.uninstall(deleteData: deleteData) }

    func pruneBackups() async throws -> StorageInfo {
        try await mutate { try await client.pruneBackups() }
    }

    func setHooks(harness: String, enabled: Bool) async throws -> String? {
        let result = try await mutate { try await client.setHooks(harness: harness, enabled: enabled) }
        await refresh(force: true)
        return result.note
    }

    func redetect() async throws {
        _ = try await mutate { try await client.redetect() }
        await refresh(force: true)
    }

    func summarize(taskID: String, now: Bool = false) async throws {
        _ = try await mutate { try await client.summarize(taskID: taskID, now: now) }
        await refresh()
    }

    private func mutate<Value>(_ operation: () async throws -> Value) async throws -> Value {
        mutationCount += 1
        mutationGeneration += 1
        isBusy = true
        clearError()
        defer {
            mutationCount -= 1
            mutationGeneration += 1
            isBusy = mutationCount > 0
        }
        do {
            let result = try await operation()
            connected()
            return result
        } catch {
            if !isCancellation(error) {
                if error is URLError { disconnected(error) }
                else { errorMessage = error.localizedDescription }
            }
            throw error
        }
    }

    private func apply(_ task: TraceTask) {
        guard openTaskIDs.contains(task.id) else { return }
        if let current = details[task.id], current.revision > task.revision { return }
        details[task.id] = task
    }

    private func connected() {
        isConnected = true
        if connectionErrorVisible { clearError() }
    }

    private func disconnected(_ error: Error) {
        isConnected = false
        connectionErrorVisible = true
        if error is URLError {
            errorMessage = L("暂时无法连接本机服务，正在重试。已加载的任务和草稿仍保留。", "Cannot reach the local service right now; retrying. Loaded tasks and drafts are kept.")
        } else {
            errorMessage = error.localizedDescription
        }
    }

    private func isCancellation(_ error: Error) -> Bool {
        error is CancellationError || (error as? URLError)?.code == .cancelled
    }
}
