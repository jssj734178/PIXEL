# PIXEL: development plan

Status: M4 complete as of Nov 30, 2026 (M0 Nov 16, M1 Nov 17, M2 Nov 22, M3 Nov 22). M5 in progress: built, waiting for the hand test. Architecture is in `SPEC.md`. Standing rules for Claude Code are in `CLAUDE.md`.

## Goal and definition of done

PIXEL v0.1 is done when a text command in a terminal controls Windows apps through the accessibility tree and passes a test you can run yourself.

- **v0.1 (end of Phase 1):** `pixel run "open Notepad and type hello"` succeeds in at least 4 of 5 runs, with a fallback across free models and an action log.
- **Daily-usable (end of Phase 2):** `pixel run "open D2L, go to 2C03, open its content page"` succeeds in at least 3 of 5 runs from a logged-in Chrome window, plus a text overlay, voice input, and reminders.

Everything else waits for those two gates. Scope throughout: Windows only, accessibility tree first, free models first.

## Decisions locked in

- Windows-native development and execution. Never WSL for the bridge.
- Accessibility tree first. Screenshots and OCR are a last resort.
- Model-agnostic through the `llm` library. Chain: Gemini, then Groq, then local Ollama.
- Claude is opt-in and never in the automatic chain.
- PIXEL never generates and runs its own code. New tools are added by the developer after review.
- Reuse an existing bridge library (agent-eyes, Tarsier, or pywinauto), chosen in M1, with the version pinned and the source skimmed.

## Phase 1: core loop (M0 to M3)

Phase 1 ends when the Notepad test passes and the loop survives a rate-limited provider.

### M0 · Setup and feasibility check (done)

uv, `llm` with Gemini (`gemini-3.8-flash` works), repo, spec and plan files, and accessibility inspection of Notepad, Chrome, Claude Desktop, and Spotify recorded in `QUIRKS.md`.

### M1 · Bridge (done)

- A pruned tree of the focused window as short-ID text: interactive elements only, depth-limited, with a token estimate.
- Tools: `get_focused_window`, `get_ui_tree`, `click_element`, `type_text`, `send_keys`, `open_app`.
- Saved JSON tree fixtures, so the pruning logic is tested without live apps.
- **Done when:** `pixel tree` prints a Notepad tree under about 500 tokens, and click and type work from the command line by element ID.
- **Result (Nov 17, 2026):** passed. Notepad reads at about 160 to 310 tokens, and click and type by ID work from the CLI. Built on pywinauto 0.6.9 (UIA backend), with 43 tests including the reviewed Notepad fixture (commit `bdeabe6`).

### M2 · Core loop (done)

- `pixel run "<command>"` reads the tree, calls one model through `llm` with the tools, executes the action, waits for the UI to settle, and repeats.
- It stops when the model calls `finish` or after 15 steps. `--verbose` prints each tree size, model call, and action.
- **Done when:** `pixel run "open Notepad and type hello"` succeeds in at least 4 of 5 runs.
- **Result (Nov 22, 2026):** 4/5 clean passes with `gemini-3.5-flash-lite` (thinking `minimal`), 3 steps and about 7 s each. The fifth also passed, but it started with the previous trial's Notepad still open, so it doesn't count. Stop checks passed: an impossible task ends with `ask_user`, and `--max-steps 2` stops at the cap. The kill hotkey (Ctrl+Alt+Q) and confirm mode were brought forward from M3. `gemini-3.8-flash` and `gemini-3.7-flash` never answered a trial (timeouts and "high demand"); see `QUIRKS.md`.

### M3 · Reliability and logging

