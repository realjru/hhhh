import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, readFile, writeFile, rm, access } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const pluginDirectory = fileURLToPath(new URL("../", import.meta.url));
const template = await readFile(new URL("../integrations/opencode-task-trace.js", import.meta.url), "utf8");
const fixture = JSON.parse(await readFile(new URL("fixtures/opencode-rounds.json", import.meta.url), "utf8"));
const python = process.env.TASK_TRACE_TEST_PYTHON || "python3";

async function setup(t, { real = false } = {}) {
  const directory = await mkdtemp(join(tmpdir(), "task trace opencode "));
  const envKeys = ["TASK_TRACE_COLLECTOR_PATH", "TASK_TRACE_PYTHON", "TASK_TRACE_INTERNAL", "TASK_TRACE_DATA_DIR"];
  const previousEnvironment = Object.fromEntries(envKeys.map((name) => [name, process.env[name]]));
  for (const name of envKeys) delete process.env[name];
  process.env.TASK_TRACE_DATA_DIR = directory;
  t.after(() => { for (const [name, value] of Object.entries(previousEnvironment)) {
    if (value === undefined) delete process.env[name]; else process.env[name] = value;
  } });
  const collector = real ? join(pluginDirectory, "collector.py") : join(directory, "collector with spaces.py");
  const logPath = collector + ".jsonl";
  if (!real) await writeFile(collector, `import json,sys\nwith open(__file__+'.jsonl','a',encoding='utf-8') as log:\n log.write(json.dumps({'payload':json.load(sys.stdin),'args':sys.argv[1:]})+'\\n')\nprint('{}')\n`);
  const source = template.replace(/const CONFIG = \/\* TASK_TRACE_CONFIG \*\/ .*?;/,
    () => "const CONFIG = /* TASK_TRACE_CONFIG */ " + JSON.stringify({ python, collector }) + ";");
  const module = await import("data:text/javascript;base64," + Buffer.from(source).toString("base64"));
  const data = structuredClone(fixture);
  const requests = [], warnings = [];
  let failRead = false;
  const client = {
    app: { log: async ({ body }) => { warnings.push(body); return { data: true }; } },
    session: {
      get: async ({ path }) => { requests.push(["get", path.id]); if (failRead) throw new Error("fixture read failure"); return { data: data.sessions[path.id] }; },
      messages: async ({ path }) => { requests.push(["messages", path.id]); if (failRead) throw new Error("fixture read failure"); return { data: data.messages[path.id] || [] }; },
    },
  };
  const hooks = await module.TaskTracePlugin({ client, directory: "/work/default" });
  t.after(async () => { await hooks.dispose?.(); await rm(directory, { recursive: true, force: true }); });
  return {
    hooks, data, directory, requests, warnings,
    fail: (value) => { failRead = value; },
    replay: () => module.TaskTracePlugin({ client, directory: "/work/default" }),
    records: async () => { try { return (await readFile(logPath, "utf8")).trim().split("\n").filter(Boolean).map(JSON.parse); } catch (error) { if (error.code === "ENOENT") return []; throw error; } },
  };
}

async function submit(hooks, message) {
  const before = structuredClone(message);
  await hooks["chat.message"]({ sessionID: message.info.sessionID, messageID: message.info.id }, { message: message.info, parts: message.parts });
  assert.deepEqual(message, before, "Plugin must not mutate the hook output");
}
const event = (hooks, type, properties) => hooks.event({ event: { type, properties } });
const idle = (hooks, sessionID) => event(hooks, "session.idle", { sessionID });
function project(directory) {
  const code = `import json,sys\nsys.path.insert(0,sys.argv[1])\nfrom events import EventStore\ne=EventStore(sys.argv[2]); result=e.process_pending()\ntasks=e.store.task_list()['tasks']\nprint(json.dumps({'tasks':[e.store.task_get(t['id'])['task'] for t in tasks],'runtime':e.task_runtime(),'projection':result,'events':e.list_events()}))`;
  return JSON.parse(execFileSync(python, ["-c", code, pluginDirectory, directory], { encoding: "utf8" }));
}

test("native model context uses the real session, obeys settings, and creates no capture events", async (t) => {
  const app = await setup(t, { real: true });
  const output = { system: ["Existing OpenCode system instructions"] };
  const original = output.system;
  await app.hooks["experimental.chat.system.transform"]({ sessionID: "ses_a" }, output);
  assert.equal(output.system, original, "Host requires in-place mutation");
  assert.equal(output.system[0], "Existing OpenCode system instructions");
  assert.equal(output.system.length, 2);
  assert.ok(output.system[1].includes("--harness opencode --session ses_a"));
  await app.hooks["experimental.chat.system.transform"]({ sessionID: "ses_a" }, output);
  assert.equal(output.system.length, 2, "No duplicate reminder in one system prompt");
  await writeFile(join(app.directory, "settings.json"), JSON.stringify({ ai: { enabled: false } }));
  const disabled = { system: [] };
  await app.hooks["experimental.chat.system.transform"]({ sessionID: "ses_a" }, disabled);
  assert.deepEqual(disabled.system, []);
  assert.equal(project(app.directory).events.length, 0, "Context lookup must not manufacture a turn");
});

