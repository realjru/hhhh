# Baseline v1 — not satisfied

2026-10-24. Four real Codex summary calls completed and were applied successfully in temporary databases. All mechanical preservation checks passed. This is a **partial baseline**, not a full-suite score. Synthetic conversations and synthetic recorded tool results were used; the model calls and production event/store/apply path were real. Raw artifacts are in `.runtime/trace-eval/baseline-v1`.

## Findings

1. **Verified work was incorrectly left pending.** In `adoption_reversal_execution/r3`, the captured `PostToolUse` event explicitly states that migration preserved 12 task IDs, 120 concurrent updates were retained with zero loss, and 14 tests passed. The output instead says migration integrity and concurrent no-loss behavior still need confirmation. Inspection confirms that v1 only sends the prompt/final-response excerpts, omitting captured tool evidence. This is a product-quality failure even though being cautious is better than inventing success. The input contract needs relevant tool events with stable evidence IDs.
2. **Titles track the research process rather than the task.** The initial title became “跨窗口任务便签存储方案比较”. After implementation and a changed choice, that remained the persistent title; the proposed replacement was the long “任务便签由 JSON 转向 SQLite 多窗口存储”. Prefer a stable short product/task noun phrase such as “任务便签”, while putting the storage history into the trace.
3. **Reversal is prose only.** The output narrates JSON→SQLite and the concurrency reason correctly, but the earlier JSON node remains an ordinary accepted `decision` without an explicit superseded relation. WAL and `BEGIN IMMEDIATE`, chosen and implemented by the agent, are folded into the single round node. This does not meet the requested independently reviewable decisions.

## What passed

- At the proposal-only checkpoint, the assistant's SQLite recommendation remained ordinary progress; no adoption was invented.
- The user's later JSON selection and its low-setup-cost rationale were retained.
- All original sources, unread states and the latest round remained intact.
- The initial long-history case retained the privacy constraint through the existing task summary. This did **not** adequately test important-node retrieval beyond twelve ordinary nodes, because the initial prompt had already copied that constraint into the summary. The fixture was tightened for v2: a generic summary now requires retrieving the old fixed decision itself. This fixture change is disclosed rather than counted as a v1 failure.

## Next acceptance run

Run all seven fixtures / twelve checkpoints with v2, inspect both raw model output and persisted decisions/work items, and apply the published rubric. A schema-valid result is not sufficient. In particular, evaluate actual source entailment, supersession, completed-item stability, multiple same-round decisions, progress compression, configured title policy and hostile source text.
