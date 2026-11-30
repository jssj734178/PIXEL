\# QUIRKS



\## Notepad

\- Main controls named: yes

\- Typed text readable: yes

\- Clean tree: yes

- M1 (Nov 17, 2026): Win11 Notepad is WinUI. A typical read is about 100 raw nodes and 240 to 310 estimated tokens, depending on how many tabs are open.
- A **new tab does not expose its editor** (`Document "Text editor"`) until the Notepad window has been in front at least once. Bring it forward (`pixel open notepad`), then read the tree.
- The editor supports ValuePattern, so `pixel type` sets text with no keystrokes. This **replaces** the tab's whole content.
- Tabs are TabItems named like `"name. Unmodified."`; the inner Text repeats the name and is pruned.
- `Add New Tab` and menu items activate through Invoke.
- M2 (Nov 18, 2026): Win11 Notepad can **restore earlier tabs** on launch. `pixel run` would then send those tab names and the start of the active tab's text to the model. For testing, close Notepad first and set *Settings → When Notepad starts → Start new session and discard unsaved changes* (older builds call it *Open a new window*), or keep only blank tabs. Save any unsaved tabs you want before switching, because they are discarded on the next launch.
- M2 (Nov 22, 2026): if Notepad is already running, `open_app` **focuses the existing window** instead of launching a new one. A trial started with the last trial's `*hello` window still open "passed" in 2 steps without typing. Close every Notepad window before each trial. `scripts/trial_notepad.ps1` now waits until no Notepad process is running before it starts a trial.



\## This machine

- M2 (Nov 18, 2026): **Application Control blocks the `.exe` launchers uv creates** in the venv (`pytest.exe`, `pixel.exe`, and `llm.exe` in the uv tool install), with Windows Security / Norton notifications. `python.exe` is signed and runs fine, so use the module form: `uv run python -m pytest`, `uv run python -m pixel.cli run "..."`.
- The venv lives outside OneDrive (`UV_PROJECT_ENVIRONMENT=%LOCALAPPDATA%\pixel-venv`), because OneDrive locked files in `.venv` during `uv add`.
- HTTPS is intercepted. `uv` needs `--system-certs`, and Python's httpx (used by llm-gemini) fails with `CERTIFICATE_VERIFY_FAILED` against certifi's bundle.



\## Models (Gemini free tier)

- M2 (Nov 21 to 22, 2026): `gemini-3.8-flash` answered one hand test, then failed 5 of 5 trials (60 s read timeouts and "This model is currently experiencing high demand"). `gemini-3.7-flash` failed 5 of 5 with "high demand", usually within a few seconds. The free tier of the newest Flash models can be unavailable for hours.
- `gemini-3.5-flash-lite` with `thinking_level = "minimal"` passed every trial: about 0.7 s per call and 3 steps for the Notepad task. It is the navigation model in `config.toml` for now.
- With `minimal` thinking, the lite model reports no thought-token count, so `--verbose` shows `thoughts ?`.
- The `chars_per_token = 2.5` estimate was measured on 3.8 with tree text only. On full prompts sent to the lite model it **overestimates** by about 45% (about 1,564 estimated against 1,077 actual). It errs on the safe side, so it is left as is.
- `scripts/trial_notepad.ps1` stops at the first quota, "high demand" or timeout error, so an outage costs one request instead of five.

## Models (Groq and Ollama, M3)

- Nov 22, 2026: **Groq (with a q) is not Grok**, the xAI / X model. Groq hosts open models (gpt-oss, Qwen) on its own chips.
- `llama-3.3-70b-versatile` no longer exists on Groq (404: "does not exist or you do not have access to it"). To list the models this key can use, run a short script that calls `GET https://api.groq.com/openai/v1/models`; listing uses no tokens. On Nov 22 the list had `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b` and some non-chat models.
- `openai/gpt-oss-120b` with `reasoning_effort = "low"` passed the Notepad task at about 0.6 s per call. llm's built-in Chat class only offers `reasoning_effort` when it is built with `reasoning=True`, so its provider table needs `reasoning = true`.
- Ollama `qwen2.5:7b` (5.2 GB) does not fit entirely in the RTX 4050's 6 GB: `ollama ps` shows 18%/82% CPU/GPU. It still runs at about 4 s per step, plus about 6 s more on the first call while the model loads. The context is 4096 by default, so no `OLLAMA_CONTEXT_LENGTH` setting is needed.
- With Ollama not running, each connection attempt to `localhost:11434` took 4 to 6 s before failing, probably because Windows tries IPv6 first. `config.toml` now uses `127.0.0.1`; not yet re-tested with Ollama off.
- Groq free tier (Nov 24, 2026): `openai/gpt-oss-120b` hit its tokens-per-minute limit (429) after about 6 calls in 10 s (~1.7k tokens each). The chain then drops Groq for the rest of the run.
- llm writes the key to `keys.json` with `llm keys set groq`. Run it in a normal PowerShell window: Claude Code's `!` prefix can't take the hidden paste.



\## Chrome

\- Main controls named: yes

