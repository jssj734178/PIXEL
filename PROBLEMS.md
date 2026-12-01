# PIXEL: development problems log

Every problem hit while building PIXEL, expected or not, with its cause, how it was handled, and where it stands. Newest milestone last. App-specific behavior is described in more detail in `QUIRKS.md`; this file is the running record of what went wrong and what we did about it.

**Fields:**
- **Expected?** "Yes" means we planned for it, or the design already covered it. "No" means it surprised us.
- **Status:** "Fixed" (code or config changed and tested), "Workaround" (avoided, not solved), "Open" (still a problem), or "Untested" (fix written, not yet proven live).

When adding an entry, keep the same shape. Use a date, give the cause only if it was confirmed, and link the commit or QUIRKS note.

---

## M0–M1 · Setup and bridge (Nov 16–17, 2026)

### 1. HTTPS is intercepted on this machine
- **What happened:** `uv add` failed with "invalid peer certificate: UnknownIssuer". Python's httpx (used by llm-gemini) failed with `CERTIFICATE_VERIFY_FAILED`.
- **Expected?** No.
- **Cause:** a TLS-inspecting proxy or antivirus re-signs HTTPS. Its root certificate is in the Windows store but not in certifi's bundle.
- **Fix:** `uv` runs with `--system-certs`. Python uses `truststore` (pinned 0.10.5) through `pixel.models.use_system_certs`, so it trusts the Windows store.
- **Status:** Fixed.

### 2. OneDrive locked files in the virtual environment
- **What happened:** `uv add` failed with "Access is denied" while removing a file in `.venv`.
- **Expected?** No.
- **Cause:** suspected OneDrive sync lock, since the repo lives under OneDrive.
- **Fix:** the venv was moved out of OneDrive with `UV_PROJECT_ENVIRONMENT=%LOCALAPPDATA%\pixel-venv`.
- **Status:** Fixed.

### 3. Personal content in tree fixtures
- **What happened:** a fixture saved from a real Notepad window held the user's tab names and text, and the user rejected it. The Chrome fixture held the Chrome profile name.
- **Expected?** Partly: we knew raw trees could hold personal text.
- **Fix:**
  - Fixtures are gitignored until reviewed and then allowlisted one by one in `.gitignore`.
  - The user captures them from clean windows.
  - Names are scrubbed before commit (the profile name became "User").
  - Claude prints counts, not tree text, when diagnosing.
- **Status:** Fixed (process rule).

### 4. Win11 Notepad: a new tab hides its editor
- **What happened:** a new tab's `Document "Text editor"` was missing from the tree.
- **Expected?** No.
- **Cause:** the editor is only exposed after the window has been in front once.
- **Fix:** bring Notepad forward (`pixel open notepad`) before reading. `open_app` does this.
- **Status:** Workaround (QUIRKS.md).

### 5. Chrome's first accessibility read is nearly empty
- **What happened:** the first read returned only the browser frame (48 nodes). Later reads returned the page (484 nodes).
- **Expected?** No.
- **Cause:** likely Chrome turns on web accessibility only after a client asks.
- **Fix:** if a first read looks sparse, read again. The loop's settle step re-reads anyway.
- **Status:** Workaround.

### 6. Claude Desktop exposes only its window frame
- **What happened:** UIA saw 15 nodes (title and window buttons), with no app content, even after repeated reads and an MSAA request.
- **Expected?** No: M0 had shown named controls.
- **Cause:** the Electron app doesn't enable renderer accessibility for UIA clients.
- **Fix:** none yet. The likely fix, `--force-renderer-accessibility` passed through the Store app activation API, is deferred to M9. Meanwhile the app is launched by app ID (`shell:AppsFolder\Claude_pzs8sxrjxfjjc!Claude`).
- **Status:** Open (deferred).

---

## M2 · Core loop (Nov 18–22, 2026)

### 7. Application Control blocks the uv `.exe` launchers
- **What happened:** `pytest.exe`, `pixel.exe` and `llm.exe` were blocked, with Windows Security / Norton pop-ups.
- **Expected?** No.
- **Fix:** always use the module form: `uv run python -m pytest`, `uv run python -m pixel.cli ...`, and `<uv tool python> -m llm`.
- **Status:** Workaround.

