---
name: deck-models
description: Know the owner's local models — which exist, on which computer, how they are served, whether they answer now — and work with them: ask one a question, point an agent at one, start or stop one as the owner wrote down, add a new one to the list. Use for "какие у меня локальные модели", "на каком компе модель", "запусти/останови модель", "спроси локальную модель", "подключи модель", "добавь модель в список", "which local models do I have", "is the model up".
---

# Local models

`DECK` is this skill's folder. It works with or without DeckAway: the owner's list is a file, and DeckAway, when
it is installed, adds the models it manages.

## What exists and where

```sh
python3 DECK/scripts/models.py list
```

On Windows: `python DECK\scripts\models.py list` (Python 3.10+, standard library only).

- Entries of `~/.deckaway/models.json`, the owner's list: name, computer, OpenAI-compatible address, model id,
  context, server (LM Studio, llama.cpp, Strata, Ollama…), how to start and stop it, notes; each is checked now
  (`up`, `not answering`, `serves another model`, `wrong or missing key`).
- `DeckAway:` rows: models DeckAway installed and verified, on this computer or a paired one. They are reached
  only through DeckAway: hand them work with the `deck-local` skill.
- `--json` gives the same as data.

`references/recipes.md` describes the models DeckAway installs (memory, context, quirks). Read the part for the
model at hand before advising on it.

## Working with a model

- **A question or a short job** for a catalog model: the text on standard input, the answer on standard output.
  ```sh
  python3 DECK/scripts/models.py ask "Flash-Next RED" < question.txt
  ```
  Only text goes to the model; it reads no files and runs nothing. Send it what it needs, nothing secret.
- **Real work in a project** (edits, commands): `deck-local` for DeckAway's models. For a catalog model, an
  agent can be pointed at its address the way its server documents (Claude Code: `ANTHROPIC_BASE_URL` only when the
  server speaks the Anthropic API; check its documentation); say what you set, and only for this session.
- **Not answering**: say which computer and what `list` printed. Start it only with the owner's yes, by its
  `start` text, on that computer; never stop a model someone may be using without asking. A model DeckAway
  manages is started and stopped in DeckAway (Settings → Local models on that computer).
- **Out of video memory** (a 24 GB card shows 1 GB free): another server holds a model (often LM Studio). Name
  it; unloading is the owner's call.

## Keeping the list

When the owner tells about a model, or you find one (`/v1/models` answers on a known port: LM Studio 1234,
llama.cpp 8080, Ollama 11434), add it:

```sh
python3 DECK/scripts/models.py add <<'JSON'
{"name": "LM Studio RED", "computer": "RED (Windows, RTX 3090 24 GB)", "url": "http://100.64.0.5:1234/v1",
 "model": "qwen3.5-9b", "context": 32768, "server": "LM Studio",
 "start": "LM Studio on RED: Developer -> Start server", "notes": "shares the card with DeckAway's models"}
JSON
```

The same name replaces the entry; `remove "<name>"` deletes it. A key is never written in the list: put it in
an environment variable and name it in `key_env`. Use a Tailscale or local address the other computers reach;
`127.0.0.1` only for a model on the same computer.
