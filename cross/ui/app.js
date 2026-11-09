// Task Trace for Windows and Linux: the same features as the macOS app, on the same local API.
"use strict";

const T = window.__TAURI__;
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ---------- state
const S = {
  state: null, revision: null, details: {}, open: new Set(JSON.parse(localStorage.open || "[]")),
  collapsed: new Set(), expanded: new Set(), cuts: {}, drafts: {}, search: "", searching: false, tool: "",
  showHidden: false, error: "", copied: "",
};
let lang = localStorage.lang || (navigator.language.startsWith("zh") ? "zh" : "en");
const L = (zh, en) => (lang === "en" ? en : zh);

// ---------- API (through the app: Origin and host are set there)
async function api(method, path, body) {
  return T.core.invoke("api", { method, path, body: body ?? null });
}
async function call(name, args) {
  const result = await api("POST", "/api/call", { name, arguments: args });
  if (result.isError) throw new Error((result.content || []).map((c) => c.text).join("\n") || L("操作未完成", "Not done"));
  return result.structuredContent;
}
async function run(work) {
  try { S.error = ""; await work(); } catch (e) { S.error = String(e.message || e); }
  await refresh(true);
}

// ---------- helpers
const HARNESS = {
  codex: ["Codex", "CX", "#1b998b"], "claude-code": ["Claude Code", "CC", "#d9822b"], "gemini-cli": ["Gemini CLI", "GM", "#2f6fe4"],
  cursor: ["Cursor", "CU", "#8e8e93"], opencode: ["OpenCode", "OC", "#8e8e93"], "factory-droid": ["Factory Droid", "FD", "#8e8e93"],
  "qwen-code": ["Qwen Code", "QW", "#8e8e93"], codebuddy: ["CodeBuddy Code", "CB", "#8e8e93"], devin: ["Devin", "DV", "#8e8e93"],
  "copilot-cli": ["GitHub Copilot CLI", "GC", "#5a4fcf"], cline: ["Cline", "CL", "#8e8e93"], kiro: ["Kiro", "KR", "#8e8e93"],
  trae: ["Trae", "TR", "#8e8e93"], junie: ["Junie", "JU", "#8e8e93"], amp: ["Amp", "AM", "#8e8e93"], kilo: ["Kilo Code", "KI", "#8e8e93"],
};
const hName = (h) => (HARNESS[h] || [h || L("其他", "Other")])[0];
const chip = (h) => { const [n, s, c] = HARNESS[h] || [h, (h || "?").slice(0, 2).toUpperCase(), "#8e8e93"];
  return `<span class="chip" style="color:${c};background:${c}22" data-tip="${esc(n)}">${esc(s)}</span>`; };
const KIND = { decision: "#d9822b", milestone: "#2e9d4f", pivot: "#8a52d6", issue: "#d64545", progress: "#8e8e93" };
const kindName = (k) => ({ decision: L("决定", "Decision"), milestone: L("里程碑", "Milestone"), pivot: L("转向", "Pivot"),
  issue: L("问题或返工", "Issue or rework") }[k] || L("进展", "Progress"));
