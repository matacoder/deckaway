---
name: deck-limits
description: Know how much of each subscription is left today — Claude Code, Codex, Antigravity (Gemini), Kimi — against the plan for the day, plus the local models that cost nothing, and spread the work accordingly. Use before planning or delegating a big piece of work, when choosing which agent or model gets a task, when a limit is close, and for "сколько осталось лимитов", "кому отдать задачу", "распредели нагрузку", "хватит ли лимитов", "what are my limits".
---

# Limits and the day's plan

Run the script beside this file (full path from this `SKILL.md`'s folder):

```sh
python3 /path/to/deck-limits/scripts/limits.py          # readable report
python3 /path/to/deck-limits/scripts/limits.py --json   # the same as data
```

It asks this computer's DeckAway, which already keeps the limits for its page: no provider is called and asking
is free, but the numbers can be a few minutes old (`stale` means the service did not answer and these are the
last known ones).

## Reading it

For each subscription and window: what is **left**, the **plan** (what should be left when the window's current
day ends: a week is split into 7 equal days from the moment it started, not calendar days), and the **spare**
(left − plan). A positive spare is what can be spent today without eating into later days; a negative one is
how much was spent ahead, with the days of share it takes to catch up. Windows under a day (5 hours) have no plan:
they are used and wait for their reset.

States, tightest window first: `plenty` (more than a day's share ahead), `on_pace`, `over_pace` (spent ahead of
plan), `tight` (a short window nearly empty), `blocked` (a window used up), `unknown` (limits not readable). The
list is ordered best first. An Antigravity account has separate Gemini and "Claude and GPT" groups.

## Spreading the work

- Big or long work goes to the agent with the most spare; routine, well-specified work to a local model
  (`deck-local` skill), and you review what it did. `deck-models` lists the owner's other local models.
- `over_pace` or `tight`: keep that agent for small steps today, or hand off. `blocked`: nothing until its reset
  (the report says when).
- Only the owner starts other agents or sessions; you can delegate within the means your instructions allow
  (local workers, sub-agents of your own tool) and tell the owner which agent you would give the rest to and why.
- Say the numbers you based a choice on ("Codex: 37% left, 8% spare today").
- Limits are this computer's accounts; another computer may be signed in to other ones.