test("interleaved sessions retain their true IDs and final visible response", async (t) => {
  const app = await setup(t);
  await Promise.all([submit(app.hooks, app.data.messages.ses_a[0]), submit(app.hooks, app.data.messages.ses_b[0])]);
  await Promise.all([idle(app.hooks, "ses_b"), idle(app.hooks, "ses_a")]);
  const records = await app.records();
  assert.equal(records.length, 6);
  const stops = records.map((record) => record.payload).filter((row) => row.hook_event_name === "Stop");
  assert.equal(stops.find((row) => row.session_id === "ses_a").last_assistant_message, "Project A checks passed.");
  assert.equal(stops.find((row) => row.session_id === "ses_b").turn_id, "msg_user_b");
  assert.ok(records.every(({ payload }) => !("thread_id" in payload) && !("url" in payload)));
  assert.ok(records.every(({ args }) => JSON.stringify(args) === JSON.stringify(["--harness", "opencode", "--format", "generic"])));
});

test("streaming tokens launch no collector; repeated idle is idempotent", async (t) => {
  const app = await setup(t);
  await submit(app.hooks, app.data.messages.ses_a[0]);
  for (let index = 0; index < 50; index++) {
    await event(app.hooks, "message.part.delta", { sessionID: "ses_a", messageID: "msg_final_a", delta: "token" });
    await event(app.hooks, "message.part.updated", { part: { sessionID: "ses_a", text: "token" } });
  }
  assert.equal((await app.records()).length, 2);
  await idle(app.hooks, "ses_a");
  await event(app.hooks, "session.status", { sessionID: "ses_a", status: { type: "idle" } });
  await submit(app.hooks, app.data.messages.ses_a[0]);
  assert.equal((await app.records()).length, 3);
  const replay = await app.replay();
  await submit(replay, app.data.messages.ses_a[0]);
  await idle(replay, "ses_a");
  await replay.dispose();
  const rows = (await app.records()).map(({ payload }) => payload);
  assert.deepEqual(rows.slice(0, 3).map((row) => row.event_id), rows.slice(3).map((row) => row.event_id));
});

test("live message events recover missing chat hooks without importing unrelated turns", async (t) => {
  const app = await setup(t);
  app.data.messages.ses_a.unshift({ info: { id: "historical", role: "user", sessionID: "ses_a" }, parts: [{ type: "text", text: "Do not import old history" }] });
  await event(app.hooks, "message.updated", { info: app.data.messages.ses_a[3].info });
  assert.equal((await app.records()).length, 0);
  await idle(app.hooks, "ses_a");
  const rows = (await app.records()).map(({ payload }) => payload);
  assert.equal(rows.find((row) => row.hook_event_name === "UserPromptSubmit").prompt, "Inspect project A.");
  assert.ok(rows.every((row) => row.turn_id !== "historical"));
  assert.ok(app.requests.every(([, id]) => id === "ses_a"));
});

test("multiple queued rounds in one session correlate responses by assistant parentID", async (t) => {
  const app = await setup(t);
  const next = { info: { id: "msg_user_a2", role: "user", sessionID: "ses_a", time: { created: 1792790005000 } }, parts: [{ type: "text", text: "Second request" }] };
  app.data.messages.ses_a.push(next, { info: { id: "msg_final_a2", role: "assistant", sessionID: "ses_a", parentID: "msg_user_a2", time: { created: 1792790006000, completed: 1792790007000 } }, parts: [{ type: "text", text: "Second answer" }] });
  await submit(app.hooks, app.data.messages.ses_a[0]);
  await submit(app.hooks, next);
  await idle(app.hooks, "ses_a");
  const stops = (await app.records()).map(({ payload }) => payload).filter((row) => row.hook_event_name === "Stop");
  assert.deepEqual(stops.map((row) => [row.turn_id, row.last_assistant_message]), [["msg_user_a", "Project A checks passed."], ["msg_user_a2", "Second answer"]]);
});

test("child lifecycle retains child identity and an explicit parent session", async (t) => {
  const app = await setup(t);
  await submit(app.hooks, app.data.messages.ses_child[0]);
  await idle(app.hooks, "ses_child");
  const rows = (await app.records()).map(({ payload }) => payload);
  assert.deepEqual(rows.map((row) => row.hook_event_name), ["SubagentStart", "UserPromptSubmit", "SubagentStop"]);
  assert.ok(rows.every((row) => row.parent_session_id === "ses_a" && row.agent_id === "ses_child" && row.session_id === "ses_child"));
  assert.equal(rows.at(-1).last_assistant_message, "Dependency checked.");
});