const date = (v) => new Date(v || 0);
function relative(v) {
  const s = (Date.now() - date(v)) / 1000;
  if (s < 60) return L("刚刚", "now");
  if (s < 3600) return L(`${Math.floor(s / 60)} 分钟前`, `${Math.floor(s / 60)}m ago`);
  if (s < 86400) return L(`${Math.floor(s / 3600)} 小时前`, `${Math.floor(s / 3600)}h ago`);
  return L(`${Math.floor(s / 86400)} 天前`, `${Math.floor(s / 86400)}d ago`);
}
const short = (v) => { const d = date(v); return `${d.getMonth() + 1}-${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };
const activity = (t) => t.last_event_at || t.updated_at;
const copy = async (text, mark) => { await navigator.clipboard.writeText(text); S.copied = mark; render(); };

// One status per card, most urgent first.
function statusTag(t) {
  const age = (Date.now() - date(activity(t))) / 1000;
  switch (t.runtime_state) {
    case "waiting": return ["orange", L("待授权", "Needs approval")];
    case "asking": return ["orange", L("待回答", "Needs answer")];
    case "failed": return t.unread_count > 0 || age < 86400 ? ["red", L("出错", "Failed")] : null;
    case "running": return ["blue", t.active_subagents > 0 ? L(`进行中 ·${t.active_subagents} 个子任务`, `Working · ${t.active_subagents}`) : L("进行中", "Working")];
    case "interrupted": return age < 3600 ? ["gray", L("已中断", "Interrupted")] : null;
  }
  if (t.next_owner === "user") return ["orange", L("等你决定", "Your call")];
  if (t.runtime_state === "stale") return age < 86400 ? ["gray", L(`${Math.floor(age / 60)} 分钟无动静`, `Quiet ${Math.floor(age / 60)} min`)] : null;
  if (t.runtime_state !== "awaiting_user") return null;
  if (t.unread_count > 0) return ["green", L("新回复", "New reply")];
  return age < 7200 ? ["gray", L("已回复", "Replied")] : null;
}

// ---------- data
async function refresh(force) {
  try {
    if (!force && S.revision) {
      const probe = await api("GET", `/api/state?revision=${S.revision}`);
      if (probe.unchanged) return;
    }
    const state = await api("GET", "/api/state");
    S.state = state;
    S.revision = state.revision;
    if (state.ai.language && state.ai.language !== lang) { lang = state.ai.language; localStorage.lang = lang; }
    if (!state.ai.language) {  // Not chosen yet: Chinese systems Chinese, others English.
      await saveSettings({ ai: { language: navigator.language.startsWith("zh") ? "zh" : "en" } });
    }
    for (const id of S.open) await loadDetail(id);
    S.connected = true;
  } catch (e) { S.connected = false; S.error = L("本地服务未连接：", "Local service not connected: ") + (e.message || e); }
  render();
  if (!localStorage.onboarded && S.state) onboarding();
}
async function loadDetail(id) {
  try { S.details[id] = (await call("task_get", { task_id: id })).task; } catch { delete S.details[id]; }
}
async function saveSettings(changes) {
  const current = await api("GET", "/api/settings");
  const next = { capture: { ...current.capture, ...(changes.capture || {}) }, ai: { ...current.ai, ...(changes.ai || {}) } };
  await api("POST", "/api/settings", next);
}

// ---------- header
function renderHeader() {
  const tools = [...new Set((S.state?.tasks || []).map((t) => t.harness).filter(Boolean))];
  $("#header").innerHTML = `
    ${S.searching ? `<input id="search" placeholder="${L("搜索任务", "Search tasks")}" value="${esc(S.search)}">`
                  : `<h1>Task Trace</h1><span class="grow"></span>`}
    <button class="icon" id="searchBtn" data-tip="${L("搜索", "Search")}">⌕</button>
    <select id="tool" data-tip="${L("按工具筛选", "Filter by tool")}"><option value="">${L("全部工具", "All tools")}</option>
      ${tools.map((h) => `<option value="${esc(h)}" ${S.tool === h ? "selected" : ""}>${esc(hName(h))}</option>`).join("")}</select>
    <button class="icon" id="settingsBtn" data-tip="${L("设置", "Settings")}">⚙︎</button>`;
  const input = $("#search");
  if (input) { input.focus(); input.selectionStart = input.value.length;
    input.oninput = () => { S.search = input.value; renderList(); };
    input.onkeydown = (e) => { if (e.key === "Escape") { S.searching = false; S.search = ""; render(); } }; }
  $("#searchBtn").onclick = () => { S.searching = !S.searching; if (!S.searching) S.search = ""; render(); };
  $("#tool").onchange = (e) => { S.tool = e.target.value; renderList(); };
  $("#settingsBtn").onclick = settings;
}

// ---------- list
function visible() {
  const q = S.search.trim().toLowerCase();
  return (S.state?.tasks || []).filter((t) => (!S.tool || t.harness === S.tool)
    && (!q || [t.title, t.summary, t.status, t.cwd].some((v) => (v || "").toLowerCase().includes(q))));
}
function renderList() {
  const list = $("#list");
  if (!S.state) { list.innerHTML = `<div class="empty">${S.error ? esc(S.error) : L("正在连接…", "Connecting…")}</div>`; return; }
  const tasks = visible().sort((a, b) => date(activity(b)) - date(activity(a)));
  const shown = tasks.filter((t) => !t.hidden), hidden = tasks.filter((t) => t.hidden);
  const sections = [];
  const pinned = shown.filter((t) => t.pinned);
  if (pinned.length) sections.push(["pinned", L("已固定", "Pinned"), pinned]);
  const groups = new Map();
  for (const t of shown.filter((t) => !t.pinned)) { const k = t.harness || ""; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(t); }
  for (const [k, v] of groups) sections.push(["h:" + k, hName(k), v]);
  if (S.showHidden && hidden.length) sections.push(["hidden", L("已隐藏", "Hidden"), hidden]);
  let html = "";
  for (const [key, title, items] of sections) {
    const closed = S.collapsed.has(key);
    html += `<div class="section" data-section="${esc(key)}">${closed ? "▸" : "▾"} ${esc(title)} <span class="count">${items.length}</span></div>`;
    if (!closed) html += items.map(row).join("");
  }
  if (hidden.length) html += `<div class="section" id="toggleHidden">${S.showHidden ? L("收起已隐藏的会话", "Hide hidden sessions") : L(`显示 ${hidden.length} 个已隐藏的会话`, `Show ${hidden.length} hidden sessions`)}</div>`;
  if (!tasks.length) html = `<div class="empty">${L("还没有会话。装上 hooks 后，AI 工具的会话会出现在这里。", "No sessions yet. Once hooks are installed, your AI tools' sessions show up here.")}</div>`;
  list.innerHTML = html;
}
function row(t) {
  const open = S.open.has(t.id), tag = statusTag(t), editing = S.drafts["title:" + t.id] !== undefined;
  const titleHtml = editing ? `<input class="edit" data-edit="title:${t.id}" value="${esc(S.drafts["title:" + t.id])}">`
    : `<span class="title ${t.title_display_source === "provisional" ? "provisional" : ""}">${esc(t.title)}</span>`;
  return `<div class="row ${open ? "open" : ""}" data-task="${t.id}">
      ${(t.pinned || t.hidden) && t.harness ? chip(t.harness) : ""}${titleHtml}
      ${tag ? `<span class="tag ${tag[0]}">${esc(tag[1])}</span>` : ""}
      ${t.unread_count > 0 && !open ? `<span class="new" data-tip="${L("展开卡片即算已读", "Opening the card marks them read")}">${L(`${t.unread_count} 新`, `${t.unread_count} new`)}</span>` : ""}
      ${!open ? `<span class="time">${relative(activity(t))}</span>` : ""}
      <span class="actions">
        <button class="icon ${t.title_display_source === "user" ? "on keep" : ""}" data-act="lockTitle" data-tip="${t.title_display_source === "user" ? L("解锁名称", "Unlock name") : L("锁定名称", "Lock name")}">${t.title_display_source === "user" ? "🔒" : "🔓"}</button>
        <button class="icon ${t.hidden ? "keep" : ""}" data-act="hide" data-tip="${t.hidden ? L("在列表中显示", "Show in list") : L("从列表隐藏", "Hide from list")}">${t.hidden ? "◉" : "⊘"}</button>
        <button class="icon ${t.pinned ? "on keep" : ""}" data-act="pin" data-tip="${t.pinned ? L("取消固定", "Unpin") : L("固定（置顶并自动更新）", "Pin (on top, kept updated)")}">📌</button>
      </span>
    </div>${open ? detail(t) : ""}`;
}

// ---------- card detail
function detail(row) {
  const t = S.details[row.id];
  if (!t) return `<div class="detail"><span class="hint">${L("正在读取…", "Loading…")}</span></div>`;
  let html = `<div class="detail" data-detail="${t.id}">`;
  if (t.topic_suggestion) html += `<div class="note">${L(`主题似乎变了，建议改名为「${esc(t.topic_suggestion.title)}」`, `Topic changed; rename to “${esc(t.topic_suggestion.title)}”?`)}
    <button class="link" data-act="acceptTopic">${L("改名", "Rename")}</button> <button class="link" data-act="keepTopic">${L("保留", "Keep")}</button></div>`;
  if (t.summary_error) html += `<div class="hint" style="color:var(--orange)">${esc(t.summary_error)}</div>`;
  html += field(t, "summary", "◎", L("目标", "Goal"), t.summary || (t.first_request ? L("最初的请求：", "First request: ") + t.first_request : ""), !t.summary);
  html += field(t, "status", "⚑", L("现状", "Status"), t.status, false);
  html += field(t, "next_step", "↳", L("下一步", "Next step"), t.next_step, false);
  if (S.drafts["notes:" + t.id] !== undefined || t.notes) {
    html += S.drafts["notes:" + t.id] !== undefined ? `<textarea class="edit" rows="3" data-edit="notes:${t.id}">${esc(S.drafts["notes:" + t.id])}</textarea>`
      : `<div class="note" data-menu="notes">✎ <span data-dbl="notes">${esc(t.notes)}</span></div>`;
  }
  html += trace(t, row);
  html += `<div class="actionsbar">
      <button class="icon" data-act="addNote" data-tip="${L("添加便签", "Add note")}">✎</button>
      ${t.jump ? `<button class="icon" data-act="openSession" data-tip="${esc(t.jump.label)}">${t.jump.url ? "↗" : "▶︎"}</button>` : ""}
      ${t.jump?.command ? `<button class="icon" data-act="copyCommand" data-tip="${S.copied === t.id ? L("已复制", "Copied") : L("复制恢复命令", "Copy resume command")}">${S.copied === t.id ? "✓" : "⧉"}</button>` : ""}
      <span class="grow"></span><button class="icon" data-act="collapse" data-tip="${L("收起", "Collapse")}">⌃</button></div>`;
  return html + "</div>";
}
function field(t, name, glyph, label, value, secondary) {
  const key = name + ":" + t.id;
  if (S.drafts[key] !== undefined) return `<div class="field"><span class="glyph">${glyph}</span><textarea class="edit" rows="2" data-edit="${key}">${esc(S.drafts[key])}</textarea></div>`;
  if (!value) return "";
  const fixed = t.manual_fields.includes(name);
  return `<div class="field" data-tip="${esc(label)} · ${L("双击编辑", "double-click to edit")}"><span class="glyph">${glyph}</span>
    <span class="text ${secondary ? "secondary" : ""}" data-dbl="${name}">${esc(value)}</span>
    <button class="icon lock ${fixed ? "fixed" : ""}" data-act="fix" data-target="${name}" data-on="${fixed}" data-tip="${fixed ? L("解锁：让 AI 继续维护", "Unlock: let AI maintain it") : L("锁定：AI 不再改写", "Lock: AI will not rewrite it")}">${fixed ? "🔒" : "🔓"}</button></div>`;
}

// The path: phases on one line, steps, decisions; older rows behind a dashed stub.
function pathRows(t) {
  // Merged decisions are listed under the decision they were merged into.
  const decisions = t.decisions.filter((d) => d.category !== "practice" && !d.merged).sort((a, b) => (a.position || 0) - (b.position || 0));
  const anchored = {}; const loose = [];
  const nodeIds = new Set(t.nodes.map((n) => n.id));
  for (const d of decisions) (d.node_id && nodeIds.has(d.node_id) ? (anchored[d.node_id] ||= []) : loose).push(d);
  // Decisions whose step is gone keep their place in time.
  loose.sort((a, b) => date(a.created_at) - date(b.created_at));
  const entries = [];
  for (const n of t.nodes) {
    while (loose.length && date(loose[0].created_at) < date(n.created_at)) entries.push({ decision: loose.shift() });
    entries.push({ node: n });
    for (const d of anchored[n.id] || []) entries.push({ decision: d });
  }
  for (const d of loose) entries.push({ decision: d });
  const done = Object.fromEntries(t.phases.filter((p) => p.state === "done").map((p) => [p.id, p]));
  const phaseOfNode = Object.fromEntries(t.nodes.map((n) => [n.id, n.phase_id]));
  const phaseOf = (e) => (e.node ? e.node.phase_id : phaseOfNode[e.decision.node_id]);
  // A finished phase is one row, where its last step is, even when its steps are not adjacent.
  const phaseEntries = {}, phaseEnd = {};
  entries.forEach((e, i) => { const pid = phaseOf(e); if (pid && done[pid]) { (phaseEntries[pid] ||= []).push(e); phaseEnd[pid] = i; } });
  const rows = [];
  entries.forEach((e, i) => {
    const pid = phaseOf(e);
    const pending = e.node && !e.node.summarized_at && e.node.summary_source === "capture";
    const last = rows[rows.length - 1];
    if (pid && done[pid]) { if (phaseEnd[pid] === i) rows.push({ phase: done[pid], entries: phaseEntries[pid], id: "p:" + pid }); }
    else if (pending) { if (last && last.pending) last.rounds.push(e.node); else rows.push({ pending: true, rounds: [e.node], id: "r:" + e.node.id }); }
    else rows.push({ entry: e, id: (e.node || e.decision).id });
  });
  return rows.map((r) => (r.pending && r.rounds.length === 1 ? { entry: { node: r.rounds[0] }, id: r.rounds[0].id } : r));
}
function trace(t, row) {
  const rows = pathRows(t);
  const practices = t.decisions.filter((d) => d.category === "practice" && d.status === "accepted");
  if (!rows.length && !practices.length) return "";
  const key = t.id, collapsed = S.collapsed.has("trace:" + key);
  const recent = row.live_capture ? 6 : 3;
  let start = 0;
  const cut = S.cuts[key] && rows.findIndex((r) => r.id === S.cuts[key]);
  if (cut >= 0 && S.cuts[key]) start = cut;
  else if (!S.expanded.has("older:" + key) && rows.length > recent + 1) start = rows.length - recent;
  let html = `<div class="trace-head"><span data-act="toggleTrace" style="cursor:pointer">${collapsed ? "▸" : "▾"} ${L("路径", "Path")} ${collapsed ? rows.length : ""}</span>
    <span class="grow"></span>${practices.length ? `<button class="link" data-act="practices" data-tip="${L("工作约定：怎么测试、用什么工具等", "Working agreements: how to test, which tools")}">${L(`约定 ${practices.length}`, `${practices.length} agreements`)}</button>` : ""}</div>`;
  if (S.expanded.has("practices:" + key)) html += `<div class="practices">${practices.map((p) => `<div data-menu="decision" data-id="${p.id}">· ${esc(p.statement)}</div>`).join("")}</div>`;
  if (collapsed) return html;
  if (start > 0) html += `<div class="stub"><i></i><button class="link" data-act="earlier">${L(`显示更早的 ${start} 个路径点`, `Show ${start} earlier points`)}</button></div>`;
  const shown = rows.slice(start);
  html += shown.map((r, i) => pathRow(t, r, i === shown.length - 1)).join("");
  return html;
}
function pathRow(t, r, last) {
  if (r.phase) {
    const open = S.expanded.has("phase:" + r.phase.id);
    const kinds = r.entries.map((e) => (e.node ? e.node.kind : "decision"));
    const mark = ["milestone", "issue", "pivot", "decision"].find((k) => kinds.includes(k)) || "progress";
    return `<div class="point ${last ? "last" : ""}"><span class="dot square" style="background:${KIND[mark]}" data-tip="${L("已完成的阶段", "Finished phase")}"></span><div class="point-body">
      <div class="point-head" data-act="phase" data-id="${r.phase.id}" data-row="${r.id}"><span class="text"><b>${esc(r.phase.title)}</b> <span class="sub">${L(`${r.entries.length} 步`, `${r.entries.length} steps`)}</span></span><span class="slot">${open ? "▾" : "▸"}</span></div>
      ${open ? r.entries.map((e, i) => entryHtml(t, e, i === r.entries.length - 1)).join("") : ""}</div></div>`;
  }
  if (r.pending) {
    const open = S.expanded.has("pending:" + r.id);
    return `<div class="point ${last ? "last" : ""}"><span class="dot ring"></span><div class="point-body">
      <div class="point-head" data-act="pending" data-row="${r.id}"><span class="text">${L(`${r.rounds.length} 轮尚未归纳：`, `${r.rounds.length} turns not summarized: `)}${esc(r.rounds[r.rounds.length - 1].summary)}</span>
      <span class="time">${short(r.rounds[r.rounds.length - 1].created_at)}</span><span class="slot">${open ? "▾" : "▸"}</span></div>
      ${open ? r.rounds.map((n, i) => entryHtml(t, { node: n }, i === r.rounds.length - 1)).join("") : ""}</div></div>`;
  }
  return entryHtml(t, r.entry, last);
}
function entryHtml(t, e, last) {
  if (e.decision) {
    const d = e.decision, inactive = d.status !== "accepted", open = S.expanded.has("d:" + d.id), key = "decision:" + d.id;
    const replacement = d.merged ? null : t.decisions.find((x) => x.id === d.superseded_by);
    const mergedFrom = t.decisions.filter((x) => x.merged && x.superseded_by === d.id);
    const fixed = t.manual_fields.includes("decision:" + d.id);
    const body = S.drafts[key] !== undefined ? `<input class="edit" data-edit="${key}" value="${esc(S.drafts[key])}">`
      : `<span class="text ${inactive ? "strike" : ""}" data-dbl="decision">${esc(d.statement)}${replacement ? `<div class="sub">→ ${L("改为", "Now")}：${esc(replacement.statement)}</div>` : mergedFrom.length && !open ? `<div class="sub">${L(`合并自 ${mergedFrom.length} 条`, `Merged from ${mergedFrom.length}`)}</div>` : d.status === "revoked" ? `<div class="sub">${L("已撤销", "Revoked")}${d.revoked_reason ? "：" + esc(d.revoked_reason) : ""}</div>` : ""}</span>`;
    return `<div class="point ${last ? "last" : ""}"><span class="dot" style="background:${KIND.decision};opacity:${inactive ? .35 : 1}" data-tip="${inactive ? L("已失效的决定", "Inactive decision") : L("决定", "Decision")}"></span><div class="point-body">
      <div class="point-head" data-act="decision" data-id="${d.id}" data-menu="decision">${body}<span class="time">${short(d.created_at)}</span>
      <button class="icon lock ${fixed ? "fixed" : ""}" data-act="fix" data-target="decision:${d.id}" data-on="${fixed}" data-tip="${fixed ? L("已锁定：AI 不会替代或撤销（点击解锁）", "Locked: AI will not supersede or revoke it") : L("锁定：AI 不再替代或撤销", "Lock: AI will not supersede or revoke it")}">${fixed ? "🔒" : "🔓"}</button></div>
      ${open ? `<div class="source">${d.rationale ? `${L("理由", "Why")}：${esc(d.rationale)}\n` : ""}${(d.alternatives || []).map((a) => `${L("未采用", "Not chosen")}：${esc(a.option)}${a.reason ? `（${esc(a.reason)}）` : ""}`).join("\n")}${mergedFrom.length ? `${L(`合并自 ${mergedFrom.length} 条：`, `Merged from ${mergedFrom.length}:`)}\n${mergedFrom.map((x) => "· " + esc(x.statement)).join("\n")}` : ""}</div>` : ""}</div></div>`;
  }
  const n = e.node, key = "node:" + n.id, open = S.expanded.has("n:" + n.id), fixed = n.summary_source === "manual";
  const pending = !n.summarized_at && n.summary_source === "capture";
  const fresh = pending && (n.sources.some((s) => !s.read) || Date.now() - date(n.created_at) < 86400000);
  const body = S.drafts[key] !== undefined ? `<input class="edit" data-edit="${key}" value="${esc(S.drafts[key])}">`
    : `<span class="text" data-dbl="node" style="${n.summary_source === "fold" ? "color:var(--muted)" : ""}">${esc(n.summary)}</span>`;
  return `<div class="point ${last ? "last" : ""}"><span class="dot ${fresh ? "ring" : ""}" style="background:${KIND[n.kind] || KIND.progress}" data-tip="${fresh ? L("尚未归纳的新进展", "New, not summarized yet") : kindName(n.kind)}"></span><div class="point-body">
    <div class="point-head" data-act="node" data-id="${n.id}" data-menu="node">${body}<span class="time">${short(n.created_at)}</span>
    <button class="icon lock ${fixed ? "fixed" : ""}" data-act="fix" data-target="node:${n.id}" data-on="${fixed}" data-tip="${fixed ? L("已锁定（点击解锁）", "Locked (click to unlock)") : L("锁定：AI 不再改写", "Lock: AI will not rewrite it")}">${fixed ? "🔒" : "🔓"}</button></div>
    ${open ? (n.sources.length ? n.sources.map((s) => `<div class="source">${esc(s.excerpt || L("这一轮没有保存文字。", "No text was saved for this turn."))}</div>`).join("") : `<div class="hint">${L("没有保存原文", "No original text saved")}</div>`)
      + (t.jump ? `<button class="link" data-act="openSession">${esc(t.jump.label)}</button>` : "") : ""}</div></div>`;
}

// ---------- render + events
function render() {
  renderHeader();
  renderList();
  $("#banner").hidden = !S.error;
  $("#banner").textContent = S.error;
}
const taskOf = (el) => el.closest("[data-task]")?.dataset.task || el.closest("[data-detail]")?.dataset.detail;
const detailOf = (el) => S.details[taskOf(el)];

$("#list").addEventListener("click", async (ev) => {
  const el = ev.target;
  const section = el.closest("[data-section]");
  if (section) { const k = section.dataset.section; S.collapsed.has(k) ? S.collapsed.delete(k) : S.collapsed.add(k); return renderList(); }
  if (el.closest("#toggleHidden")) { S.showHidden = !S.showHidden; return renderList(); }
  if (el.closest(".edit")) return;
  const act = el.closest("[data-act]");
  const id = taskOf(el);
  if (!act) {
    if (el.closest(".row") && id) return toggleTask(id);
    return;
  }
  const a = act.dataset.act, t = S.details[id], summary = S.state.tasks.find((x) => x.id === id);
  ev.stopPropagation();
  switch (a) {
    case "pin": return run(() => call("task_pin", { task_id: id, pinned: !summary.pinned }));
    case "hide": return run(() => call("task_set_visibility", { task_id: id, visibility: summary.hidden ? "shown" : "hidden" }));
    case "lockTitle": return run(() => call("task_set_fixed", { task_id: id, target: "title", fixed: summary.title_display_source !== "user" }));
    case "fix": return run(() => call("task_set_fixed", { task_id: id, target: act.dataset.target, fixed: act.dataset.on !== "true" }));
    case "acceptTopic": return run(() => call("task_resolve_topic", { task_id: id, accept: true }));
    case "keepTopic": return run(() => call("task_resolve_topic", { task_id: id, accept: false }));
    case "addNote": S.drafts["notes:" + id] = t.notes || ""; return renderList();
    case "openSession": return run(() => api("POST", "/api/open", { task_id: id }));
    case "copyCommand": return copy(t.jump.command, id);
    case "collapse": return toggleTask(id);
    case "toggleTrace": { const k = "trace:" + id; S.collapsed.has(k) ? S.collapsed.delete(k) : S.collapsed.add(k); return renderList(); }
    case "practices": toggle("practices:" + id); return renderList();
    case "earlier": delete S.cuts[id]; S.expanded.add("older:" + id); return renderList();
    case "phase": toggle("phase:" + act.dataset.id); return renderList();
    case "pending": toggle("pending:" + act.dataset.row); return renderList();
    case "decision": toggle("d:" + act.dataset.id); return renderList();
    case "node": toggle("n:" + act.dataset.id); return renderList();
  }
});
const toggle = (k) => (S.expanded.has(k) ? S.expanded.delete(k) : S.expanded.add(k));

$("#list").addEventListener("dblclick", (ev) => {
  const el = ev.target, id = taskOf(el), t = S.details[id];
  if (el.closest(".row") && !el.closest("[data-act]") && !el.closest(".detail")) {
    const summary = S.state.tasks.find((x) => x.id === id); S.drafts["title:" + id] = summary.title; return renderList();
  }
  const dbl = el.closest("[data-dbl]");
  if (!dbl || !t) return;
  const what = dbl.dataset.dbl;
  if (["summary", "status", "next_step", "notes"].includes(what)) S.drafts[what + ":" + id] = t[what] || "";
  else if (what === "node") { const nid = el.closest("[data-id]").dataset.id; S.drafts["node:" + nid] = t.nodes.find((n) => n.id === nid).summary; }
  else if (what === "decision") { const did = el.closest("[data-id]").dataset.id; S.drafts["decision:" + did] = t.decisions.find((d) => d.id === did).statement; }
  renderList();
  const input = document.querySelector(".edit"); if (input) { input.focus(); input.select?.(); }
});

// Inline editors: Enter saves (Shift+Enter adds a line), Esc cancels, leaving saves.
async function commit(key, value, cancel) {
  if (S.drafts[key] === undefined) return;
  delete S.drafts[key];
  if (cancel) return renderList();
  const [what, id] = [key.slice(0, key.indexOf(":")), key.slice(key.indexOf(":") + 1)];
  value = value.trim();
  const owner = Object.values(S.details).find((t) => t.nodes.some((n) => n.id === id) || t.decisions.some((d) => d.id === id));
  if (what === "title") { if (value) await run(() => call("task_update", { task_id: id, title: value })); return; }
  if (["summary", "status", "next_step", "notes"].includes(what)) {
    const t = S.details[id]; if (t && (t[what] || "") !== value) await run(() => call("task_update", { task_id: id, [what]: value })); else renderList(); return;
  }
  if (what === "node" && owner && value) await run(() => call("task_edit_node", { task_id: owner.id, node_id: id, summary: value }));
  if (what === "decision" && owner && value) await run(() => call("task_edit_decision", { task_id: owner.id, decision_id: id, statement: value }));
  renderList();
}
$("#list").addEventListener("keydown", (ev) => {
  const el = ev.target.closest(".edit"); if (!el) return;
  if (ev.key === "Escape") commit(el.dataset.edit, el.value, true);
  else if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); commit(el.dataset.edit, el.value); }
});
$("#list").addEventListener("focusout", (ev) => { const el = ev.target.closest(".edit"); if (el) commit(el.dataset.edit, el.value); });

async function toggleTask(id) {
  if (S.open.has(id)) S.open.delete(id);
  else {
    S.open.add(id); await loadDetail(id);
    // Opening the card counts as reading its new turns.
    const t = S.details[id];
    const unread = t ? t.nodes.flatMap((n) => n.sources).filter((s) => !s.read).map((s) => s.id) : [];
    if (unread.length) setTimeout(() => { if (S.open.has(id)) call("task_mark_read", { task_id: id, source_ids: unread }).then(() => refresh(true)); }, 1500);
  }
  localStorage.open = JSON.stringify([...S.open]);
  renderList();
}

// ---------- right-click menus
function menu(x, y, items) {
  const m = $("#menu");
  m.innerHTML = items.map((i) => (i === "-" ? "<hr>" : `<button class="${i.danger ? "danger" : ""}">${esc(i.label)}</button>`)).join("");
  const actions = items.filter((i) => i !== "-");
  [...m.querySelectorAll("button")].forEach((b, i) => (b.onclick = () => { m.hidden = true; actions[i].run(); }));
  m.hidden = false;
  m.style.left = Math.min(x, innerWidth - m.offsetWidth - 8) + "px";
  m.style.top = Math.min(y, innerHeight - m.offsetHeight - 8) + "px";
}
document.addEventListener("click", (e) => { if (!e.target.closest("#menu")) $("#menu").hidden = true; });
function confirmDelete(title, message, work) {
  modal(`<h2>${esc(title)}</h2><p>${esc(message)}</p><div class="foot"><button class="btn" data-close>${L("取消", "Cancel")}</button><button class="btn danger" id="yes">${L("删除", "Delete")}</button></div>`);
  $("#yes").onclick = () => { closeModal(); run(work); };
}
$("#list").addEventListener("contextmenu", (ev) => {
  const el = ev.target, id = taskOf(el); if (!id) return;
  ev.preventDefault();
  const t = S.details[id], summary = S.state.tasks.find((x) => x.id === id);
  const target = el.closest("[data-menu]");
  if (target?.dataset.menu === "node") {
    const nid = target.dataset.id, n = t.nodes.find((x) => x.id === nid), locked = n.summary_source === "manual";
    return menu(ev.clientX, ev.clientY, [
      { label: L("编辑", "Edit"), run: () => { S.drafts["node:" + nid] = n.summary; renderList(); } },
      { label: locked ? L("解锁", "Unlock") : L("锁定", "Lock"), run: () => run(() => call("task_set_fixed", { task_id: id, target: "node:" + nid, fixed: !locked })) },
      { label: L("复制", "Copy"), run: () => copy(n.summary, nid) },
      { label: L("折叠之前的路径点", "Fold earlier points"), run: () => { S.cuts[id] = (pathRows(t).find((r) => r.id === nid || r.entries?.some((e) => e.node?.id === nid) || r.rounds?.some((x) => x.id === nid)) || {}).id; S.expanded.delete("older:" + id); renderList(); } },
      "-", { label: L("删除", "Delete"), danger: true, run: () => confirmDelete(L("删除这个路径点？", "Delete this point?"), n.summary, () => call("task_delete_item", { task_id: id, kind: "node", item_id: nid })) },
    ]);
  }
  if (target?.dataset.menu === "decision") {
    const did = target.dataset.id, d = t.decisions.find((x) => x.id === did), locked = t.manual_fields.includes("decision:" + did);
    return menu(ev.clientX, ev.clientY, [
      { label: L("编辑", "Edit"), run: () => { S.drafts["decision:" + did] = d.statement; renderList(); } },
      { label: locked ? L("解锁", "Unlock") : L("锁定", "Lock"), run: () => run(() => call("task_set_fixed", { task_id: id, target: "decision:" + did, fixed: !locked })) },
      { label: L("复制", "Copy"), run: () => copy(d.statement, did) },
      "-", { label: L("删除", "Delete"), danger: true, run: () => confirmDelete(L("删除这个决定？", "Delete this decision?"), d.statement, () => call("task_delete_item", { task_id: id, kind: "decision", item_id: did })) },
    ]);
  }
  if (target?.dataset.menu === "notes") {
    return menu(ev.clientX, ev.clientY, [
      { label: L("编辑", "Edit"), run: () => { S.drafts["notes:" + id] = t.notes; renderList(); } },
      { label: L("复制", "Copy"), run: () => copy(t.notes, id) },
      "-", { label: L("删除便签", "Delete note"), danger: true, run: () => run(() => call("task_update", { task_id: id, notes: "" })) },
    ]);
  }
  menu(ev.clientX, ev.clientY, [
    { label: summary.pinned ? L("取消固定", "Unpin") : L("固定", "Pin"), run: () => run(() => call("task_pin", { task_id: id, pinned: !summary.pinned })) },
    { label: L("修改名称", "Rename"), run: () => { S.drafts["title:" + id] = summary.title; renderList(); } },
    ...(summary.jump ? [{ label: summary.jump.label, run: () => run(() => api("POST", "/api/open", { task_id: id })) }] : []),
    { label: L("添加便签", "Add note"), run: async () => { if (!S.open.has(id)) await toggleTask(id); S.drafts["notes:" + id] = S.details[id]?.notes || ""; renderList(); } },
    "-", { label: summary.hidden ? L("在列表中显示", "Show in list") : L("隐藏", "Hide"), run: () => run(() => call("task_set_visibility", { task_id: id, visibility: summary.hidden ? "shown" : "hidden" })) },
    { label: L("删除卡片…", "Delete card…"), danger: true, run: () => confirmDelete(L(`删除「${summary.title}」？`, `Delete “${summary.title}”?`),
        L("卡片从列表中移除，会话 AI 也不再收到它。数据库里保留原始记录。", "The card leaves the list and the session AI no longer receives it. The records stay in the database."),
        () => call("task_delete", { task_id: id })) },
  ]);
});

// ---------- hover labels
document.addEventListener("mouseover", (e) => {
  const el = e.target.closest("[data-tip]"); const tip = $("#tip");
  if (!el) { tip.hidden = true; return; }
  tip.textContent = el.dataset.tip; tip.hidden = false;
  const r = el.getBoundingClientRect();
  tip.style.left = Math.min(r.left, innerWidth - tip.offsetWidth - 6) + "px";
  tip.style.top = (r.top > 30 ? r.top - tip.offsetHeight - 4 : r.bottom + 4) + "px";
});

// ---------- modal sheets
function modal(html) { $("#sheet").innerHTML = html; $("#modal").hidden = false;
  $("#sheet").querySelectorAll("[data-close]").forEach((b) => (b.onclick = closeModal)); }
function closeModal() { $("#modal").hidden = true; $("#sheet").innerHTML = ""; }
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("#modal").hidden) closeModal(); });

function toolTag(h) {
  const file = h.config_path || "", checked = h.gate_checked ? `\n${L("已检查", "Checked")}：${h.gate_checked}` : `\n${L("这个工具没有停用或审批 hooks 的设置，以「上次 trace」为准。", "This tool has no setting that turns hooks off; “Last trace” shows whether they run.")}`;
  const note = h.gate_reason ? "\n" + h.gate_reason : "";
  switch (h.live_hooks) {
    case "installed": return ["green", L("已安装", "Installed"), L(`hooks 已写入 ${file}。`, `Hooks are in ${file}.`) + note + checked];
    case "outdated": return ["orange", L("需要修复", "Needs repair"), L("hooks 是旧写法或指向旧位置，点「修复」。", "The hooks are outdated; choose Repair.") + checked];
    case "untrusted": case "modified": case "mixed": return ["orange", L("待启用", "Not enabled"), L(`hooks 已写入，但 ${h.label} 还没批准它们。`, `${h.label} has not approved the hooks yet.`) + note + checked];
    case "disabled": return ["gray", L("已停用", "Disabled"), L(`hooks 被 ${h.label} 的设置关掉了。`, `A ${h.label} setting turns the hooks off.`) + note + checked];
    case "manual": return h.last_hook_at ? ["green", L("已安装", "Installed"), note] : ["orange", L(`需在 ${h.label} 中启用`, `Enable in ${h.label}`), note];
    case "inbox": return ["gray", L("自建", "Custom"), ""];
  }
  if (h.verified === "custom") return ["gray", L("自建", "Custom"), ""];
  if (!h.detected) return ["gray", L("未安装", "Not installed"), L(`本机没有找到 ${h.label}。`, `${h.label} was not found.`)];
  return null;
}
const hooksOn = (h) => ["installed", "outdated", "untrusted", "modified", "mixed", "disabled", "manual"].includes(h.live_hooks);

async function settings() {
  const [current, storage] = await Promise.all([api("GET", "/api/settings"), api("GET", "/api/storage").catch(() => null)]);
  const tools = (S.state?.harnesses || []).filter((h) => h.hooks_supported || h.verified === "custom");
  const seg = (name, value, options) => `<span class="seg">${options.map(([v, l]) => `<button data-set="${name}" data-value="${v}" class="${v === value ? "on" : ""}">${l}</button>`).join("")}</span>`;
  modal(`<h2>${L("设置", "Settings")}</h2>
    <h3>${L("通用", "General")}</h3><div class="group"><div class="line"><span class="grow">${L("语言", "Language")}</span>${seg("ai.language", current.ai.language || lang, [["zh", "中文"], ["en", "English"]])}</div></div>
    <h3>${L("任务卡", "Task cards")}</h3><div class="group">
      <div class="line"><span class="grow">${L("启用任务卡更新", "Update task cards")}</span><button class="switch ${current.ai.enabled ? "on" : ""}" data-switch="ai.enabled"></button></div>
      <div class="line"><span class="grow">${L("维护范围", "Cards for")}</span>${seg("ai.scope", current.ai.scope, [["pinned", L("固定的任务", "Pinned")], ["all", L("所有任务", "All")]])}</div>
      <div class="line"><span class="grow">${L("任务名称", "Task name")}</span>${seg("ai.title_mode", current.ai.title_mode, [["ai", L("智能任务标题", "Smart title")], ["session", L("原会话标题", "Session title")]])}</div>
      <div class="line"><span class="grow">${L("采集范围", "Capture")}</span>${seg("capture.scope", current.capture.scope, [["all", L("所有项目", "All projects")], ["projects", L("指定项目", "Selected")]])}</div>
      ${current.capture.scope === "projects" ? `<div class="line" style="display:block"><textarea class="roots" id="roots">${esc(current.capture.roots.join("\n"))}</textarea><button class="btn" id="saveRoots">${L("应用", "Apply")}</button></div>` : ""}
    </div>
    <h3>${L("AI 工具", "AI tools")}</h3><div class="group">
      ${tools.map((h) => { const tag = toolTag(h);
        return `<div class="line"><span class="grow"><b>${esc(h.label)}</b> ${tag ? `<span class="tag ${tag[0]}" data-tip="${esc(tag[2])}">${esc(tag[1])}</span>` : ""}
          ${h.sessions ? `<div class="hint">${L(`已 trace 的会话（${h.visible_sessions}/${h.sessions}）`, `Traced sessions (${h.visible_sessions}/${h.sessions})`)}</div>` : ""}<div class="hint" id="note-${h.id}"></div></span>
          ${hooksOn(h) || h.last_hook_at ? `<span class="hint">${L("上次 trace：", "Last trace: ")}${h.last_hook_at ? relative(h.last_hook_at) : L("还没有", "none yet")}</span>` : ""}
          ${h.live_hooks === "outdated" ? `<button class="btn" data-repair="${h.id}">${L("修复", "Repair")}</button>` : ""}
          ${h.hooks_supported ? `<button class="switch ${hooksOn(h) ? "on" : ""}" data-hooks="${h.id}"></button>` : ""}</div>`; }).join("")}
      <div class="line"><button class="btn" id="redetect">${L("重新检测", "Detect again")}</button><span class="grow"></span><button class="btn" id="addTool">${L("添加其他工具…", "Add another tool…")}</button></div>
    </div>
    <h3>${L("存储", "Storage")}</h3><div class="group">
      ${storage ? `<div class="line"><span class="grow hint">${L(`本机数据 ${mb(storage.database_bytes)} · 备份 ${storage.backups.length} 个，共 ${mb(storage.backup_bytes)}`, `Data ${mb(storage.database_bytes)} · ${storage.backups.length} backups, ${mb(storage.backup_bytes)}`)}</span>
        ${storage.backups.length > 1 ? `<button class="btn" id="prune">${L("清理旧备份…", "Clean up old backups…")}</button>` : ""}</div>
        <div class="line"><span class="grow hint">${esc(storage.path)}</span><button class="btn" id="folder">${L("打开文件夹", "Open folder")}</button></div>` : ""}
      <div class="line"><span class="grow"></span><button class="btn danger" id="uninstall">${L("卸载 Task Trace…", "Uninstall Task Trace…")}</button></div>
    </div>
    <div class="foot"><button class="btn primary" data-close>${L("完成", "Done")}</button></div>`);
  const sheet = $("#sheet");
  sheet.querySelectorAll("[data-set]").forEach((b) => (b.onclick = async () => {
    const [section, key] = b.dataset.set.split(".");
    await saveSettings({ [section]: { [key]: b.dataset.value } });
    if (key === "language") { lang = b.dataset.value; localStorage.lang = lang; }
    await refresh(true); settings();
  }));
  sheet.querySelectorAll("[data-switch]").forEach((b) => (b.onclick = async () => { await saveSettings({ ai: { enabled: !current.ai.enabled } }); await refresh(true); settings(); }));
  $("#saveRoots") && ($("#saveRoots").onclick = async () => { await saveSettings({ capture: { roots: $("#roots").value.split("\n").map((s) => s.trim()).filter(Boolean) } }); settings(); });
  sheet.querySelectorAll("[data-hooks]").forEach((b) => (b.onclick = () => {
    const h = tools.find((x) => x.id === b.dataset.hooks);
    if (hooksOn(h)) {
      modal(`<h2>${L(`关闭 ${h.label} 的 hooks？`, `Turn off hooks for ${h.label}?`)}</h2><p>${L(`只从 ${h.config_path} 去掉 Task Trace 的 hooks，其他设置不动。之后 ${h.label} 的新会话不再实时记录，已有记录保留。`, `Only Task Trace's hooks are taken out of ${h.config_path}. New ${h.label} sessions will no longer be traced; existing records stay.`)}</p>
        <div class="foot"><button class="btn" id="back">${L("取消", "Cancel")}</button><button class="btn primary" id="off">${L("关闭", "Turn off")}</button></div>`);
      $("#back").onclick = settings;
      $("#off").onclick = () => setHooks(h, false);
    } else setHooks(h, true);
  }));
  sheet.querySelectorAll("[data-repair]").forEach((b) => (b.onclick = () => setHooks(tools.find((x) => x.id === b.dataset.repair), true)));
  $("#redetect").onclick = async () => { await api("POST", "/api/redetect", {}); await refresh(true); settings(); };
  $("#addTool").onclick = addTool;
  $("#folder") && ($("#folder").onclick = () => T.core.invoke("open_path", { path: storage.path }));
  $("#prune") && ($("#prune").onclick = () => confirmDelete(L(`删除较早的 ${storage.backups.length - 1} 个备份？`, `Delete the ${storage.backups.length - 1} older backups?`),
    L("最新的一个会保留，任务数据本身不受影响。", "The newest one is kept; task data is not affected."), () => api("POST", "/api/backups/prune", { confirm: true })));
  $("#uninstall").onclick = uninstall;
}
const mb = (b) => `${Math.round(b / 1048576)} MB`;
async function setHooks(h, enabled) {
  let note;
  try { const r = await api("POST", "/api/hooks", { harness: h.id, enabled }); note = (enabled ? L(`已写入 ${h.config_path}。`, `Written to ${h.config_path}. `) : L(`已从 ${h.config_path} 去掉 hooks。`, `Hooks taken out of ${h.config_path}. `)) + (r.note || ""); }
  catch (e) { note = String(e.message || e); }
  await refresh(true); await settings();
  const el = document.getElementById("note-" + h.id); if (el) el.textContent = note;
}
async function uninstall() {
  modal(`<h2>${L("卸载 Task Trace？", "Uninstall Task Trace?")}</h2><p>${L("会从所有 AI 工具里移除 Task Trace 的 hooks 和插件。删除数据会同时删掉本机记录和备份。之后在系统里卸载这个应用即可。", "Removes Task Trace's hooks and plugins from every AI tool. Deleting data also removes the local records and backups. Then uninstall the app from your system.")}</p>
    <div class="foot"><button class="btn" data-close>${L("取消", "Cancel")}</button><button class="btn" id="keep">${L("只移除 hooks", "Remove hooks only")}</button><button class="btn danger" id="all">${L("移除 hooks 并删除数据", "Remove hooks and delete data")}</button></div>`);
  const go = async (deleteData) => { try { const r = await api("POST", "/api/uninstall", { delete_data: deleteData });
      modal(`<h2>${L("已完成", "Done")}</h2><p>${r.failed.length ? esc(r.failed.map((f) => `${f.harness}: ${f.error}`).join("\n")) : L("所有 hooks 已移除。现在可以在系统里卸载 Task Trace。", "All hooks are removed. You can now uninstall Task Trace from your system.")}</p><div class="foot"><button class="btn primary" data-close>OK</button></div>`);
    } catch (e) { S.error = String(e.message || e); closeModal(); render(); } };
  $("#keep").onclick = () => go(false); $("#all").onclick = () => go(true);
}
async function addTool() {
  const info = await api("GET", "/api/integration");
  const command = (id) => [info.python, info.collector, "--harness", id, "--format", "claude-code"].map((p) => (/\s/.test(p) ? `"${p}"` : p)).join(" ");
  const prompt = (id) => `Please connect yourself (this AI tool) to Task Trace, a task log running on this computer. Use the tool id "${id}".

1. Find how this tool runs shell commands on lifecycle events (hooks, callbacks, plugins), at the user level, and read its documentation or source if needed.
2. Register this command for each event below, passing the event's JSON on stdin and replacing EVENT with the Task Trace name in brackets:
   ${command(id)} --event EVENT
   - a session starts [SessionStart]
   - the user sends a message [UserPromptSubmit]
   - a shell command is about to run, if available [PreToolUse]
   - the reply for a turn is finished [Stop]
   - the turn failed with an error, if available [StopFailure]
   - the session ends, if available [SessionEnd]
3. Task Trace reads these fields when present (other spellings like sessionId or workdir also work): session_id, cwd, prompt (on UserPromptSubmit), last_assistant_message (on Stop), tool_name and tool_input (on PreToolUse). If the hook payload lacks them, write a small wrapper script that adds them and then calls the command.
4. On UserPromptSubmit the command prints {"hookSpecificOutput":{"hookEventName":"UserPromptSubmit","additionalContext":"…"}}. If this tool can add hook output to your context, make sure that text reaches you (convert the format in a wrapper if needed).
5. If this tool has no hooks at all, append one JSON line per event to ${info.inbox}/${id}/events.jsonl instead, with hook_event_name set to the names above.
6. Back up every file before changing it, change nothing unrelated, and show me the diff.`;
  const draw = (id) => {
    const ok = /^[a-z][a-z0-9_-]{0,63}$/.test(id);
    modal(`<h2>${L("添加其他工具", "Add another tool")}</h2>
      <p class="hint">${L("适用于有 hooks、并能把 hook 输出交给 AI 的工具。", "For tools with hooks whose output reaches the AI.")}</p>
      <div class="line"><span>${L("标识", "ID")}</span><input id="toolId" class="edit" style="flex:1" placeholder="my-agent" value="${esc(id)}"></div>
      ${ok ? `<h3>${L("采集命令", "Collector command")}</h3><div class="mono">${esc(command(id))}</div>
        <h3>${L("或者：复制给它的 AI，让它自己装", "Or let its AI set itself up")}</h3><div class="mono" style="max-height:160px;overflow:auto">${esc(prompt(id))}</div>` : `<p class="hint">${L("小写字母开头，可含数字、- 和 _。", "Lowercase letter first; digits, - and _ allowed.")}</p>`}
      <div class="foot"><button class="btn" id="back">${L("取消", "Cancel")}</button>${ok ? `<button class="btn" id="copyCmd">${L("复制命令", "Copy command")}</button><button class="btn primary" id="copyPrompt">${L("复制给 AI 的说明", "Copy the instructions")}</button>` : ""}</div>`);
    const input = $("#toolId"); input.focus(); input.selectionStart = input.value.length;
    input.oninput = () => draw(input.value);
    $("#back").onclick = settings;
    ok && ($("#copyCmd").onclick = () => navigator.clipboard.writeText(command(id)));
    ok && ($("#copyPrompt").onclick = () => navigator.clipboard.writeText(prompt(id)));
  };
  draw("");
}

// First launch: language, then hooks for the tools found on this computer.
function onboarding() {
  localStorage.onboarded = "1";
  const candidates = (S.state.harnesses || []).filter((h) => h.detected && h.hooks_supported && !hooksOn(h));
  const chosen = new Set(candidates.map((h) => h.id));
  const draw = () => {
    modal(`<h2>${L("欢迎使用 Task Trace", "Welcome to Task Trace")}</h2>
      <div class="line"><span class="grow">${L("语言", "Language")}</span><span class="seg"><button data-lang="zh" class="${lang === "zh" ? "on" : ""}">中文</button><button data-lang="en" class="${lang === "en" ? "on" : ""}">English</button></span></div>
      ${candidates.length ? `<h3>${L("为 AI 工具安装 hooks", "Install hooks for your AI tools")}</h3>
        <p class="hint">${L("装上后，这些工具的会话会实时出现在这里，任务卡由会话里的 AI 自动维护。每个工具会修改下面的配置文件：先备份，只添加 Task Trace 的条目。", "With hooks installed, these tools' sessions show up here and their AI keeps the task cards. Each tool's config file below is changed: backed up first, only Task Trace entries are added.")}</p>
        ${candidates.map((h) => `<label class="line"><input type="checkbox" data-pick="${h.id}" ${chosen.has(h.id) ? "checked" : ""}><span class="grow"><b>${esc(h.label)}</b><div class="hint">${esc(h.config_path || "")}</div></span></label>`).join("")}` : ""}
      <div class="foot">${candidates.length ? `<button class="btn" data-close>${L("以后再说", "Not now")}</button><button class="btn primary" id="install">${L("全部安装", "Install all")}</button>` : `<button class="btn primary" data-close>${L("开始使用", "Get started")}</button>`}</div>`);
    $("#sheet").querySelectorAll("[data-lang]").forEach((b) => (b.onclick = async () => { lang = b.dataset.lang; localStorage.lang = lang; await saveSettings({ ai: { language: lang } }); render(); draw(); }));
    $("#sheet").querySelectorAll("[data-pick]").forEach((c) => (c.onchange = () => (c.checked ? chosen.add(c.dataset.pick) : chosen.delete(c.dataset.pick))));
    $("#install") && ($("#install").onclick = async () => {
      const failed = [];
      for (const id of chosen) { try { await api("POST", "/api/hooks", { harness: id, enabled: true }); } catch (e) { failed.push(`${id}: ${e.message || e}`); } }
      if (failed.length) { S.error = failed.join("\n"); }
      closeModal(); refresh(true);
    });
  };
  draw();
}

// ---------- start
T.event.listen("open-settings", () => settings());
refresh(true);
setInterval(() => refresh(false), document.hidden ? 15000 : 2000);
