# Browser regression and frontend budgets

The browser suite executes the generated `panel/index.html` with its real JavaScript and CSS. HTTP fixtures replace computers and external services. Tests assert the resulting page **and** mutation payloads, including failures, retries, cancellation, stale answers, draft retention and focus. Python HTTP tests and the native Windows smoke job exercise the server/runtime separately.

## Commands

Run `npm ci` and `python3 scripts/build-panel.py --check` first. Use the pinned `mcr.microsoft.com/playwright:v1.55.0-noble` image or install the matching Playwright browsers and system libraries.

| Command | Purpose |
| --- | --- |
| `npm run test:e2e:smoke` | Release gate: core flows in Chromium and iPhone WebKit. |
| `npm run test:e2e` | Complete browser regression in both engines; excludes the isolated performance budget. |
| `npm run test:e2e:perf` | One Chromium worker, frontend performance budgets. Run without another browser suite on the same machine. |
| `npm run test:e2e:coverage` | Complete functional suite with V8 function coverage in Chromium. Slower; outside the release gate. |
| `npm run test:e2e:report` | HTML and JSON inventory at `test-results/ui-audit/`, from `test-results/results.json`. |

For remote Docker, copy the source and dependencies into the container; a bind mount of this machine's checkout does not reach the Docker host. Never run the suite against the owner's real configuration or external accounts.

## CI split

The Python 3.12 backend job also runs the real HTTP-server/authentication contract suite. The existing `browser` job remains the required browser check and runs smoke tests on pushes and pull requests. `browser-performance` runs separately with one worker on its own runner. Full regressions run nightly at 02:23 UTC and on manual workflow dispatch, sharded across two browsers and two shards per browser. Manual runs also collect V8 function coverage. The `browser-audit` job merges all four full-suite shards and fails if a static control lacks a successful interaction or a scenario failed. It is also outside the deploy gate. All jobs publish reports and failure traces; reruns are not used to turn flaky tests green.

Keep `browser-full` outside branch-protection/deployment prerequisites. Inspect nightly failures before releasing a change in the affected area, and run that area's full specs locally while implementing it. Smoke stops after three failures to avoid spending the release gate on repeated consequences of the same fault. The smoke suite is a curated set marked `@smoke`, not a random sample. Add a smoke flow when introducing a new critical operation; use parameterized functional tests for its edge cases.

## Scenario inventory

| Area | Browser evidence |
| --- | --- |
| Start, saved/empty/deleted sessions, refresh, sign-in expiry and retained drafts | `sessions`, `review`, `refresh`, `edge-workflows` |
| New sessions, agent/source/runtime choice, Docker host, advanced Git fields | `folders`, `searches`, `windows`, `pi`, `kimi`, `docker-session`, `local-models`, `settings-hub` |
| Rename, duplicate, restart/cancel, terminal keys, mode, reconnect and wrap | `session-actions`, `terminal-cursor`, `terminal-scrollbar` |
| Session, output, palette, folder and GitHub searches | `searches`, `layout` |
| Send, failure/retry, attachments, paste, dictation and suggestions | `sending`, `voice`, `suggest`, `layout` |
| Quick prompt editing/sending; idle, limit and timed scheduling; auto-resume | `session-actions` |
| Every project tab, branches/fetch/diffs, file creation/editing/save/unsaved guard | `project-workflows`, `edge-workflows`, `md-review`, `files-pick`, `refs` |
| Agent questions, decisions, drafts, concurrent updates, board reply/order/size | `questions`, `question-card`, `decisions`, `board` |
| Every settings tab, keyboard navigation, private provider CRUD and directory settings | `settings-workflows`, `settings-hub` |
| Computers: discovery/connect/edit/remove, public URL, LAN and upkeep | `computers`, `leftovers`, `docker-session`, `update` |
| Telegram setup, pairing, pause, push events and device removal | `integrations`, `settings-workflows` |
| Backups: enable/recovery-code lifecycle, join, download, restore/cancel/file/failure | `backups` |
| Models: inventory/setup/actions, remote sources, tests/benchmarks, activity | `local-models`, `local-activity`, `compact-monitor`, `settings-hub` |
| Language, themes, font, correction, context thresholds and summary expansion | `localization`, `theme`, `settings-workflows` |
| Loading, skeletons, toolbar/composer geometry, keyboard viewport and focus | `loading-performance`, `mobile-form`, `layout` |

File names in the table are under `tests/frontend/` with `.spec.js` appended. The additional `control-desktop`, `control-dialogs`, `control-models` and `control-settings` specs close individual-control gaps identified by the report. The table maps workflows to tests; it is **not** a claim of 100% function or button coverage.

## Evidence and gaps

Each scenario attaches `frontend-metrics` and `ui-actions` JSON. Actions record static IDs/handlers and event types, never typed values or agent output. The report matches actual actions in **successful** tests to controls from the source HTML. A function invoked with `page.evaluate` is not counted as a button click. The report leaves unmatched controls visible as gaps. Dynamic actions are asserted by their scenarios but are not included in the static-control denominator.

Optional `UI_COVERAGE=1` attaches real V8 function/range coverage. The report merges executed functions by function source hash and occurrence (with original offsets retained), and preserves the raw coverage for inspection. Executing a function does not demonstrate every branch or a correct outcome. Lazy inline handlers may only appear in V8 after they are used; the static-control inventory remains a separate check. Report input can contain several comma-separated JSON result paths to combine runs; preserve attachments until the report has been generated.

Real microphone hardware, browser push delivery/permissions, Telegram delivery, model downloads/GPU inference, OS folder opening and native ConPTY are separate integration/hardware checks. Browser fixtures prove the controls and request contracts, not those external effects. Keyboard tests emulate `visualViewport` changes; a physical iPhone check is still necessary for OS keyboard behavior.

## Frontend budgets

`loading-performance.spec.js` measures a populated desktop and settings navigation on one worker:

| Measurement | Budget |
| --- | --- |
| LCP | ≤ 2500 ms |
| CLS | ≤ 0.1, using the largest standard layout-shift session window, excluding recent-input shifts |
| Event Timing interaction p98 | ≤ 200 ms |
| Longest main-thread task | ≤ 250 ms |
| Open settings, including Playwright click/action overhead | < 1500 ms |
| Unintended movement of pinned controls in loading tests | ≤ 1 CSS px |

The interaction measurement uses observed Event Timing interaction IDs and durations; it is a lab p98 sample, not a field INP assessment. Chromium exposes these performance entries; WebKit tests enforce geometry, overflow, skeletons and focus instead of reporting unsupported metrics as zero. Intentional navigation is excluded from geometry comparisons. PerformanceObservers may deliver their final entries after the last frame, so tests settle two animation frames before reading.

No runtime telemetry or third-party analytics is added. Test reports describe the runner and fixture workload, not real-user performance over Tailscale.
