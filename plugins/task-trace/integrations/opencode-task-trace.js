// Task Trace OpenCode adapter (also used for Kilo Code, an OpenCode fork) — generated installs only replace CONFIG below.
// Local ESM plugin; no npm dependencies or model calls of its own.
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";

const CONFIG = /* TASK_TRACE_CONFIG */ {"python":"python3","collector":null};

const text = (value) => typeof value === "string" ? value : "";
const identity = (value) => typeof value === "string" && value.trim() ? value : undefined;
const key = (...values) => "opencode:" + createHash("sha256").update(JSON.stringify(values)).digest("hex");
const timestamp = (value) => Number.isFinite(value) ? new Date(value).toISOString() : new Date().toISOString();
const visibleText = (parts) => (Array.isArray(parts) ? parts : [])
  .filter((part) => part?.type === "text" && !part.synthetic && !part.ignored)
  .map((part) => text(part.text)).filter(Boolean).join("\n\n");

function persist(python, collector, payload) {
  return new Promise((resolve, reject) => {
    // Values from the conversation are stdin data, never executable arguments.
    const child = spawn(python, [collector, "--harness", CONFIG.harness || "opencode", "--format", "generic"], {
      shell: false, stdio: ["pipe", "ignore", "pipe"], windowsHide: true,
    });
    let diagnostics = false;
    const timeout = setTimeout(() => { child.kill("SIGKILL"); reject(new Error("collector timeout")); }, 3000);
    child.stderr.on("data", () => { diagnostics = true; });
    child.on("error", (error) => { clearTimeout(timeout); reject(error); });
    child.on("close", (code) => {
      clearTimeout(timeout);
      if (code === 0 && !diagnostics) resolve();
      else reject(new Error("collector did not confirm a clean exit"));
    });
    child.stdin.on("error", () => {}); // A failed child is reported by error/close.
    child.stdin.end(JSON.stringify(payload));
  });
}

function summaryReminder(python, collector, payload) {
  return new Promise((resolve) => {
    const child = spawn(python, [collector, "--harness", CONFIG.harness || "opencode", "--format", "generic", "--context-only"], {
      shell: false, stdio: ["pipe", "pipe", "ignore"], windowsHide: true,
    });
    let output = "";
    const timeout = setTimeout(() => { child.kill("SIGKILL"); resolve(null); }, 3000);
    child.stdout.on("data", (chunk) => {
      output += chunk.toString();
      if (output.length > 16000) { child.kill("SIGKILL"); resolve(null); }
    });
    child.on("error", () => { clearTimeout(timeout); resolve(null); });
    child.on("close", (code) => {
      clearTimeout(timeout);
      try { resolve(code === 0 ? identity(JSON.parse(output).context) : null); }
      catch { resolve(null); }
    });
    child.stdin.on("error", () => {});
    child.stdin.end(JSON.stringify(payload));
  });
}