\- Page text readable: yes

\- Clean tree: yes

- M1 (Nov 17, 2026): the first UIA read of a Chrome window returned only the browser frame (48 nodes). Later reads returned the page too (484 nodes). Chrome likely turns on web accessibility only after a UIA client asks. If a first read looks sparse, read again.
- Chrome's IsOffscreen is accurate: content scrolled out of the viewport is flagged and pruned. On a long page most nodes are offscreen, so the pruned tree shows only what is visible (about 280 tokens on a test page).
- Page structure stays within 12 levels on the pages tried; no depth cut.
- M4 (Nov 24, 2026), first D2L trials (0/5):
  - **D2L nests deeper than 12 levels.** After expanding "Select a course...", the course list was below the depth cut ("… deeper content not shown"), so the model had nothing to click. `[apps.chrome] max_depth = 30` now (per-app depth).
  - **Closing PIXEL's Chrome logs you out of D2L.** The SSO session cookies don't survive a browser close. In trial 1, qwen2.5:7b reused a stale ID that had become the tab's Close button and closed the only tab, and trials 2–5 landed on the login page. Now: `hide_close = true` drops the window and tab Close buttons from the Chrome tree, and ctrl+w / ctrl+shift+w / ctrl+f4 / alt+f4 are refused. Also set Settings > On startup > "Continue where you left off" in PIXEL's profile.
  - On the login page every model called `ask_user` to have the user log in, which is correct. None tried to enter credentials.
  - Verified live: CDP `SystemInfo.getProcessInfo` gives the browser PID, and `os.startfile(exe, arguments=...)` starts Chrome with the profile and port flags.
- M4 (Nov 24, 2026), second D2L trials (0/5):
  - With depth 30, the expanded course menu showed up: about 104 lines and about 2,300 tokens, well over the 500-token target. Every model picked the right link, `Hyperlink 'COMPSCI 2C03:Data Structures and Algorithms - COMPSCI_2C03_<prof>_<term>'`; the course code and professor suffix didn't confuse it.
  - Every click on it failed as "stale ID". The click re-reads the window to find the element, and that re-read still used the global depth of 12, so the link was never found. Fixed: `actions.depth_for()` is used by both reads.
  - Models repeated the same failing call up to 10 times in a row, despite the system-prompt rule.
  - Gemini (`gemini-3.5-flash-lite`) returned "You exceeded your current quota" in trial 5, after about 50 calls that day. Groq's TPM limit (429) and Ollama took over. Ollama looped, and once typed a made-up D2L URL.
- M4 (Nov 29, 2026), third D2L trials (stopped after 1 trial plus a redo):
  - **Right after a navigation, Chrome's tree has no web page.** The tree is just the browser frame (about 37 raw nodes, 13 IDs, no `Document`) and stays like that across several reads. The page appeared a few seconds later. Settle now keeps reading a Chrome window until a `Document` shows up, for up to `page_wait` (8 s). See PROBLEMS.md #35.
  - The depth fix works: the 2C03 link (`Hyperlink`, Invoke pattern) opened the course homepage, titled "Homepage - COMPSCI 2C03:Data Structures and Algorithms".
  - "Continue where you left off" kept the D2L login after PIXEL's Chrome was closed and reopened days later.
  - Gemini returned a quota error after 15 calls in about 32 s, most likely a per-minute limit (PROBLEMS.md #36).
- M4 (Nov 30, 2026), fourth D2L trials: **5/5 passed.**
  - The happy path is 7 steps.
  - `about:blank` has no `Document`, so step 1 waits the full `page_wait` (PROBLEMS.md #39).
  - D2L's "Content" link lands on the course's first content module ("Course Outline - …"), with a `/d2l/le/content/` URL.
  - A logged-out start was recovered through "Login with Office 365" SSO (#41).
  - After the trial script reset the tabs over CDP, PowerShell was briefly in front, and the first `send_keys` was refused by the foreground guard. The model recovered with `open_app`.



\## Claude Desktop

\- Main controls named: yes

\- Reply text readable: yes

\- Clean tree: yes

- M1 (Nov 17, 2026): **UIA sees only the window frame** (15 raw nodes: title plus Minimize, Restore and Close). The app content is a set of empty Chromium "View" panes, and there is no web-content child window. This held on repeated reads and after an MSAA `AccessibleObjectFromWindow` request. Unlike Chrome, the app does not turn on accessibility when a client asks. The M0 result (named controls) probably came from a tool that switched accessibility on another way.
- Likely fix, untested: start the app with Chromium's `--force-renderer-accessibility`. It is a Store (MSIX) app at `C:\Program Files\WindowsApps\Claude_<version>_x64__pzs8sxrjxfjjc\app\claude.exe`, so arguments have to go through `IApplicationActivationManager::ActivateApplication` with the app ID `Claude_pzs8sxrjxfjjc!Claude`. The exe cannot be launched by path, and the folder changes with every update.
- `config.toml` launches it with `shell:AppsFolder\Claude_pzs8sxrjxfjjc!Claude`.



