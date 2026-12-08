# Links without Tailscale

Why: Tailscale's direct UDP is WireGuard (blocked by DPI in Russia, China, Iran), its relays sit on foreign hosting (throttled), and it is someone else's service. Mobile networks in Russia whitelist addresses.

Decisions:
- DeckAway's own outbound link instead of another VPN: each computer dials the server's public https address on 443 and holds idle connections; the server reaches it through them. No client app, no open port, no mesh to run; a phone needs only the browser to reach the server.
- One TCP/TLS connection per exchange (pool of idle ones), not a multiplexer: TCP does flow control, a terminal holds its own connection, the code stays small. The computer dials a replacement as soon as one is taken.
- WebSocket upgrade then raw bytes: passes Traefik/Caddy/nginx; TLS is terminated by the server's reverse proxy as for the panel.
- Trust: the link's secret (hash on the server) only admits the connection; the server still signs in with a pair key and proves it per address, so a stolen link secret alone gets no session cookie.
- A link is one more address of a connection (`tunnel://<id>`), last in order: Tailscale and the local network keep working and win when they answer.
- The entry point (`via`) is plain TCP to another host with SNI of the server: a forwarder in the user's country (whitelisted cloud) or an Xray inbound. Obfuscation (Reality/XHTTP) stays outside DeckAway so it can change with each blocking wave without a release.
- Not yet: direct terminals (`near`) and ↗ over a link (they need an address the browser can open); shared network sends only Tailscale addresses.
