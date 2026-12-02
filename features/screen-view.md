# Screen view: readable on a phone, live like a terminal

## Problem
The Screen view is the default on phones. Measured on real captures (Claude Code 200x50, Codex 135x46, 2026-12-02):
- Tool plumbing is most of the text: `● Bash(…)` + `⎿` results, `Allowed by auto mode`, `Shell cwd was reset`,
  Codex `• Ran` + `│`/`└` blocks. A burst of 15 calls is hundreds of wrapped lines between two short answers.
- Tables drawn in box lines at the terminal's width wrapped into noise; their borders became rules.
- Prose is hard-wrapped by the agent at 130–200 columns, so a phone shows a long line and an orphan word.
- The agent's input box, spinner and padded status bar wrap into 6–10 lines above our own composer.
- The page asks every 2.5 s, the computer captures 2000 lines and sends them whole on any change, the DOM is
  rebuilt from scratch; a reader scrolled up was moved by every update (Safari has no scroll anchoring).

## Done (2.3.6)
- Box tables (`┌┬┐ │ ├┼┤ └┴┘`, rounded corners too) are read back into rows, a cell's wrapped lines joined, and
  drawn as a table; a table still being written is drawn as far as it goes; a row of another shape ends it.
  Cells split by `│`, not by columns, so wide characters need no width table.
- A reader scrolled up keeps the same line in the same place while output arrives; the arrow takes them down.
- Chips of the last answer also offer text to paste: a fence without a language that is not commands, a
  `text`/`markdown` fence, a quoted block; Markdown marks (bold, italics, code, links) are dropped.
- A `!` command (line, inline code or shell fence) can be run in the Claude session itself: Claude Code's
  shell mode, also in Windows. Checked on a real Claude Code: a pasted `!cmd` enters shell mode.

## Done (2.3.7)
- Live screen (item 1 below, without the near listener and without adaptive polling for older computers:
  they keep the list). Measured on a working Claude Code: a frame every ~0.11 s, ~2.8 KB per frame, against
  224 KB every 2.5 s before.

## Next, in order
1. **Live screen.** `/api/screen_stream` (SSE) per watched session: `tmux -C attach -f read-only,ignore-size`
   only as a dirty signal (never resizes the pane), 40–60 ms coalescing with a deadline, one
   `capture-pane -S -250` per frame, line patches `{rev, start, del, ins}`, a full frame on reconnect or a
   missed revision. Only sessions someone watches; closed on hidden tab, session or mode switch, logout.
   The gateway passes the stream like the terminal socket (not through the 4 request slots). `/api/sessions`
   stops carrying the preview while the stream is up. Windows (psmux) and older computers: adaptive polling
   of a tail endpoint behind the same events. Later: the same stream from the near listener (no VPS hop).
2. **Patch, not rebuild.** Lines grouped into blocks (turn, tool call, prose, table, footer); a patch
   re-renders from the first changed block. Selection and position survive by construction.
3. **Fold tool calls.** Per agent, by structure and the colour of the bullet: a run of finished calls
   becomes one line ("12 commands · 2 reads"), the running call and any failure stay open.
4. **Dock the footer.** The agent's empty input box and status bar leave the flow; the spinner and warnings
   become one line above the composer. Fail open: typed text, a question or a menu stay as they are.
5. **Reflow prose** inside a recognised answer: join lines that end near the agent's wrap width
   (`window_width`), never lists, paths, code or tables.

## Decisions
- tmux stays the terminal emulator: no JS VT100, no second ttyd client (it would resize the agent's window).
- Text to copy comes from the conversation file, not the screen: whole paragraphs, real Markdown.
- `!` commands run in Claude only on a tap, never by themselves; other agents get Copy and, outside Windows, a
  new terminal.
