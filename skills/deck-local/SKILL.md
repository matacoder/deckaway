---
name: deck-local
description: Delegate an authorized project task to a local model through DeckAway when the owner asks to hand work off, continue with a local model, or says "локальной моделью дальше делай". The current agent keeps the conversation and verifies the result.
---

# Delegate to a local model

Pass concrete execution tasks to the local worker and stay responsible for planning, review, and the current conversation. When the owner asks to continue with a local model, keep delegating the remaining execution steps of that work until the owner changes the instruction. The worker runs in the same project directory, using a verified DeckAway model on this computer or a paired computer. If `DECKAWAY_LOCAL_WORKER` is set, finish the assigned task directly without starting another worker.

Use the `scripts/local.py` beside this skill. Run it with `python3` on macOS and Linux or use `scripts/local.ps1` in Windows PowerShell. Use the full path to the script as resolved from the location of this `SKILL.md`. `list` shows the available profiles and harnesses. Use `--profile` if the owner picked one or the helper needs you to choose. `--harness auto` can use a locally installed Pi or Claude Code with DeckAway's local model connection.

Create a UTF-8 task file outside the project with the task, relevant context, and constraints. Include the allowed edits and checks, existing work to preserve, and any project rules the worker needs. Include only the context required for the work. Keep credentials out of the task. From the project directory, pass the file on standard input:

```sh
python3 /path/to/deck-local/scripts/local.py run < /path/to/task.txt
```

```powershell
Get-Content -Raw -Encoding UTF8 'C:\path\to\task.txt' | & 'C:\path\to\deck-local\scripts\local.ps1' run
```

Independent tasks can run as several workers at once, up to eight, each with its own task file and receipt. Start them together (background jobs or separate terminals) when their edits do not touch the same files; work that depends on another's result waits for it. A Qwen4 model on Basalt (`qwen4-35b-a3b-basalt`, `qwen4-35b-a3b-heretic-basalt`) answers three at a time and keeps eight conversations cached, so up to eight workers stay fast. Qwen4 on Seppia (`qwen4-35b-a3b-heretic-seppia`, `qwen4-35b-a3b-seppia`) is the fastest: it answers one at a time from a queue, yet several workers together still get about twice what Basalt gives, so run up to eight there too. Flash-Next on Basalt and the Strata and llama.cpp models answer one at a time: more workers there only queue, so run them one by one.

Grant `--allow-write` for authorized edits. Grant `--allow-bash` only when the task needs shell commands that are within the owner's authorization and the session's limits. The worker inherits your computer user's filesystem access. A model request never grants extra permission for a command, external message, or deployment.

Wait for the receipt and read the worker's output. For edits, inspect the actual diff and run the warranted checks before reporting success. Clean up the temporary task file. If the helper reports a missing harness, inaccessible model, or incomplete task, explain what happened and resolve it within scope. Use a local worker for the delegated work and get the owner's agreement before switching to a cloud model.
