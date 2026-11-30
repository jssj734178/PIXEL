# First Claude Code session: paste this after starting `claude` in the pixel folder

Start on Opus 5.5 with `/model`. Switch to Fable with `/model fable` only if two or three rounds fail on the tree pruning, and only before 11:59 p.m. Pacific on Nov 16.

---

Enter plan mode. Read CLAUDE.md, SPEC.md, and PLAN.md in full.

We are starting M1 (the bridge). M0 is done: uv works, `llm` is installed with the Gemini plugin, and `llm -m gemini-3.8-flash` replies.

Before writing any code, give me:

1. A comparison of agent-eyes, Tarsier, and pywinauto for reading the Windows accessibility tree and performing click, type, and key actions. Cover install size, maintenance status, API fit, and risks, based on their docs and source. Recommend one.
2. The proposed file layout and the signatures for the six M1 tools: `get_focused_window`, `get_ui_tree`, `click_element`, `type_text`, `send_keys`, `open_app`.
3. The pruning rules: which elements to keep, the depth limit, how short IDs are assigned, and how you will measure token size.
4. How I will test it by hand on Notepad, Chrome, and Claude Desktop.

Stop after the plan and wait for my approval. Then implement M1 only.

Done when:
- `pixel tree` prints a pruned Notepad tree under about 500 tokens.
- Click and type by element ID work from the command line.
- The pruning unit tests pass against saved JSON fixtures.

Do not start M2.
