# Near terminal: a computer's terminal straight from that computer

## Problem
The gateway runs on a VPS in London. Every keystroke into an agent on the owner's Mac goes
browser → London → Mac and back: about 120 ms per echo, measured at 58–67 ms each way on 2026-12-01.
The other home computer (`red`) is on the same LAN as the Mac and pays the same detour.

## Decisions
- The owner uses Safari, so the terminal comes over HTTPS with a certificate Safari already trusts:
  Tailscale's own (`tailscale cert`, `<machine>.<tailnet>.ts.net`). No private CA, no shared key, no
  public domain pointing at 127.0.0.1.
- Per computer (`near` in `network.json`), on by default since 2.3.2: it acts only once the tailnet has HTTPS Certificates on, so a machine name reaches public certificate logs only after the tailnet owner allowed certificates. A second listener on the panel's
  Tailscale address, port 8791 (`AGENT_DECK_NEAR_PORT`). It serves only the terminal under a signed
  path and a reachability ping: no API, no cookies, no login page.
- Our own `ssl` listener rather than `tailscale serve`: with `serve` every client looks like loopback,
  which breaks the login rate limit and proxy trust.
- The certificate lives in `~/.config/cc-panel/tls/` (0700). `tailscale cert` is run at start and once
  a day (Tailscale renews 90-day certificates itself); the context is swapped when the files change.
  A failure is shown in Settings → Computers with what to do (HTTPS in the Tailscale admin console,
  `tailscale set --operator=$USER` on Linux).
- The credential is the path: `/n/<session>/<expiry>.<origin>.<hmac>/t/…`, signed by the computer
  itself with its cookie key and the terminal epoch (logging out revokes it), valid 12 hours, bound to
  one session and to the page origin that may frame it (`frame-ancestors`). The gateway's page asks
  for it through the gateway (`/api/near_link`), as it already asks for direct links.
- The page uses the near path only after a no-cors ping of that origin answers within 1.5 s;
  otherwise, or for a computer without the switch, it keeps `/deck/<id>/t/`. Works for any
  computer the browser reaches directly over Tailscale, not only the one it runs on.
- `/api/*` stays on the gateway: polling every few seconds does not feel latency.

## Known costs
- A cross-origin terminal is opaque to the page: Alt+1..9 inside the terminal, copy replacement,
  link hooks and file drops do not work there yet. Next step: a `postMessage` bridge injected into
  the near page (would also serve isolated terminals).
- Machine names appear in public certificate transparency logs once HTTPS is enabled in Tailscale.
- Chrome may ask for local network access when the gateway page is on a public domain.