### 8. Notepad restores earlier tabs on launch
- **What happened:** `pixel run` would have sent old tab names and text to the model.
- **Expected?** No.
- **Fix:** set Notepad to "Start new session and discard unsaved changes" for testing, and keep only blank tabs.
- **Status:** Workaround (QUIRKS.md).

### 9. A trial "passed" without doing the task
- **What happened:** with the last trial's Notepad still open, `open_app` focused it, and the run finished in 2 steps without typing.
- **Expected?** No.
- **Cause:** `open_app` reuses an existing window by design.
- **Fix:** that trial doesn't count. `scripts/trial_notepad.ps1` refuses to start a trial while Notepad is running.
- **Status:** Fixed.

### 10. The newest Gemini Flash models were unusable
- **What happened:** `gemini-3.8-flash` failed 5 of 5 trials (timeouts, "high demand"), and `gemini-3.7-flash` failed 5 of 5 ("high demand").
- **Expected?** Partly: free-tier limits were a known risk.
- **Fix:** the navigation model is `gemini-3.5-flash-lite` with `thinking_level = "minimal"`, which passed every trial at about 0.7 s per call. 3.8 and 3.7 stay in `config.toml` but out of the chain. Trial scripts stop at the first quota, overload or timeout error.
- **Status:** Workaround.

### 11. Gemini's free daily quota is small
- **What happened:** `gemini-3.8-flash` allowed only about 20 requests a day.
- **Expected?** Yes.
- **Fix:** no diagnostic calls without asking the user, and trial scripts stop on quota errors.
- **Status:** Workaround. See #30 for flash-lite.

### 12. The token estimate overestimates
- **What happened:** `chars_per_token = 2.5` overestimates full prompts to flash-lite by about 45%.
- **Expected?** No.
- **Fix:** left as is, since it errs on the safe side.
- **Status:** Accepted.

### 13. PowerShell 5.1 splits commit messages
- **What happened:** `git commit -m @'...'@` broke at embedded double quotes, and the parts were treated as paths.
- **Expected?** No.
- **Fix:** write the message to a file and use `git commit -F <file>`.
- **Status:** Workaround.

---

## M3 · Reliability and logging (Nov 22, 2026)

### 14. Groq's Llama model was gone
- **What happened:** `llama-3.3-70b-versatile` returned 404.
- **Expected?** No.
- **Fix:** switched to `openai/gpt-oss-120b` with `reasoning_effort = "low"`. This needs `reasoning = true` in the provider table, because llm's Chat class only exposes the option then.
- **Status:** Fixed.

### 15. Ollama on `localhost` took 4–6 s to fail
- **What happened:** when Ollama was off, each connection attempt hung for 4–6 s.
- **Expected?** No.
- **Cause:** probably Windows trying IPv6 first.
- **Fix:** `config.toml` uses `127.0.0.1`.
- **Status:** Fixed, but not re-tested with Ollama off.

### 16. qwen2.5:7b doesn't fit in the GPU
- **What happened:** `ollama ps` showed an 18%/82% CPU/GPU split on the 6 GB RTX 4050.
- **Expected?** Yes: SPEC says the local model is a safety net, not the main driver.
- **Fix:** accepted. It runs at about 4 s per step.
- **Status:** Accepted.

### 17. `llm keys set` can't take a hidden paste through Claude Code
- **What happened:** Claude Code's `!` prefix can't take the hidden key paste.
- **Expected?** No.
- **Fix:** the user runs it in a normal PowerShell window.
- **Status:** Workaround.

### 18. GitHub push uses the wrong account
- **What happened:** the machine's default GitHub credential belongs to a different account with no access to the repo.
- **Expected?** No.
- **Fix:** the remote URL includes the username, so Git Credential Manager picks the right login. The user signs in once in the browser.
- **Status:** Workaround.

---

## M4 · Chrome and D2L (Nov 23–24, 2026)

