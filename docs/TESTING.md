# Tests

Run `npm ci` once, then `npm run test:all`.

`npm run test:backend` runs isolated Python unit tests with temporary settings,
mocked external commands and ResourceWarning checks. It excludes the
real HTTP-server, tmux, installer-boundary and LM Studio relay integration tests.

`npm test` runs Jest with jsdom. It checks the actual shared frontend logic and
DOM handlers without starting browsers, installing services or using the network.
Coverage includes quota/calendar calculations, model names, project settings,
renaming sessions, failure/retry behavior and localization keys.

CI also runs the real HTTP/authentication tests on Python 3.12.

CI runs on every push: `ruff check .` and ShellCheck, the generated HTML check, Python unit tests on
3.10/3.12, the Windows installer helpers under PowerShell, Jest on Node 22, and a fast Chromium/WebKit browser gate with a separate frontend-performance job in the
`mcr.microsoft.com/playwright:v1.55.0-noble` image. Complete browser regressions run nightly
and on manual dispatch, sharded by browser. There is no macOS installation job.
See [browser audit, scenario inventory and performance budgets](testing/browser-audit.md).

The browser specs are not in `npm run test:all` because they need a Playwright browser; run them
locally with that image and `npm run test:e2e` after a change to layout or flows.
Use `npm run test:e2e:smoke` for the fast gate and `npm run test:e2e:perf` for isolated metrics.
`tests/backend/test_http.py` (a real server on a local port) is also outside
`test:all`: `python3 -m unittest discover -s tests/backend -p test_http.py`.
Screenshot capture remains an optional manual developer command.

After editing frontend sources, run `python3 scripts/build-panel.py`.
