---
name: deck-swarm
description: Work across the owner's computers connected in DeckAway — get API keys, tokens and environment values that live on another computer without seeing them, keep a value for the other agents, know what else is shared (local models, decisions). Use when a command needs a key or .env value this computer lacks, for "возьми ключ с другого компа", "нужен токен", "заполни .env", "where is the API key", "share this secret with my other machines".
---

# Secrets across the owner's computers

Each computer keeps its own named values (Settings → Agents → Secrets in DeckAway). You use them by **name**;
the value goes into one command's environment or a project's `.env`, never into this conversation. Never print,
echo, log or commit a value, never pass it on a command line, and never ask the owner to paste one into the chat.

The command is `vault.py` from DeckAway's `integrations/` folder, run with the same Python as `decisions.py`:
this session's DeckAway note names both (the line starting with "Secrets:"). Below it is `VAULT`.

```sh
VAULT list                                   # names on this computer
VAULT need DB_URL STRIPE_KEY --why "e2e tests against staging need them"
VAULT run DB_URL,STRIPE_KEY -- npm run e2e   # values only in this command's environment
VAULT write .env DB_URL                      # set these names in .env (mode 0600), other lines kept
printf %s "$NEW_TOKEN" | VAULT set NEW_TOKEN # keep a value you created for later sessions and other computers
```

## When a value is missing

1. `need` files one decision per name (key `secret.<NAME>`); `--why` tells the owner what it is for.
2. The owner answers in DeckAway's Questions tab: gives it from another computer that has it (DeckAway copies
   it panel to panel) or pastes it. The answer comes to this session as an "Owner's decisions" message.
3. Then `run`/`write` work. Mark the decision handled: `decisions.py done secret.<NAME>`.

Until then, do the work that does not need the value. If the owner closes the request, do not ask again in this
task; say what stays undone. An answer in words (from Telegram) without the value is not the value: check with
`list`.

## Rules

- Prefer `run` over `write`; write a `.env` only where the project already reads one and it is git-ignored
  (check `git check-ignore .env` first).
- A value you saw by accident (tool output, a file) is not to be repeated: refer to it by name.
- Other computers are reached only through DeckAway. Do not look for SSH keys or copy files between machines to
  get a secret.
- A skill the owner uses on another computer is installed here by the owner, not by you: Settings → Agents →
  Agent skills shares a skill and installs it on any computer together with the settings files it reads from
  `~/.config/` (e.g. `~/.config/beszel/env`). If a skill or its settings file is missing here, say so and ask
  the owner to install it from there; do not recreate a settings file by hand with guessed values.
- Local models on other computers: the `deck-models` skill. Questions for the owner: `decisions.py` (the note).