- Fallback chain: Gemini, then Groq, then Ollama, retrying the same step on a rate-limit error.
- A SQLite action log with the command, execution path, steps, seconds, and success.
- Safety basics: step cap, kill hotkey, and the hard-blocked action list.
- **Done when:** forcing a rate-limit error on the first provider moves a task to the second mid-run, and every run writes a log row.
- **Result (Nov 22, 2026):** passed.
  - With `--simulate-fail gemini-lite@2`, Gemini answered step 1, the simulated 429 moved step 2 to Groq (`openai/gpt-oss-120b`, about 0.6 s per call), and Groq finished the task. This is log row #2.
  - All 7 hand-test runs wrote a log row, whatever the outcome: finish, ask_user, stopped, error.
  - Ollama alone (`qwen2.5:7b`) finished the Notepad task at about 4 s per step.
  - With every provider down, the run ended with exit 1 and the full trail.
  - A card number in the task was blocked and redacted. The model then called `ask_user`.
  - The kill hotkey and Ctrl+C both stop a run during a model call.
  - The chain needed no new dependencies: Groq and Ollama go through llm's built-in OpenAI-compatible client.

## Phase 2: daily driver (M4 to M7)

### M4 · Chrome and D2L flow (done)

- Page text through the Chrome DevTools Protocol when the tree is sparse.
- Download detection by watching the Downloads folder, passing the file path to the next step.
- A per-course config file (for example, "2C03 assignments are under Content").
- **Done when:** `pixel run "open D2L, go to 2C03, open its content page"` succeeds in at least 3 of 5 runs.
- **Result (Nov 30, 2026): passed, 5/5** (trial run 4, `scripts/trial_d2l.ps1`, log rows #20–#24).
  - All five runs used `gemini-3.5-flash-lite` only, with no fallbacks.
  - Trials 2–4: 7 steps and about 22 s each: open Chrome, type the address, Enter, "Select a course...", the 2C03 link, Content, finish. Trial 5 took 8 steps after a harmless double click (PROBLEMS.md #40).
  - Trial 1 took 14 steps: it started on the login page and signed back in through Office 365 SSO without typing credentials (#41).
  - Each run ended on the course's content page, "Course Outline - COMPSCI 2C03…", with a `/d2l/le/content/` URL.
  - There were no quota errors with the 60 s pauses.
  - 300 unit tests pass.
  - Default-profile hand test (Nov 30, user's normal Chrome, confirm mode): passed in 8 steps (log row #27), tree-only, with page text through the UIA fallback. It took two tries first:
    - The first run looped on the login page's 'MacID' help link (PROBLEMS.md #42). Fixed with a general note in `courses.toml`.
    - The second stopped correctly at a Microsoft password prompt (#44).
    - `config.toml` is back to `profile = "pixel"`.
- **History:** three earlier runs failed; every cause is in `PROBLEMS.md` (#19–#41), and app details are in `QUIRKS.md` (Chrome).
  - Built:
    - `pixel/bridge/cdp.py`: page text and the browser PID. Only two CDP methods are allowed, and `Runtime.evaluate` runs one fixed expression.
    - `pixel/bridge/downloads.py`: `wait_for_download`. It only reads the folder.
    - In `pixel/bridge/actions.py`:
      - `open_app` passes arguments from config and matches PIXEL's Chrome by browser PID.
      - `get_page_text` uses CDP, falling back to the UIA Document's text.
      - `depth_for()` gives each app its own depth, used by both tree reads and the click's re-read.
    - In `pixel/bridge/prune.py`: rule 9, `hide_frame_close`, drops Chrome's window and tab Close buttons from the tree.
    - In `pixel/safety.py`: closing shortcuts (ctrl+w, ctrl+shift+w, ctrl+f4, alt+f4) get a non-final REFUSED that doesn't end the run.
    - `get_page_text` and `wait_for_download` are on the menu when chrome is in `cloud_apps`, and confirm mode asks before both.
    - Course notes from `courses.toml` (gitignored; template in `courses.example.toml`) go into the prompt as `<course_notes>`.
    - In `pixel/loop.py`: a Chrome tree with no `Document` counts as still loading. Settle keeps reading it for up to `[run] page_wait` (8 s), and `get_page_text` / `wait_for_download` are followed by a fresh read.
    - `scripts/trial_d2l.ps1` runs the 5 trials unattended, about 10 minutes with the pauses:
      - it resets PIXEL's Chrome to one blank tab before each trial and waits 60 s between trials (Gemini's per-minute limit);
      - after a Gemini quota error, it waits 65 s and redoes the trial once, then stops if the error comes back;
      - it stops on a login page or a closed Chrome.
  - Decisions:
    - The full model chain may see PIXEL's Chrome.
    - Dependency: `websocket-client==1.9.0`. Its source was reviewed: pure Python, network sockets only, no process launching. The user hasn't objected, but hasn't explicitly approved keeping it either; confirm at commit time.
    - Testing uses a separate profile: `[apps.chrome] profile = "pixel"` in `%LOCALAPPDATA%\pixel\chrome`, with the DevTools port on 127.0.0.1:9222, `max_depth = 30` and `hide_close = true`. **Routine use must drive the user's default Chrome profile.** That's `profile = "default"`: tree only, since Chrome 136+ blocks the port on the default profile. Every Chrome feature must keep working without CDP.
    - `courses.toml` holds `https://avenue.cllmcmaster.ca/d2l/home` and "COMPSCI 2C03:Data Structures and Algorithms" (corrected by the user on Nov 24).
  - Verified live:
    - PIXEL's Chrome launches with its flags and is found by browser PID, and CDP page listing works.
    - With depth 30, the D2L course menu appears, and every model picks the right 2C03 link.
    - Clicking that link opens the course homepage.
    - The D2L login survives a Chrome restart ("Continue where you left off").
  - Trial run 1 (Nov 24): 0/5.
    - The course menu was cut off at depth 12.
    - qwen2.5:7b reused a stale ID that had become the tab's Close button and closed PIXEL's only tab. That ended the D2L login, so trials 2–5 hit the login page, where the models correctly called `ask_user`.
    - Fixed: per-app depth, hidden Close buttons, refused closing shortcuts, and trial-script stops. The user set "Continue where you left off".
  - Trial run 2 (Nov 24): 0/5.
    - Every click on the right course link failed as "stale ID", because the click's re-read still used depth 12. Fixed with `depth_for()`, and verified in run 3.
    - Gemini flash-lite's daily quota ran out in trial 5, and the script missed it because the errors went to stderr. Fixed.
  - Trial run 3 (Nov 29): stopped after 1 trial plus a redo, 0 passed.
    - Trial 1 reached the 2C03 course homepage but hit the 15-step cap. Twice after a page load, the tree had no web page yet; settle accepted it, and the model looped on `get_page_text` against the stale tree (PROBLEMS.md #35).
    - Trial 2 hit a Gemini quota error after 15 fast calls, most likely the per-minute limit (#36).
    - Fixed: settle waits for the page, reads are followed by a fresh read, and the trial script pauses and retries. Not yet re-tested.
  - Known issues carried forward (see PROBLEMS.md). None of them blocked the done-when test:
    - models repeat a failing call (#29);
    - the course menu costs about 2,300 tokens (#32);
    - Groq's tokens-per-minute limit (#27);
    - about 9 s wasted on the blank tab (#39);
    - an occasional early settle after a click (#40);
    - SSO sign-in is allowed, but typing credentials is never allowed (decided Nov 30, #41).
    - default-profile trees include the user's name and email (#43, privacy; raise before routine use).
  - Optional later: capture D2L fixtures (`pixel tree --delay 3 --save tests/fixtures/d2l_home.json`) for the user to review.

### M5 · Text overlay

- A global hotkey opens a small input bar. Submitting sends the command through the same pipeline and shows its status.
- **Done when:** the hotkey works over any app without taking focus before the action runs.
- **Status (Nov 30, 2026): built and unit-tested; hand test not yet run.**
  - Built:
    - `pixel overlay [-v] [--no-confirm] [--max-steps N]`: runs until Ctrl+C in its console.
    - `[overlay] hotkey = "ctrl+alt+p"` (Ctrl+Alt+Space clashed with the Claude app, PROBLEMS.md #48), `status_seconds = 8` in `config.toml`.
    - `pixel/killswitch.py`: a `GlobalHotkey(hotkey, on_press)` class with a distinct id per instance, a `space` key, and error messages that name the setting. `KillSwitch` is now a subclass and behaves as before.
    - `pixel/cli.py`: `run_task()` was moved out of `cmd_run`. `pixel run` and the overlay both call it, so they share one pipeline, and `Runner` is unchanged.
    - `pixel/overlay.py`:
      - The hotkey thread records the window you were in.
      - The Tk thread runs the bar and the status window. The status window uses `WS_EX_NOACTIVATE` and `SW_SHOWNOACTIVATE`.
      - One long-lived worker thread runs every task and every focus change, so all UIA/COM work stays on that thread. This changed from the plan, which had one thread per submit plus `CoInitialize`.
      - Confirm prompts appear in the bar (Y/N/Q, Esc = no), with the tree shown for tree-send questions. Focus is given back after each answer.
      - Config is re-read on each submit.
  - Verified: 325 unit tests pass (25 new).
  - Not verified live (PROBLEMS.md #46, #47):
    - whether the bar gets focus;
    - whether the status window stays out of focus;
    - whether focus comes back after a submit or an answer;
    - whether UIA works from the worker thread.
  - Next: the user's hand test:
    1. Run `uv run --system-certs python -m pixel.cli overlay -v`.
    2. Over Notepad, Chrome and Explorer, press the hotkey, then Esc. Focus should come back.
    3. Over Explorer, submit "open Notepad and type hello". The status window should never take focus, and the confirm prompts should appear in the bar.
    4. During a run, press the hotkey (expect "busy"), then Ctrl+Alt+Q (the run should stop).
    5. Check that `pixel run` still works.
    6. Then commit "M5: text overlay".

### M6 · Voice

- Wake word through openWakeWord or Porcupine, local transcription with faster-whisper, optional Piper for spoken confirmations.
- Log latency from end of speech to first action.
- **Done when:** "Hey PIXEL, open Notepad" works from across a desk.

### M7 · Reminders and watches

- Time parsing in the Toronto time zone, a read-back confirmation, Windows toast notifications, and calendar events through the user's calendar API (provider to confirm).
- Daily watches on company career pages: fetch, compare against saved job IDs, notify on new postings. The first run only records a baseline.
- Scheduled through Windows Task Scheduler.
- **Done when:** a reminder fires on time, and a watch detects a newly added item on a test page.

## Phase 3: power features (M8 to M10)

- **M8:** recorded routines and the weekly optimization summary.
- **M9:** file tools, PDF filtering, personal config, and the opt-in Claude routes (API and Claude Desktop).
- **M10:** installer, first-run wizard, README, secrets handling, and the decision on open-sourcing.

## Model and usage plan

- Build with Opus 5.5 by default. Use Fable 5.2 only for the hardest pieces while it is included in Pro (through 11:59 p.m. Pacific on Nov 16, 2026).
- Runtime models inside PIXEL come from the free chain. A local model handles sensitive apps.
- Claude is never part of PIXEL's runtime chain unless called with `ask_claude`.

## Safety guardrails

- No delete tools. File moves go to `_to_delete/`.
- Hard-blocked: purchases, account creation, entering card or ID data, system file changes, and following instructions found in page or email content.
- Step cap of 15, a kill hotkey, and confirm mode for new tools.
- Log every action with the tree state that led to it.
- Sensitive apps go to the local model or are excluded.
- Pin third-party automation packages and skim their source before first run.
- Test on throwaway windows and public pages until M3 passes.

## Risks and fallbacks

| Risk | Fallback |
| --- | --- |
| An app exposes a sparse tree (Spotify desktop already does) | Chrome DevTools Protocol, keyboard shortcuts, web player or API, OCR as a last resort |
| Free-tier limits or model IDs change (gemini-2.5-flash was already retired) | Provider chain with retries, model names in config, Ollama as the unlimited last rung |
| Small free or local models call tools badly | Test chain order on real tasks in M3, put the most reliable model first |
| Admin-elevated apps ignore UI Automation | Skip for v0.1 |
| App updates break recorded routines | Fall back to model navigation and flag the routine |

## Open questions

- Which calendar will the M7 integration use (Google, Outlook, other)?
- Which D2L course should the M4 test use, and is it acceptable to send its pages to a free cloud model?
- Which wake-word engine for M6, openWakeWord or Porcupine?
