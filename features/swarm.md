# Swarm: sharing between the owner's computers

Agents on one computer sometimes need what another computer has: API keys, `.env` values, skills.

## Decisions

- No SSH keys for agents. SSH would give one agent a shell on every machine and show it the values; one injected
  instruction (a mail, an issue, a page) would reach all computers. The paired DeckAway channel (gateway, Tailscale,
  pair key, owner's sign-in) is the transport.
- Secrets first (2.3.16). Each computer keeps its own vault (`~/.config/cc-panel/vault.json`, 0600). The page sees
  names only. An agent uses values by name: `vault.py run` (one command's environment) or `write` (`.env`, 0600).
- A missing value is a decision `secret.<NAME>` of the asking session. The owner gives it from the Questions tab:
  from a computer that has the name (the gateway takes it there with `vault_take` and fills the asking computer
  with `vault_fill`, both server to server; `vault_take` is refused through the page proxy) or pasted. The fill
  must match an open request for that name; the answer to the agent says how to use it, never the value.
- One approval per request; no standing "share with all computers" rule yet. Add one only when asking gets tedious.
- Skill `deck-swarm` teaches the commands; the session note names the exact `vault.py`.

## Next

- Skills: list each computer's agent skills in Settings, "copy to…", `deck-skills pull NAME --from COMPUTER`; files
  only, never run, a folder without our marker is never overwritten.
- A standing rule per name (which computers may receive it without asking), with a log of who took what.
