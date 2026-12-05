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

- Skills (2.3.17): each computer lists its own skills (`deck-*` aside); one shared copy lives on the gateway
  (`shared-skills.json`, 0600, at most 256 KB because the encrypted backups carry it). A skill's keys usually sit in
  a settings file it names under `~/.config/` (`$HOME/.config/x/env`, `Path.home() / ".config/x/env"`); those
  files travel with it. Contents move only gateway to computer (`skill_take` is refused through the page proxy).
  An install covers every agent's skills folder; what it replaces goes to `skill-trash`, never deleted.
- Secrets (2.3.17): the Settings list shows every computer; `vault_copy` copies a name to the computers chosen.
- Backups carry `vault.json` and `shared-skills.json` (encrypted like the rest).

## Next

- A standing rule per name (which computers may receive it without asking), with a log of who took what.
- Agents asking for a shared skill themselves (a decision like `secret.<NAME>`), if the owner wants it.
