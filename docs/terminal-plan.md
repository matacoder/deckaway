# Direct terminal connections

When someone on M5 opens an M5 session from the UK gateway, a typed character and its echo currently cross the UK link. Keep the authenticated DeckAway page on the gateway and connect its terminal WebSocket to the computer running the session whenever the browser can reach and verify it. Keep ttyd, xterm, tmux and Windows psmux responsible for the terminal. Measure the improvement against direct ttyd on the same device.

**Status.** This is a design based on the 2.0.1 terminal implementation. No latency figures or cross-browser results have been collected for this plan. GPT-6.2 Astra (`gpt-6.2-astra`) and Claude Fable 5.2 (`claude-fable-5-2`) reviewed the design. The owner accepted these two reviews on 2026-11-30; a third review is no longer required. No Gemini Neon review was completed.

## Current paths

| Action | Path today | What the user perceives |
| --- | --- | --- |
| Type into an M5 terminal shown by UK | Browser → UK WebSocket proxy → M5 panel → ttyd → tmux. Echo travels back the same way. | WAN delay on every echoed character. |
| Submit the composer or tap a toolbar key | Browser → UK → M5 `/api/send`. | The page draws the composer locally. Submission and key acknowledgements still depend on UK. |
| Open a terminal | The iframe loads the target's ttyd page through the gateway. The client derives its token and WebSocket URLs from the iframe location. | The current loading indicator clears on HTML load, before the first terminal output. Up to five desktop warm frames are real attached clients. |

Desktop already defaults to Terminal. Touch devices default to Screen. Both have a saved per-browser choice. The desktop locality check can probe loopback from a multi-computer HTTPS page. With a single computer over HTTPS, or on touch devices, its behavior differs. A manual “this computer” setting is a routing hint. The connection still has to prove the target's identity. [ttyd client URL construction](https://github.com/tsl0922/ttyd/blob/1.7.7/html/src/components/app.tsx)

## First measure the round trip

1. Create a disposable echo session on M5. Have the fixture return a unique marker for each synthetic input. Keep the browser, font, zoom, refresh rate, session dimensions and payload constant. Run the existing UK path and a direct browser-to-M5 ttyd baseline. Add candidate routes as they become available.
2. Collect at least **100 input-to-echo samples per route and condition**. In the browser use one monotonic clock for the input event, matching received output, xterm render and next animation frame. The animation frame is a paint proxy. Report p50 and p95, sample count, display Hz, RTT, browser and OS. Record cold attach to first rendered screen, warm attach, toolbar response and composer acknowledgement separately.
3. Repeat with sustained output and a simultaneous keypress. Record frame sizes, queued bytes and stalls in each direction. For ordinary sessions, diagnostic counters may contain timings, lengths and route type only. Use the disposable fixture for byte captures and frame-by-frame screenshots.

The primary acceptance target for M5 is **direct DeckAway p95 within one display frame of direct ttyd p95**. One frame at 60 Hz is 16.7 ms. The UK fallback should preserve its baseline p50 and p95. Aim for at most one additional second to reach gateway attach when a direct attempt fails promptly. Report long permission dialogs separately. Avoid making every open wait for a fresh failed probe.

## Choose a route before attaching

| Candidate | Eligibility and fallback |
| --- | --- |
| Direct WSS to the session's computer | Prefer an existing owner-configured, verified HTTPS ingress, such as the computer's full MagicDNS name with a valid certificate and Tailscale Serve. Validate browser reachability, TLS, and the target installation. A public URL alone does not prove that its network path is shorter. |
| Loopback on the browser's own computer | An optional dedicated terminal listener on a separate loopback port. Probe only if the target matches the browser computer and the browser permits access. Current Chromium documents permission-gated HTTPS-to-loopback WebSockets. Test Safari and Firefox independently. Keep the existing `/api/here` listener limited to its identity response. |
| Gateway | Always retain the existing route for old peers, denied local-network permission, TLS or proof failures, and isolation mode. The existing user-initiated “Open this computer” action can open a whole panel in another tab. Keep it a separate explicit action. |