// Only this function is exported: OpenCode treats exported functions as plugins.
export const TaskTracePlugin = async ({ client, directory }) => {
  if (process.env.TASK_TRACE_INTERNAL === "1") return {};
  const collector = process.env.TASK_TRACE_COLLECTOR_PATH || CONFIG.collector;
  const python = process.env.TASK_TRACE_PYTHON || CONFIG.python;
  const sessions = new Map();
  const queues = new Map();
  let disposed = false;

  const warn = (message) => {
    // Log no prompt, response, command, or host credential.
    try { Promise.resolve(client.app.log({ body: { service: "task-trace", level: "warn", message } })).catch(() => {}); }
    catch { /* Capture failures must not interrupt the user's agent. */ }
  };
  if (!identity(collector) || !identity(python)) {
    warn("Task Trace collector is not configured; run configure-harness.py for OpenCode.");
    return {};
  }

  function session(id) {
    if (!sessions.has(id)) sessions.set(id, { id, info: null, started: false, turns: new Map(), completed: new Set() });
    return sessions.get(id);
  }

  function enqueue(id, action) {
    if (disposed || !identity(id)) return Promise.resolve();
    const next = (queues.get(id) || Promise.resolve()).then(action).catch(() => {
      warn("Task Trace could not capture this OpenCode event; the conversation is unchanged.");
    });
    queues.set(id, next);
    void next.finally(() => { if (queues.get(id) === next) queues.delete(id); });
    return next;
  }

  async function read(method, id) {
    const abort = new AbortController();
    let timeout;
    try {
      const result = await Promise.race([
        client.session[method]({ path: { id }, query: { directory }, signal: abort.signal }),
        new Promise((_, reject) => { timeout = setTimeout(() => { abort.abort(); reject(new Error("SDK read timeout")); }, 2000); }),
      ]);
      if (!result || result.error || result.data === undefined) throw new Error("SDK read failed");
      return result.data;
    } finally { clearTimeout(timeout); }
  }

  async function metadata(state) {
    if (!state.info) {
      const info = await read("get", state.id);
      if (info?.id !== state.id) throw new Error("Session identity mismatch");
      state.info = info;
    }
    return state.info;
  }

  async function emit(state, name, turnID, fields = {}, when, discriminator = "") {
    const info = await metadata(state);
    const parent = identity(info.parentID);
    const payload = {
      hook_event_name: name, session_id: state.id,
      ...(identity(info.title) ? { session_title: info.title } : {}),
      cwd: identity(info.directory) || directory,
      timestamp: timestamp(when),
      event_id: key(state.id, turnID || "", name, discriminator),
      ...(turnID ? { turn_id: turnID } : {}),
      ...(parent ? { parent_session_id: parent, agent_id: state.id } : {}),
      ...fields,
    };
    await persist(python, collector, payload);
  }

  async function start(state) {
    if (state.started) return;
    const info = await metadata(state);
    await emit(state, info.parentID ? "SubagentStart" : "SessionStart", undefined, {}, info.time?.created);
    state.started = true;
  }

  function observe(state, info) {
    const id = identity(info?.id);
    if (!id || info.sessionID !== state.id || state.completed.has(id)) return null;
    if (!state.turns.has(id)) state.turns.set(id, { id, info, prompt: undefined });
    const turn = state.turns.get(id);
    turn.info = info;
    return turn;
  }

  async function prompt(state, turn, content) {
    if (turn.prompt === content) return;
    await start(state);
    await emit(state, "UserPromptSubmit", turn.id, { prompt: content }, turn.info.time?.created, content);
    turn.prompt = content;
  }

  async function flush(state, failure) {
    if (state.turns.size === 0) return;
    // Read only the session that emitted a live event. Never enumerate history,
    // create a session, resume a thread, or call the model.
    const messages = await read("messages", state.id);
    if (!Array.isArray(messages)) throw new Error("Invalid messages response");
    const rows = messages.filter((row) => row?.info?.sessionID === state.id);
    const pending = [...state.turns.values()].sort((a, b) => (a.info.time?.created || 0) - (b.info.time?.created || 0));
    for (const turn of pending) {
      const user = rows.find((row) => row.info.id === turn.id && row.info.role === "user");
      if (!user) continue; // Persisted identity is required; retry at a later idle.
      turn.info = user.info;
      await prompt(state, turn, visibleText(user.parts));
      const answers = rows.filter((row) => row.info.role === "assistant" &&
        row.info.parentID === turn.id && !row.info.summary)
        .sort((a, b) => (a.info.time?.created || 0) - (b.info.time?.created || 0));
      const terminal = answers.at(-1);
      const answer = [...answers].reverse().find((row) => visibleText(row.parts)) || terminal;
      const error = terminal?.info.error || (turn === pending.at(-1) ? failure : undefined);
      // A noReply/context-only user message must not look like a finished AI turn.
      if (!answer && !error) continue;
      let name = error?.name === "MessageAbortedError" ? "Interrupt" : error ? "StopFailure" : "Stop";
      if (state.info.parentID) name = "SubagentStop";
      const response = visibleText(answer?.parts);
      const fields = { last_assistant_message: response, ...(error ? { error: text(error.data?.message) || error.name } : {}) };
      if (name === "StopFailure") fields.last_assistant_message = [response, fields.error].filter(Boolean).join("\n\n");
      await emit(state, name, turn.id, fields, terminal?.info.time?.completed,
        [answers.map((row) => row.info.id), response, error?.name || "", fields.error || ""]);
      state.turns.delete(turn.id);
      state.completed.add(turn.id);
      if (state.completed.size > 512) state.completed.delete(state.completed.values().next().value);
    }
  }

  return {
    "experimental.chat.system.transform": async (input, output) => {
      const id = identity(input?.sessionID);
      if (!id || !Array.isArray(output?.system)) return;
      try {
        const info = await metadata(session(id));
        if (info.parentID) return;
        const reminder = await summaryReminder(python, collector, {
          hook_event_name: "SessionStart", session_id: id,
          cwd: identity(info.directory) || directory,
        });
        if (reminder && !output.system.includes(reminder)) output.system.push(reminder);
      } catch { /* An unavailable observer must not disrupt the model request. */ }
    },
    "chat.message": async (input, output) => {
      const id = identity(input?.sessionID);
      const messageID = identity(output?.message?.id) || identity(input?.messageID);
      if (!id || !messageID) { warn("Task Trace skipped a prompt without stable OpenCode session/message IDs."); return; }
      // Copy metadata; never modify the hook's output or the user's prompt.
      const info = { ...output?.message, id: messageID, sessionID: id, role: "user" };
      const content = visibleText(output?.parts);
      return enqueue(id, async () => {
        const state = session(id);
        const turn = observe(state, info);
        if (turn) await prompt(state, turn, content);
      });
    },
    event: async ({ event }) => {
      const properties = event?.properties || {};
      const info = properties.info;
      const id = identity(info?.sessionID) || identity(properties.sessionID) ||
        (event?.type?.startsWith("session.") ? identity(info?.id) : undefined);
      if (!id) return;
      // Streaming parts/deltas intentionally do no work and launch no process.
      if (["message.part.updated", "message.part.delta"].includes(event.type)) return;
      return enqueue(id, async () => {
        const state = session(id);
        if (["session.created", "session.updated"].includes(event.type)) {
          if (info?.id === id) state.info = info;
        } else if (event.type === "message.updated") {
          if (info?.role === "user") observe(state, info);
          else if (info?.role === "assistant" && !info.summary && identity(info.parentID)) {
            // Fallback for hosts that do not fire chat.message: use the real
            // assistant parentID, and recover its user's text at session idle.
            if (!state.turns.has(info.parentID)) observe(state, { id: info.parentID, sessionID: id, role: "user" });
          }
        } else if (event.type === "session.idle" ||
                   (event.type === "session.status" && properties.status?.type === "idle")) {
          await flush(state);
        } else if (event.type === "session.error") {
          await flush(state, properties.error || { name: "UnknownError" });
        } else if (event.type === "session.deleted") {
          if (state.started && !state.info?.parentID) await emit(state, "SessionEnd", undefined, {}, info?.time?.updated);
          sessions.delete(id);
        }
      });
    },
    dispose: async () => {
      disposed = true;
      await Promise.allSettled([...queues.values()]);
      queues.clear();
      sessions.clear();
    },
  };
};
