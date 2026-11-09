# Round 3 — long-window stress passed; final assessment satisfied

2026-10-24. One additional real model request exercised 38 conversational rounds. The first round contained a fixed local-only/no-cloud decision with a customer-contract reason; it was outside the current 32-node ordinary-progress window.

The actual input contained 33 nodes: the most recent 32 plus the old fixed decision. Five ordinary progress nodes were explicitly omitted. The output still named the local-only constraint and customer-contract reason, and treated the new cross-device idea as discussion rather than adoption or implementation.

The result applied successfully. All 38 sources and exact read states survived, the fixed node retained its exact contents, and the latest round remained separate. The 24 repetitive style-check rounds merged into one progress node; the persisted task retained 15 nodes overall. The title was the short “本地任务恢复卡”. Raw evidence: `.runtime/trace-eval/round-3-window-stress/long_history_decision/r14.json`.

After the core added chronological evidence validation and decision ordering, all thirteen round-2 outputs plus this stress output were replayed against the current `validate_records`: **14/14 accepted**, with no new model calls. This replay validates compatibility of the saved outputs; it is not represented as another live model evaluation.

**Final assessment: satisfied, 96/100, zero observed hard failures in the accepted suite.** This retains the full-suite score from round 2 and adds the missing long-window boundary check. Across baseline, failed iteration, repaired full suite and stress test, 30 actual model calls were reviewed. Native rendering and real host hook activation are separate integration checks owned by the main task.