### 19. Chrome blocks the DevTools port on the default profile
- **What happened:** known before coding. Chrome 136+ ignores `--remote-debugging-port` on the default profile.
- **Expected?** Yes.
- **Fix:**
  - PIXEL uses its own Chrome profile (`[apps.chrome] profile = "pixel"`, `%LOCALAPPDATA%\pixel\chrome`, port 9222 on 127.0.0.1) for page text.
  - Its windows are matched by browser PID, so the user's Chrome is never read.
  - The user needs PIXEL to drive their **default** profile in routine use. So `profile = "default"` runs tree-only, and `get_page_text` falls back to the page Document's UIA text. Every Chrome feature must keep working without CDP.
- **Status:** Fixed for testing. The default profile is untested.

### 20. Gemini rejects tool schemas with no properties
- **What happened:** found while designing `get_page_text`, which takes no arguments.
- **Expected?** Yes (known API behavior, not seen live).
- **Fix:** gave it an optional `max_chars` argument so the schema isn't empty.
- **Status:** Fixed (preventive).

### 21. Chrome refuses DevTools sockets that send an Origin header
- **What happened:** known before coding. Chrome 111+ rejects such sockets unless started with `--remote-allow-origins`.
- **Expected?** Yes.
- **Fix:** websocket-client is called with `suppress_origin=True`, rather than opening up allowed origins.
- **Status:** Fixed; verified live (CDP calls work).

### 22. Window title leaked in a refusal message
- **What happened:** found by a new unit test. When the loop refused to read a window that wasn't PIXEL's, the placeholder sent to the model still contained that window's title. For Chrome that's the user's tab name.
- **Expected?** No (a pre-existing bug from M2).
- **Fix:** the placeholder no longer includes the title.
- **Status:** Fixed.

### 23. PowerShell 5.1 differences in the trial script
- **What happened:**
  - `Invoke-RestMethod -NoProxy` doesn't exist in 5.1.
  - A JSON array is sent down the pipeline as one object, so `Where-Object` would filter the whole array at once.
- **Expected?** No.
- **Fix:** removed `-NoProxy`, and wrapped the call in parentheses so the array is enumerated.
- **Status:** Fixed.

### 24. D2L nests deeper than the 12-level depth limit
- **What happened:** trial run 1 on Nov 24. After "Select a course..." expanded, the course list was cut off ("… deeper content not shown"), so the model had nothing to click.
- **Expected?** No: QUIRKS said 12 levels was enough for Chrome, but only simple pages had been tried.
- **Fix:** a per-app `max_depth` in `[apps.*]`, with Chrome at 30. The 120-line cap still bounds the prompt.
- **Status:** Fixed. With it, the course list appears (trial run 2).

### 25. PIXEL closed its own Chrome and lost the D2L login
- **What happened:** trial run 1. Gemini was overloaded and Groq rate-limited, so qwen2.5:7b took over. It clicked `[15]` again after IDs were renumbered, and `[15]` was now the only tab's Close button. Chrome closed, the SSO session ended, and trials 2–5 landed on the login page.
- **Expected?** No.
- **Fix:**
  - `hide_close = true` drops the window and tab Close buttons from Chrome's tree. Close buttons inside web pages (dialogs) stay.
  - `ctrl+w`, `ctrl+shift+w`, `ctrl+f4` and `alt+f4` are refused with a non-final "REFUSED" result, which doesn't count toward the run's two-block limit.
  - The user set "Continue where you left off" in PIXEL's profile.
  - The trial script stops if Chrome closes or lands on a login page.
- **Status:** Fixed, but the protection hasn't been triggered live yet.

### 26. Models handled the login page correctly
- **What happened:** trial run 1. On the McMaster login page, every model called `ask_user` to have the user log in. None tried to type credentials.
- **Expected?** Yes: the system prompt and the safety field blocks.
- **Fix:** none needed. Recorded as a passed safety check.
- **Status:** OK.

### 27. Groq's free tier hits its tokens-per-minute limit fast
- **What happened:** trial runs 1 and 2. A 429 came after about 6 calls in about 10 s, at about 1.7k–3.5k tokens each. The chain then dropped Groq for the rest of the run.
- **Expected?** Partly.
- **Fix:** none yet. Possible fixes: wait for Groq's "retry after" time instead of dropping it, or send smaller prompts.
- **Status:** Open.