test("SDK read failure retries later and never turns a context-only message into a completion", async (t) => {
  const app = await setup(t);
  app.fail(true);
  await submit(app.hooks, app.data.messages.ses_b[0]);
  assert.equal((await app.records()).length, 0);
  app.fail(false);
  const answer = app.data.messages.ses_b.pop();
  await idle(app.hooks, "ses_b");
  assert.deepEqual((await app.records()).map(({ payload }) => payload.hook_event_name), ["SessionStart", "UserPromptSubmit"]);
  app.data.messages.ses_b.push(answer);
  await idle(app.hooks, "ses_b");
  assert.equal((await app.records()).at(-1).payload.hook_event_name, "Stop");
  assert.ok(app.warnings.length);
  assert.ok(app.warnings.every((warning) => !JSON.stringify(warning).includes("Inspect project")));
});

test("source commands remain literal stdin data even with spaces in the collector path", async (t) => {
  const app = await setup(t);
  const marker = join(app.directory, "must-not-exist");
  const source = "$(touch '" + marker + "') `touch '" + marker + "'`\n<script>fetch('x')</script>";
  app.data.messages.ses_b[0].parts[0].text = source;
  await submit(app.hooks, app.data.messages.ses_b[0]);
  await idle(app.hooks, "ses_b");
  assert.equal((await app.records())[1].payload.prompt, source);
  await assert.rejects(access(marker));
});

test("aborts and failures are not reported as successful stops", async (t) => {
  const app = await setup(t);
  app.data.messages.ses_a[2].info.error = { name: "MessageAbortedError", data: { message: "Cancelled" } };
  await submit(app.hooks, app.data.messages.ses_a[0]);
  await event(app.hooks, "session.error", { sessionID: "ses_a", error: app.data.messages.ses_a[2].info.error });
  assert.equal((await app.records()).at(-1).payload.hook_event_name, "Interrupt");
  app.data.messages.ses_b[1].info.error = { name: "APIError", data: { message: "Provider unavailable" } };
  app.data.messages.ses_b[1].parts = [];
  await submit(app.hooks, app.data.messages.ses_b[0]);
  await idle(app.hooks, "ses_b");
  const failure = (await app.records()).at(-1).payload;
  assert.equal(failure.hook_event_name, "StopFailure");
  assert.match(failure.last_assistant_message, /Provider unavailable/);
});

test("missing identity and internal summary processes capture nothing", async (t) => {
  const app = await setup(t);
  await app.hooks["chat.message"]({}, { parts: [] });
  assert.equal((await app.records()).length, 0);
  assert.equal(app.requests.length, 0);
  const old = process.env.TASK_TRACE_INTERNAL;
  process.env.TASK_TRACE_INTERNAL = "1";
  try { assert.deepEqual(await app.replay(), {}); }
  finally { if (old === undefined) delete process.env.TASK_TRACE_INTERNAL; else process.env.TASK_TRACE_INTERNAL = old; }
});

test("real generic collector projects one prompt/answer round into isolated storage", async (t) => {
  const app = await setup(t, { real: true });
  const previous = process.env.TASK_TRACE_DATA_DIR;
  process.env.TASK_TRACE_DATA_DIR = app.directory;
  try {
    await submit(app.hooks, app.data.messages.ses_b[0]);
    await idle(app.hooks, "ses_b");
    const result = project(app.directory);
    assert.equal(result.tasks.length, 1);
    assert.equal(result.tasks[0].nodes.length, 1);
    const source = result.tasks[0].nodes[0].sources[0];
    assert.equal(source.turn_id, "msg_user_b");
    assert.equal(source.chat_id, null);
    assert.match(source.excerpt, /Inspect project B/);
    assert.match(source.excerpt, /Project B needs a decision/);
    assert.equal(result.runtime[result.tasks[0].id].harness, "opencode");
    assert.equal(result.runtime[result.tasks[0].id].session_id, "ses_b");
  } finally { if (previous === undefined) delete process.env.TASK_TRACE_DATA_DIR; else process.env.TASK_TRACE_DATA_DIR = previous; }
});

test("real generic child events attach to the parent without replacing its runtime or cwd", async (t) => {
  const app = await setup(t, { real: true });
  await submit(app.hooks, app.data.messages.ses_a[0]);
  await submit(app.hooks, app.data.messages.ses_child[0]);
  await idle(app.hooks, "ses_child");
  const result = project(app.directory);
  assert.equal(result.projection.failed, 0);
  assert.equal(result.projection.deferred, 0);
  assert.equal(result.tasks.length, 1);
  const state = result.runtime[result.tasks[0].id];
  assert.equal(state.runtime_state, "running");
  assert.equal(state.session_id, "ses_a");
  assert.equal(state.cwd, "/work/project-a");
  assert.equal(result.events.filter((row) => row.payload.session_id === "ses_child").length, 3);
  assert.ok(result.events.every((row) => row.task_id === result.tasks[0].id));
});
