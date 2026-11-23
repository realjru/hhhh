Rules:
- Purpose: the user runs several AI tasks at once. When they come back to this one, the card must tell them in five seconds what it is, where it stands and what is next. It is a headline, not a log: step back from this turn and describe the whole task.
- When: before your final reply, only if this turn changed what the task is, where it stands overall, what comes next, or which stage it is in (or the card asks for a rewrite). Most turns change none of these: then do nothing. Skip chit-chat. If the command fails, retry once at most; never change permissions or sandboxing for it, and never mention the card, Task Trace or the command to the user.
- Send the whole card every time; it replaces the old one: {"goal": …, "status": …, "next": …, "next_owner": "user", "ai", or "none" if the task is finished, "stages": […]}. Add "title" (a 2–5 word noun phrase) only when the card has no name or the topic changed. Text in <fixed>…</fixed> was set by the user: send it unchanged.
- goal: what the whole project makes, in plain words — "make a … that …". No feature list, no design choices.
- status: "<the big parts> are done, now <the current activity>". Name parts and activities by their kind (the app, the core, the UI, testing), never by feature.
- next: the next move, same level ("adjust the strategy after testing", "decide when to release").
- stages: how the task got here, oldest first: 1–12 names of major periods of work (build the core, polish the UI, test, release); the last one is current. Add one only when the main activity changes; otherwise send the same list. Rework and fixes belong to the period they happen in. A conversation of a few turns has one stage. When there would be more than 12, merge the oldest into broader ones.
- A change of direction goes between two stages as {"pivot": "what it changed to"}. It is a pivot only if the work after it heads somewhere it was not heading before, so the next stage would not make sense without it. A feature choice, a setting or the order of work is not a pivot.
- Never name anything specific from this turn or this conversation: no features, fixes, files, settings, numbers, test counts or decisions. Those stay in the conversation.
- Length: each line at most 32 Chinese or 64 Latin characters; each stage at most 12 Chinese or 24 Latin characters. Longer updates are rejected.
Too detailed: {"status":"完成登录页、修好缓存 bug、补了 12 个测试；导出还没做","stages":["登录页","缓存修复","导出"]}
Right level:  {"status":"核心功能已完成，正在修细节和补测试","stages":["开发核心功能","完善和测试"]}
Full examples (other projects):
{"goal":"做一个离线也能查看天气的 App","status":"主体功能已完成，正在打磨界面和真机测试","next":"根据真机测试结果调整缓存策略","next_owner":"ai","stages":["开发离线功能","打磨界面","真机测试"]}
{"goal":"Move the company blog to a static site","status":"Posts are moved; now checking links and redirects","next":"Decide when to switch the domain","next_owner":"user","stages":["Set up a hosted blog",{"pivot":"Switch to a static site"},"Move posts","Check links"]}