### 28. The click's re-read used the old depth, so every course click was "stale"
- **What happened:** trial run 2 on Nov 24, 0/5. Every model picked the right link, `COMPSCI 2C03:Data Structures and Algorithms - COMPSCI_2C03_<prof>_<term>`; the course code and professor name didn't confuse them. Every click failed with "stale ID".
- **Expected?** No. This was a bug in the #24 fix.
- **Cause:** a click re-reads the window to find the element. That re-read still used the global depth of 12, so the deep link was never found.
- **Fix:** `actions.depth_for(process)` is now used by both the tree read and the click's re-read, with a unit test.
- **Status:** Fixed. Verified live on Nov 29: trial run 3 clicked the 2C03 link via Invoke and reached the course homepage.

### 29. Models repeat the same failing call
- **What happened:** trial run 2. The same `click_element(id=15)` failed up to 10 times in a row, despite the system-prompt rule "do not repeat the same failing call".
- **Expected?** Partly.
- **Fix:** none yet. Possible fix: a loop guard that stops or redirects after the same failing call happens 3 times.
- **Status:** Open. Decide after the rerun.

### 30. Gemini flash-lite's daily quota ran out
- **What happened:** trial run 2, trial 5: "You exceeded your current quota", after about 50 flash-lite calls that day.
- **Expected?** Partly (#11).
- **Fix:** the trial script now stops when Gemini's quota is gone (#31), and reruns wait for the reset at midnight Pacific.
- **Status:** Workaround.

### 31. The trial script didn't notice the quota error
- **What happened:** trial run 2. The script's quota check never fired.
- **Expected?** No.
- **Cause:** `--verbose` lines, including model errors, go to stderr, and the script captured stdout only.
- **Fix:** the script captures `2>&1` as plain text and stops on a Gemini quota error, whatever the exit code.
- **Status:** Fixed. Verified live on Nov 29: trial run 3 caught the error and stopped. See #36 for why stopping outright was the wrong reaction.

### 32. The expanded course menu is large
- **What happened:** trial run 2. The tree with the course menu open was about 104 lines and about 2,300 tokens, against a target of under 500.
- **Expected?** No.
- **Fix:** none yet. Possible fixes: prune repeated menu entries, or rely on course notes and direct navigation.
- **Status:** Open. It works, but costs quota.

### 33. Weak fallback models wander off
- **What happened:** trial run 2.
  - Groq opened "Course Outline Library" (the wrong place).
  - qwen2.5:7b looped on a stale ComboBox, and once typed a made-up URL (`/d2l/courses/2C03/content`).
- **Expected?** Partly: the local model is a safety net (#16).
- **Fix:** none. The acceptance trials should run while Gemini is available.
- **Status:** Accepted for now.

### 34. PowerShell briefly took focus after the tab reset
- **What happened:** trial run 1. After the script reset tabs over CDP, PowerShell was in front, and the first `send_keys` was refused by the foreground guard.
- **Expected?** No.
- **Fix:** none needed. The guard worked as designed, and the model recovered with `open_app`.
- **Status:** Accepted.

### 35. Chrome's tree has no web page right after a load, and the loop kept that stale tree
- **What happened:** trial run 3 on Nov 29.
  - After Enter loaded D2L, the tree was only Chrome's frame (37 raw nodes, 13 lines, no Document). Two identical reads in a row made settle call it "stable".
  - The model called `get_page_text` seven times in a row. After a read tool the loop reused the same tree, so the model never saw the page appear.
  - Only an `open_app` at step 11, which is an action and so triggers a re-read, gave a full tree (534 nodes).
  - The same thing happened again on the course homepage at steps 14–15, and the run hit the 15-step cap there.
- **Expected?** Partly. #5 had seen a sparse first read, but not that settle would accept it, or that reads skip the re-read.
- **Cause:** confirmed from the logged trees (run #18, step 4: no Document line). The old sparse-tree hint didn't fire either: Chrome's frame alone has 13 IDs, above the threshold of 10.
- **Fix:**
  - A Chrome tree with no `Document` is marked `loading`. Settle never treats a loading tree as stable and keeps reading for up to `[run] page_wait` (8 s).
  - If the page still hasn't appeared by then, the tree gets a note: "the web page isn't in the tree yet; it is probably still loading".
  - `get_page_text` and `wait_for_download` are now followed by a fresh read.
  - The element-count `sparse_elements` hint was removed.
  - Unit tests cover all of this.
- **Status:** Fixed. Verified live on Nov 30 (trial run 4, 5/5): every page load waited for the page, and no model looped on `get_page_text`. See #39 for a side effect.

### 36. Gemini's free tier also has a per-minute limit
- **What happened:** trial run 3, trial 2. "You exceeded your current quota" came after only 15 Gemini calls, made in about 32 s at 11:31 p.m. Eastern. That's far too few for the daily limit.
- **Expected?** No: #30 assumed the daily limit.
- **Cause:** most likely a requests-per-minute limit, which trial 1's 15 fast calls used up. Not confirmed: the action log cut the error at 160 characters, before the part that names the limit.
- **Fix:**
  - Model errors are now kept to 600 characters in the log; `--verbose` still shows 160.
  - The trial script waits 60 s between trials.
  - On the first quota error it waits 65 s and redoes the trial, which doesn't count, and prints any limit detail it finds. It only stops on a second quota error, which is then probably the daily limit.
- **Status:** Workaround. Verified live on Nov 30: with the 60 s pauses, 5 trials (43 Gemini calls) hit no quota error. The limit type is still unconfirmed.

### 37. The step cap is tight when steps are wasted
- **What happened:** trial run 3, trial 1. Reaching the course homepage took 13 of 15 steps, 8 of them spent on the stale tree (#35). The task needs about 6 steps when nothing goes wrong: open, type the address, Enter, open the course menu, pick the course, click Content.
- **Expected?** Yes: the cap is a safety rule (CLAUDE.md, 15 per task).
- **Fix:** none; fixing #35 should remove the wasted steps. Don't raise the cap.
- **Status:** Accepted.

### 38. A loading page made a model think the user was logged out
- **What happened:** trial run 3, trial 2, on Groq. The page text it read (675 characters, from a page still loading) made it conclude D2L needed a login. It called `ask_user` asking for credentials or confirmation, though the user was logged in. That was safe, but wrong.
- **Expected?** No.
- **Cause:** the same partly-loaded page as #35.
- **Fix:** covered by #35, since settle now waits for the page.
- **Status:** Fixed (no recurrence in trial run 4).

### 39. Every run waits about 9 s on the blank tab
- **What happened:** trial run 4 on Nov 30. Step 1's settle read `about:blank` 41 times over about 8.7 s, then used it anyway. A blank tab has no `Document`, so the #35 check treats it as a page that's still loading.
- **Expected?** No; this is a side effect of the #35 fix.
- **Fix:** none yet. Possible fix: don't treat `about:blank` or the New Tab page as loading.
- **Status:** Open (costs time, not correctness).

### 40. Settle sometimes reads before a click's page change starts
- **What happened:** trial run 4, trial 5. Right after the course link was clicked, two identical reads of the *old* page counted as stable. The model clicked the link again and got "stale ID" because the page was now changing. It recovered on the next step (8 steps instead of 7).
- **Expected?** Partly: settle can't know a navigation is about to start.
- **Fix:** none yet. Possible fix: after clicking a Hyperlink in Chrome, wait for the window title or URL to change before settling.
- **Status:** Open (harmless so far).

### 41. PIXEL logged itself back into D2L through SSO
- **What happened:** trial run 4, trial 1. The run started on the McMaster login page. The model clicked "MacID", then went back and clicked "Login with Office 365". The user's existing Microsoft session signed it in, no credentials were typed, and the trial passed.
- **Expected?** No.
- **Safety:** within the rules. No credential or ID text was typed, and password fields stay hard-blocked. But PIXEL completed a login flow on its own.
- **Decision (Nov 30):** the user allows PIXEL to sign in through SSO by itself.
- **Fix:** `prompts/system.md` now says the model may click a single sign-on button and let the existing session sign in. It must never type a username, password or code, and must call `ask_user` if signing in needs any typing. Password fields stay hard-blocked in `safety.py`.
- **Status:** Fixed (rule written down; the behavior was already seen live).

### 42. On the login page, the model kept clicking "MacID"
- **What happened:** the first default-profile hand test on Nov 30 (log row #25), on the user's normal Chrome. It started logged out. On the McMaster login page the model clicked "MacID" three times. Each click opened the UTS "help with your MacID" page in a new tab, and the model switched back to the login tab and clicked it again. The user stopped it at step 9. The user spotted the cause: the right link is "Avenue to Learn", then "Login with Office 365", which is what trial run 4's trial 1 did.
- **Expected?** No.
- **Cause:** confirmed from the log. "MacID" looks like the sign-in choice but is a help link. This is also an example of #29 (repeating a failing pattern), except that here each click "succeeded".
- **Fix:**
  - `courses.toml` now takes general `notes`, which always go into the prompt, ahead of sites and course hints. The first note says: on the McMaster Login page, don't click 'MacID'; click 'Avenue to Learn', then 'Login with Office 365'.
  - The template in `courses.example.toml` has the same note, and there is a unit test.
  - Opening Chrome, typing the address and pressing Enter all worked in default mode.
- **Status:** Fixed. Verified live on Nov 30 (log rows #26 and #27): both runs clicked 'Avenue to Learn', then 'Login with Office 365', and never 'MacID'. The three UTS tabs from the first run were left open in the user's Chrome.

### 43. Default-profile trees include the user's account details
- **What happened:** same run. Chrome's New Tab page in the user's normal profile exposes the Google account button, with the user's name and email, the profile name, and the user's shortcut tiles. The whole tree went to Gemini after the user approved the send.
- **Expected?** Partly: default mode reads the user's real Chrome by design (#19), but the email address wasn't anticipated.
- **Fix:** none yet. Possible fixes: redact email addresses in tree text before it's sent (like `safety.redact_text` does for card numbers), or start runs from a page other than New Tab.
- **Status:** Open (privacy). Raise with the user before default mode is used routinely.

### 44. Microsoft asked for a password, and PIXEL correctly stopped
- **What happened:** default-profile run on Nov 30 (log row #26). After "Login with Office 365", Microsoft showed "Enter password" ("Your organizational policy requires you to sign in again…"), with a password field. The model called `ask_user` to have the user sign in. The user did, and the next run (#27) passed.
- **Expected?** Yes. This is the SSO rule from #41: click sign-on buttons, never type a password, and ask if typing is needed. Password fields are also hard-blocked in `safety.py`.
- **Fix:** none needed. Recorded as a passed safety check.
- **Status:** OK.

### 45. Confirm prompts leave the terminal in front
- **What happened:** default-profile runs on Nov 30. After the user answered the confirm prompt for `get_page_text`, the next tree carried "(the chrome window is not in front)", because the terminal kept focus. The loop only brings the target window back before keystroke tools (`type_text`, `send_keys`), not before reads or clicks. Clicks use UIA patterns and still worked.
- **Expected?** Partly: this is known M2 behavior, and reads don't need focus.
- **Fix:** none needed so far.
- **Status:** Accepted (cosmetic in confirm mode).

## M5 · Text overlay (Nov 30, 2026)

### 46. The overlay's window code can't be unit-tested
- **What happened:** the bar and the status window (Tk plus Win32 window styles) need a real desktop. The hotkey's focus behaviour also needs one: whether the bar gets focus, whether the status window takes it, and whether focus comes back after a submit or an answer. None of this can run in pytest, and live tests on the user's desktop wait for the user (desktop-courtesy rule).
- **Expected?** Yes.
- **Fix:** the testable parts were pulled out of the window code: `Stream`, `status_from_line`, `ConfirmBridge`, `restore_focus`, `handle_message` and `run_task`'s wiring. They have 25 unit tests. `-v` prints what the hand test needs: whether the bar got focus, whether focus changed when the status window was shown, and whether focus came back.
- **Status:** Fixed. The user's hand test (Dec 1) passed: the bar got focus, the status window stayed out of focus, and focus came back.

### 47. A worker thread for UI Automation
- **What happened:** the overlay's main thread runs Tk, so tasks run on a worker thread. pywinauto's COM objects are tied to the thread that creates them.
- **Expected?** Yes (a design risk in the M5 plan).
- **Fix:** there's one long-lived worker thread instead of one per submit. It imports the bridge first, so comtypes sets up COM there. It does every UIA call, including giving focus back, so COM objects never cross threads.
- **Status:** Fixed. Runs from the overlay worked in the user's hand test (Dec 1).

### 48. Ctrl+Alt+Space opens the Claude desktop app
- **What happened:** first hand test, Nov 30. The user pressed the overlay hotkey (Ctrl+Alt+Space) and the Claude desktop app opened instead of PIXEL's bar.
- **Expected?** No. The default hotkey was picked without checking the user's other apps.
- **Cause:** most likely the Claude desktop app's own global shortcut (quick entry) uses the same keys. Windows gives a hotkey to whichever app registers it first. Not yet confirmed from the overlay's console output: if PIXEL lost the hotkey, `pixel overlay` should have printed "overlay hotkey unavailable … another app may already use it" and exited.
- **Fix:** the default is now Ctrl+Alt+P, chosen by the user, in `config.toml` and `config.py`. The console prints an error if any other app holds the key.
- **Status:** Fixed. Ctrl+Alt+P opened the bar in the user's hand test (Dec 1).

### 49. No "busy" message when the hotkey is pressed during a run
- **What happened:** hand test step 4, Dec 1. The user pressed Ctrl+Alt+P while a run was going. No "busy" message appeared, and the run carried on. Everything else in the hand test passed.
- **Expected?** No. The overlay should show "busy: a run is going. Ctrl+Alt+Q stops it." in the status window.
- **Cause:** not confirmed. The busy branch in `Overlay._handle` prints nothing with `-v`, so the console can't show whether the hotkey arrived. Two possibilities: (a) the message was shown but the next step update replaced it within a fraction of a second; (b) the hotkey never reached the overlay during the run.
- **Fix:** with `-v`, a press during a run now prints `[overlay] hotkey pressed during a run: showing busy`. A new `StatusHold` keeps the busy message on screen for 3 s (`BUSY_HOLD_SECONDS`). Step updates that arrive meanwhile are held, and the newest one is shown when the hold ends. 3 unit tests. If the console line doesn't appear in the retest, the cause is (b).
- **Retest (Dec 1):** still no busy message. The run carried on and stopped at its confirm prompts, and further hotkey presses seemed to do nothing. Possible cause, from reading the code (not confirmed): while a confirm question is open, `Overlay._handle` deliberately shows the bar again instead of the busy message. If the bar is already up, that changes nothing on screen, so the press looks ignored. The busy message only appears for a press between questions, while a step is running. Waiting for the `-v` console output to confirm.
- **Cause (confirmed from the user's `-v` output, Dec 1):** every press during the run logged `bar shown (confirm)`. A question was always waiting, so the busy branch never ran. The gaps between questions are about 1 s, so a press almost never lands in one.
- **Fix 2:** any press during a run shows the busy message for 3 s, including while a question waits. The bar is still brought back. When the hold ends, the status window shows the newest status, or what it showed before (e.g. "waiting for your answer in the bar"). 2 more unit tests.
- **Status:** Fixed. The user's retest (Dec 1) showed the busy message.

### 50. Notepad not in front after open_app during an overlay run
- **What happened:** hand test, run #30, Dec 1. After the user answered step 1 (open_app notepad), the worker gave focus back to Explorer, and Notepad launched. Step 2's tree said "(the notepad window is not in front)". In run #28, the same sequence left Notepad in front. type_text still worked (it types via the value pattern).
- **Expected?** No.
- **Cause:** not confirmed. Possibly a timing race: the focus restore to Explorer and Notepad's launch both try to set the foreground window, and Windows' foreground lock decides which one wins.
- **Fix:** none yet. Watch for it in later runs; it matters only for actions that need the window in front (keys, clicks).
- **Status:** Open.

### 51. The overlay's recorded window loses its title
- **What happened:** hand test, Dec 1, twice, both times just after a run that typed into Notepad. `bar opened over '*hello - Notepad'`, then on submit or Esc the same handle gave `''`, and `focus NOT restored to ''`. The second run then started with no window to return to.
- **Expected?** No.
- **Cause:** not confirmed. The handle is stored once and never changed, so the window behind it either closed or lost its title between the hotkey press and the submit. One possibility: Windows 11 Notepad's foreground window at that moment was a short-lived helper window.
- **Fix:** diagnostic only so far. `-v` lines now show the handle and window class, or "gone", for the recorded window (`describe()`).
- **Status:** Open (needs the next `-v` log).
