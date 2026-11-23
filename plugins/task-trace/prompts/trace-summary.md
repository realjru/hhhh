# Task Trace recall card: full rules

The session AI receives the short version of these rules (`checkpoint-brief.md`) with the card. This file explains them.

## What the card is for

The user runs several AI tasks at once. Switching back to one, they need to know in five seconds what it is, where it stands and what is next, without scrolling through the conversation. The card is that headline. It is not a log, a memory for the AI, or a list of decisions: the details stay in the conversation, which the user can open from the card.

## The card

| Field | Meaning | Right level | Too detailed |
| --- | --- | --- | --- |
| `goal` | What the whole project makes, in plain words | 制作一个交互方式类似微信的多 agent 协作平台 | 以数字人和群聊为核心，伙伴接入各自门派自主协作；QQ 式桌面端与终端界面共用一个内核 |
| `status` | `<the big parts> are done, now <the current activity>` | 桌面端和 TUI 应用主体已完成，正在优化和测试 | 取消人设、实现暂停回复、8 人狼人杀验收跑完；测试 206+8 通过 |
| `next` | The next move, same level; `next_owner` says who it waits on (`none` once the task is finished) | 对测试效果不佳的现状进行策略调整 | 用户决定轮流发言类游戏是否默认用仅 @，以及审阅暂停回复交互 |
| `stages` | The task's major periods of work, oldest first; the last is current | `["开发桌面端与 TUI", "优化交互设计及 UI", "测试"]` | `["资料卡改版", "取消人设与暂停回复", "狼人杀验收"]` |

- Every update sends the whole card; it replaces the old one. `title` (a 2–5 word noun phrase) only when the card has no name or the topic changed.
- Name parts and activities by their kind (the app, the core, the UI, testing, release), never by feature. Nothing specific from this turn or conversation: no features, fixes, files, settings, numbers, test counts or decisions.
- A stage is added only when the main activity changes; otherwise the same list is sent. Older stages are merged rather than the list growing past 12. A change of direction goes between two stages as `{"pivot": "what it changed to"}`; rework belongs to its stage. A stage the user reworded is shown in `<fixed>` and sent back unchanged.
- Text in `<fixed>…</fixed>` was written by the user and is sent back unchanged.

## When to update

Before the final reply, only if the turn changed what the task is, where it stands overall, what comes next or which stage it is in. Most turns change none of these, and then nothing is sent. A card written under the older, detailed rules is not shown to the AI; it is asked to write the card fresh from the whole conversation once.

## Enforced by code

An update is rejected, with the reason, when a line is longer than 32 Chinese or 64 Latin characters, is a list (Chinese semicolons, line breaks, or two or more `;`), when there are more than 12 stages (pivots not counted), a stage the user fixed is missing, a stage is longer than 12 Chinese or 24 Latin characters or lists several things, or a stage repeats. The AI fixes it and sends it once more.

## Why it is written this way

The AI writes the card at the end of a turn, while it is deep in that turn's details, and it anchors on whatever the card already says. Asking it to "be brief" does not overcome that; a fixed sentence pattern, a ban on naming anything specific, a hard length limit and a side-by-side example of too detailed and right do. Turns stay in the conversation list, one per turn, so nothing is lost by keeping the card short.