Discover candidates via the authenticated gateway and its paired deck connection. Probe only these candidates. A probe opens **zero PTYs** and never submits input. Compare RTTs of successful probes from the browser. Give known good routes a short-lived hint scoped to target and network. Clear it on failure, network change or explicit reconnect. Pick a route at attachment time and keep a healthy socket. Display the actual route in the terminal menu, for example “Direct · M5” or “Via UK”. Do not enable Funnel, create certificates or alter an existing Serve configuration automatically.

An intermediate computer could help a browser reach a different target later. Consider it only if measurements show a benefit and the intermediate computer already has its own verified pairing with that target. The first version needs a direct path and the existing gateway. It needs no general-purpose mesh or forwarding API. [Chrome local network access](https://developer.chrome.com/docs/modern-web-guidance/guides/security/local-network-access) · [Tailscale certificates](https://tailscale.com/docs/how-to/set-up-https-certificates) · [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve)

## Authorize one terminal

- The signed-in browser asks the gateway using a same-origin JSON POST. The gateway derives the trusted browser origin and login epoch from its own configuration and session. Over its verified pairing it requests a grant from the target. Keep this server-to-server endpoint out of the browser's generic deck proxy.
- The target mints a short-lived one-use ticket, limited to the installation, exact gateway origin, login epoch and session incarnation. Capture the multiplexer server identity and stable session ID in addition to the name and creation time. Resolve and attach to that same identity. Verify the equivalent on psmux before enabling the route there. Destroying and recreating the same session name invalidates outstanding tickets.
- Keep the ticket secret in memory. Use a fixed WebSocket path, a bounded handshake and a fresh challenge with separate proofs for client and server. Bind the proofs to the ticket, nonce, origin, target and session. Verify the server on that socket before enabling input, especially on loopback where an unrelated process could hold the port. Atomically spend the ticket before attaching. A failed or duplicate attempt can never create another PTY client. Rate-limit pending handshakes and expire unused tickets within 60 seconds.
- Check the exact WebSocket Origin and expected Host on the direct listener. Enforce the target's own ttyd origin check on the inner connection. Ignore ambient cookies on the direct route. The ticket grants no panel login, shell-selection parameter or access to other APIs. Keep secrets out of paths, query strings, logs, referrers, metrics and browser storage. Allow only the chosen direct endpoint in the trusted iframe's CSP. Preserve the current isolated gateway path for opaque-origin frames.
- Revoke pending and active grants on logout, pairing removal and epoch changes. Keep a bounded, renewable active lease so losing the gateway's revocation message has a bounded effect. A gateway outage may interrupt a lease renewal. Cover this case in the UI and tests.

## Input, rendering and size

Keep the gateway's trusted iframe integration for focus, hotkeys, clipboard, drag-and-drop and terminal links. Adapt the pinned ttyd client's **socket creation** at one narrow boundary. Preserve its binary protocol, flow control, xterm input pipeline and reconnect behavior. Verify compatibility with each supported ttyd build. Use the ordinary gateway path for a client without the adapter. [ttyd terminal implementation](https://github.com/tsl0922/ttyd/blob/1.7.7/html/src/components/terminal/xterm/index.ts)

Enable input after authentication and first terminal output. On a live disconnect, show the interruption and freeze input while a fresh connection attaches. Let the multiplexer redraw the session. Never queue or replay a key, Enter, paste or partial IME composition across connections. Each user action uses one channel. A failed probe cannot leave a second client attached.

Raw typing benefits immediately from the direct socket. Toolbar keys can use that socket only after verifying the pinned xterm client's input handling, application-cursor modes and the existing action guards. Keep the current API path for keys with special panel behavior. Preserve composer submission as one `action_send` with its input lock, attachments, bracketed paste, wake, question and scheduling semantics. Initially composer submission still crosses UK. If measurement justifies a direct control message, authorize just that session and dispatch through the same action handler. Never substitute a raw paste followed by Enter or retry an ambiguous submission.

Use one animation-frame-coalesced fit of the active visible iframe on stage resize, font readiness, visibility restore and device-pixel-ratio change. Measure available cells with xterm's fit addon. Send the measured columns and rows on first attach, then only on change. Keep the last valid dimensions during transitions. A hidden or zero-sized frame cannot resize a live session. Warm the page assets first and defer PTY attach until a valid layout exists. Test competing real terminals with different dimensions against tmux and psmux. Compare xterm dimensions with PTY-reported dimensions, including after the mobile keyboard closes.

**White square investigation.** Reproduce newline, wrapping and scroll in a plain shell and in the affected agent TUI. Compare the PTY capture, xterm buffer cell attributes, cursor position/visibility, focus and rendered pixels in the same frame. Check whether the square follows the inactive cursor, remains as an application-drawn inverse cell, coincides with a resize, overlays the IME textarea or appears only with one renderer at Retina scale. Replay a fixture using original chunk boundaries on WebGL, canvas and DOM. Apply the smallest fix supported by this comparison. Preserve real cursor visibility, selection, scrollback, Unicode width and IME composition.

## Delivery and rollback

| Phase | Files and work | Verification and rollback |
| --- | --- | --- |
| 0 · Baseline | Add a fixture and timing harness under `tests/frontend/`. Record current behavior in `frontend/app.js` and `frontend/remember.js`. | Run on M5, separate cold and warm measurements, capture a reproducible square. Disable diagnostics independently. |
| 1 · Current transport | Inspect `panel/panel.py`'s two terminal proxy loops. Measure small writes and full-output bursts before experimenting with TCP_NODELAY on TCP sockets, compression or bounded per-direction queues. Check native Windows TLS pending data and writable readiness. | Stress large paste and concurrent output. Input must stay responsive under backpressure without dropping bytes or allowing unbounded memory. Keep the baseline proxy if the change gives no measurable benefit. |
| 2 · Direct attach | Add a narrowly scoped module under `integrations/`, list it in `panel/updater.py`, wire paired issuance in `integrations/decks.py`, and wire the fixed socket route in `panel/panel.py`. Add the route adapter and status to `frontend/`, rebuild the panel and update all locales. | Turn off direct issuance to restore legacy routing. Invalidate grants, close the affected socket and offer gateway reattach. No multiplexer session needs to restart. |
| 3 · Fit, paint and defaults | Update `frontend/app.js`, `frontend/remember.js` and `frontend/style.css` for proven size or rendering causes. Keep `frontend/here.js` as an optional hint. | Roll back the fit/renderer change separately. Preserve stored mode preferences. Revisit the mobile default only after physical iOS IME, keyboard and viewport tests pass. |

### Acceptance matrix

| Area | Cases | Pass condition |
| --- | --- | --- |
| Data path | Safari and Chromium on M5, Win/psmux, Linux/tmux, physical iOS Safari, old peer, isolation, unavailable or denied local endpoint | The displayed route matches the actual socket. Timeouts fall back. A probe creates no client. Direct M5 meets the measured latency budget. |
| Input under failure | Physical key, rapid keys, toolbar, multiline paste, IME commit, upload plus composer, question and held prompt, disconnect during submission | Exact bytes, one delivery, no speculative echo. Protected actions follow the existing guards. Pending or uncertain input has visible status. |
| Geometry and graphics | 320, 390, 768, 1024, 1440 px and ultrawide. Retina, zoom, split view, side panel, foreground/background, keyboard transitions, CJK, emoji and rightmost-column wrap | No cropped last column or stuck square in the reproduction. Active dimensions agree with the multiplexer under its sizing policy. No hidden resize. Links, selection, clipboard and history still work. |
| Authorization and transport | Foreign Origin/Host, occupied port, wrong instance, expired/reused ticket, logout, rename/recreation, pairing loss, gateway loss, output flood | Unauthorized attempts attach zero clients. Revocation meets its lease bound. Memory remains bounded and an interrupted input is never sent twice. |

Record platform, version, route, sample count and p50/p95 alongside each completed run. Keep untested devices visible in the release decision.
