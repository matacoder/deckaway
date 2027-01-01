# Using DeckAway

[← Back to the overview](../README.md)

## How it works

```mermaid
flowchart LR
  U["You<br/>phone or laptop, anywhere"] -- "HTTPS" --> D["agent.example.com<br/>your domain"]
  subgraph NET["Private Tailscale network · encrypted, invisible from the internet"]
    subgraph C1["Server · United Kingdom"]
      G["DeckAway · gateway"]
      G1["Claude Code"]
      G2["Codex"]
    end
    subgraph C2["Laptop · Germany"]
      H["DeckAway"]
      H1["Claude Code"]
      H2["Codex"]
      H3["Kimi"]
    end
    subgraph C3["Workstation · Netherlands"]
      L["LM Studio<br/>models on the GPU"]
    end
  end
  S["Internet services<br/>Anthropic · OpenAI · Moonshot<br/>GitHub · Telegram"]
  D -- "HTTPS" --> G
  G -- "gateway: one session list" --- H
  G --> G1
  G --> G2
  H --> H1
  H --> H2
  H --> H3
  G -- "local models" --> L
  H -- "local models" --> L
  NET -- "HTTPS, outgoing" --> S
```

**Tailscale** is a private encrypted network between your own devices: the computers see each other wherever
they are (different countries are fine), and nobody on the internet sees them. Your domain leads to one
computer running DeckAway as the **gateway**; the other computers run their own DeckAway and agents and
connect to it inside the network, so all their sessions show in one list. Any computer can serve LM Studio
models to the others.

The agents run on your own computers, in your project folders, exactly as if you had opened a terminal
there. The browser is only a window onto them: close it and the work goes on; open it on a phone and you
see the same sessions. Nothing is exposed to the internet — the phone reaches the computer over
Tailscale. On Linux, when the computer runs out of memory, only the process the kernel kills ends (say, the
agent); its session and tab stay, and the agent can be started again in it.

**Checking results while away from the computer:**

- Agents send screenshots of what they built; the pictures open right in the session output.
- A site an agent starts (a dev server) opens in the phone's browser at the computer's Tailscale address.
- Changes, commits, files and the questions agents wait for are in the panel on the right (on a phone it slides in from the right edge); tap a changed
  line to comment on it in your next message.

The **?** next to the search field in the session bar shows the same picture inside the panel.

## Features

**Agents and sessions**

- Claude Code, Codex, Antigravity CLI, Kimi Code, Cursor, GitHub Copilot, OpenCode, Qwen Code or a plain terminal — one per tab, grouped by project, with "working / waiting / done" at a glance.
- Claude Code on other models: Kimi, GLM or any Anthropic-compatible service, and local models from LM Studio with speed measurements and no subscription quota.
- A **+** on each computer and project starts a session there; pick a GitHub repository and go, optionally with a git worktree per session (one branch per agent).
- The **⋯** menu restarts an agent with a new or the same conversation, duplicates, renames or closes a session. Sessions come back after a reboot.

**Staying in the loop**

- **Waiting for you:** one list of every agent question on all computers, answerable in place.
- Notifications on phone and desktop when an agent asks or finishes; a "finished" notification says what was done.
- Telegram bot: questions with answer buttons and "finished" messages in your private chat; reply to send the next prompt.
- A one-line summary of each conversation and how full its context is.
- The conversation itself, readable after a restart or a compaction left only a few screens in the terminal.
- Subscription limits (what is left and the even-spending plan) in one line under the message field; on a narrow screen the ones that do not fit fold behind "…". The line ends with your local model: ready, in use, unavailable, or its speed while it writes.

**Seeing the work**

- Screenshots an agent mentions by path appear as thumbnails under the line and open full screen.
- Changes, commits and files in a side panel: tap a line of the diff to comment on it in your next message.
- **Feature groups:** a model sorts the commit history into features in the background, each with a combined diff.
- Project files: browse, edit text, read Markdown rendered, preview images and PDF.
- Search the whole output of a session, scrollback included; quick switcher with Alt+K, Ctrl+K or ⌘K.

**Getting things to the agent**

- Drop files onto the window or paste messages copied from a chat (Telegram included): the text goes into the field and its pictures are attached. After a paste by the menu on a phone, **Paste with pictures** in **⋯** takes them. A picture its site does not let a page read is fetched by the panel itself — only from a public https address, never from your network.
- **Quick prompts:** your own messages and the agent's `/compact` and `/clear` as one-tap buttons.
- **Send later:** hold a message until a set time, until the agent is free, or until the limit resets; a session can also continue by itself after a limit.
- Attachments up to 200 MB with upload progress.

**Several computers**

- Connect other DeckAway installs to one gateway: one session list, one inbox, one set of notifications.
- **Containers on another computer:** keep agents on a weak machine and run their `docker` and `docker compose` on a strong one; no SSH, no keys.
- **Open directly:** on the computer you are sitting at, one button opens its own panel straight over Tailscale, signed in, without the trip through the gateway. When the computer has its HTTPS address ("Terminal directly" on, the default), it opens there: `https://<its Tailscale name>:8792`, where the browser allows the microphone for dictation. Otherwise, at home with the computer's "Local network" switch on, it continues at the local address (plain http, so no microphone).
- **Without Tailscale:** where Tailscale is blocked or slow, a computer can dial the server itself over its public https address (Settings → Server → Other computers → "Link without Tailscale" in a computer's menu, or a one-time code pasted on a new computer). It looks like ordinary HTTPS to a web site; an optional entry point (a forwarder in your own country) is dialled instead.
- Works in an ordinary local network next to Tailscale, when you switch that on.
- Terminals straight from the computer they run on: with "Direct terminal" on for a computer (Settings → Server, on by default), its terminal opens from its own Tailscale HTTPS name whenever the browser reaches it, instead of through a gateway far away. Needs MagicDNS and HTTPS Certificates in the Tailscale admin console; on Linux also `sudo tailscale set --operator=$USER` for the panel's user.

**Everyday comfort**

- Built for phones first (home-screen app, portrait and landscape) and fast on a desktop: the page opens with what it showed last time and replaces it as fresh answers arrive, switching sessions shows the screen at once, and terminals of recent sessions are connected ahead.
- One Settings hub with a getting-started checklist; in-panel agent install and sign-in.
- Encrypted backups of settings between your computers; panel updates by themselves.
- UI in 16 languages.

<img src="screenshots/mobile-settings.png" width="260" alt="Interface language settings">

## Phone

**iPhone / iPad.** Open the panel in Safari, tap **Share → Add to Home Screen**, then always start it
from the icon. It runs full screen, keeps drafts and supports one-tap answers to agent questions.

**Android.** Open the panel in Chrome, tap **⋮ → Add to Home screen** (or **Install app**).

Sessions are in the menu (☰); its badge counts what is waiting for you. Under the session bar a quiet line
says what the conversation is about (its headline; tap it for the rest); at the bottom
are the **new conversation** and **restart** buttons, how long the conversation has been running and a short
bar showing how full the context is. Files are uploaded as a raw stream with
progress, so a large video does not have to fit into the phone's browser memory twice.

## Session summary and context

For Claude Code (also on Kimi or LM Studio) and Codex sessions the panel reads the agent's own conversation
file. The bar at the bottom shows how many tokens the latest request carried: green while the conversation
is fresh, orange from 80k (the agent starts losing details), red from 150k (time for a new conversation);
both limits are set in **Settings → General** for this browser;
Codex also shows its context window. The clock before the bar is the time since the first record of the
conversation file: a long conversation has drifted from its start even when compaction keeps it small. The summary under the session bar is written by a model of the same
provider as the session, so the conversation goes nowhere new: Claude Haiku for Claude on the subscription,
Codex's light model for Codex, Kimi for Claude on Kimi, the same local model for LM Studio. It is rewritten
in the background at most every 5 minutes, only while the session is open and only after it changed, and
kept in `~/.cache/agent-deck/summaries/`.

The same answer names the session: a short name in Latin letters such as `fix-payment-webhook`, kept until the
work moves to another task and shown in the list, the bar and notifications instead of the name the session
was created with. A session you renamed yourself keeps your name; **Settings → General → Session names** turns
this off for a computer's sessions.

The **Conversation** button next to the bar (also in the **⋯** menu) opens what was said in that file: your
messages and the agent's answers, without tool output. A terminal keeps only what was printed since the agent
started, and a restarted or compacted conversation prints little; the file still has the rest, including what
came before a compaction.

## Waiting for you

<img src="screenshots/mobile-inbox.png" width="300" alt="Waiting for you: agent questions from two computers with answer buttons">

The **Questions** tab of the project panel (the count on the panel button in the session's bar, and on the
menu button on a phone) holds everything agents wait for from you, on every session of every connected computer, in one list (a session that only finished
work is marked in the session list, not here). Questions on an agent's screen come first; answer with one
tap right there; options such as *Other* or *Type something* open a text field and send your own answer.
Below them are the decisions agents filed (see [Questions from agents](#questions-from-agents)).
Tap a session name to open it, on the right computer.

## Tokens per session

The number on the right of a session's row is the tokens it spent today on its computer; hover it for input,
cache write, cache read and output, and yesterday's total. Most of it is cache reads: an agent rereads its
whole context on every step, so a long conversation that wakes often (a duty run) costs the most. The count
includes the agents a Claude Code session starts and every conversation the session has had since the panel
started, and is updated every minute.

Under it is how long the agent has run since it was last started (minutes, hours, days; hover for the
moment). An agent keeps the version it started with, so this is how old its version may be. A restart, a wake
or the daily restart of a quiet agent (see below) starts it again, with its conversation. It turns red after
three days: the daily restart has not found three quiet hours, so restart it yourself when it pauses. The age
of the conversation itself is next to the context bar.

## Skills for every agent: support, next task, servers

DeckAway brings three skills of its own and puts them where each agent looks: `~/.claude/skills` (Claude Code,
and Kimi and GLM through it) and `~/.codex/skills` (Codex). Each new conversation is also told they are there.
They are copied when the panel starts, so an update brings the new version; a folder of the same name that is
your own is never touched.

- **deck-support**: tech-support duty. Reads the project's chats and monitoring (Uptime Kuma, Beszel, Bugsink,
  logs), answers what facts can answer, files every request as a task (Dotasker by default, or any tracker with
  an API or MCP) with the chat's files, and closes tasks with a result, a link and a screenshot.
- **deck-next-task**: takes the next tasks and delivers them: judges the queue, takes up to five that do not
  overlap, each in its own work tree, gives the work to other agents as the limits allow, checks it and lands it.
- **deck-server**: puts a server under management: Dokploy, Uptime Kuma, Beszel, Bugsink, VictoriaLogs (logs
  that survive redeploys), backups to S3 with a proven restore, and Dotasker when the client has no tracker.

What is particular to a project (chats, tracker, servers, what the agent may do alone) is its profile,
`.deckaway/` in the project's repo; the skill writes it with you on the first run. By default an agent asks
before a push or a deploy; a project's profile can allow more.

## Idle agents sleep, busy ones stay current

Each agent keeps the version it was started with. Once a day an agent that has run for a day is restarted with
the same conversation after three quiet hours, so it picks up the installed version. An agent idle for three days
is stopped and its session marked *asleep*: tap **Wake** under the message field, or just send a message, to
continue the conversation. Sessions with an open question, a held message or typed text are never touched.
Settings → Agents sets the days (0 = never) and turns the daily restart off.

## Quick prompts and sending later

The row of buttons above the message field sends a message with one tap: your own saved prompts
first, then a three-dots button that shows the commands of the open agent (`/compact` and `/clear` for
Claude, `/compact` and `/new` for Codex). Commands that drop the conversation ask before they are sent. The pencil at the end of the
row edits your prompts (up to 24); the list is kept on the DeckAway you open in the browser and is the
same for every connected computer.

**Send later** in the three-dots menu of a session holds a message for later (while something waits, a
clock with the count also sits next to the send button):

- **When the agent is free:** sent once the session has been quiet for a few seconds. Several such
  messages go one at a time, each after the previous one is done.
- **When the limit resets:** sent after the subscription limit that stopped the session has reset.
- **At a set time:** sent at that time, within the next 30 days.

The same dialog lists the messages still waiting (each can be removed) and has the
**Continue after the limit resets** switch: when the agent stops with a limit notice, the panel reads
the reset time from the notice (or from the provider's counters when the notice names none), waits a
minute past it and sends `continue`, once per notice: the same notice left on an idle screen is not
answered again the next day or after a panel restart. It is off by default and set per session.

A waiting message is never typed while an agent question is open in the session, because it would be
taken as the answer; it goes as soon as the question is closed. Each message is sent at most once: if
the panel cannot confirm it, the dialog says so and nothing is repeated. Messages wait on the computer
that runs the session, in `~/.config/cc-panel/integrations/schedule.json`, and survive a panel restart;
closing a session removes its waiting messages. Attachments cannot be held for later.

## Icon on your computer

On macOS (menu bar), native Windows (notification area) and a Linux desktop (tray) DeckAway puts an icon that tells whether it runs,
its version, how many agents are started, working or waiting for your answer, and what is left of each limit.
**Open DeckAway** opens the panel as an app window, already signed in. The window uses `127.0.0.1`, which
counts as a secure address, so dictation works there without HTTPS; macOS asks for the microphone once.

On a Mac the app is built during the first start by Apple's command-line tools and lives in
`~/Applications/DeckAway.app`; without the tools (`xcode-select --install`) there is no icon. On Windows the
window is Microsoft Edge in app mode. **Remove the icon** keeps it away until you open DeckAway from
Applications, the Start menu or the desktop's application list.

On Linux the icon needs the package `python3-gi` (`python-gobject` on Arch); the installer adds it on a computer
with a desktop, an update from the panel does not. KDE, Xfce, Cinnamon and Ubuntu's GNOME show the icon; plain
GNOME needs the AppIndicator extension. The window is Chrome, Chromium, Edge, Brave or Vivaldi in app mode;
without any of them the default browser opens a tab. A server, a container and WSL have no icon.

## Dictation

The microphone next to the message field records what you say and puts the text into the draft; nothing is
sent until you send it. Tap it to start and again to stop. Speech is recognised by
[whisper.cpp](https://github.com/ggml-org/whisper.cpp) on one of your own computers: the page asks this
DeckAway first, then each connected computer, and uses the first one that is ready. The recording goes
nowhere else. A Mac with Apple Silicon is the fastest choice: whisper.cpp runs there on its GPU.

**What is used.** A copy already on the computer comes first: `whisper-cli` on the PATH or from Homebrew,
or built in a `whisper.cpp` folder of your home (or one level deeper, such as `~/projects/whisper.cpp`);
a `ggml-*.bin` model in such a `whisper.cpp/models` folder, or a whisper.cpp model inside Audio Hijack's
(`~/Library/Application Support/Rogue Amoeba/Transcription Models`) or MacWhisper's folder, found by its content. The largest multilingual
model wins. Documents, Desktop and Downloads are never looked into, since macOS would ask you for
permission. Models of faster-whisper (noScribe, for one) are another format and cannot be used.

**Installing.** A tap on the microphone with no computer ready, or a long press on it, opens **Voice input**:
every computer with its state, the copies it uses and, on a Mac with Homebrew, **Install** for what is
missing: `brew install whisper-cpp` for the program, and the `large-v3-turbo` model (about 870 MB, resumed
after a broken connection and checked against its hash) into `~/.cache/agent-deck/whisper/` only if no model
was found. On Linux, install whisper.cpp so that `whisper-cli` is on the PATH.

**A long dictation is not lost.** The recording is cut into pieces of 10 to 18 seconds at a pause, so a
word is never split. Each piece is kept in the browser (IndexedDB) and sent on its own; its text joins
the draft in the order it was spoken. The piece being spoken is saved every three seconds, so a closed
tab, a reload or a lock screen loses at most those seconds. A piece that cannot be recognised (the computer
is asleep, no connection) waits and is sent again, after a reload too; the line under the field says how
many wait. Text meant for a session of another computer waits until that computer is chosen again.
The screen is kept awake while recording, since a phone that locks stops the microphone. **Voice input**
also keeps the text of every dictation for a week, so a draft lost with a tab can be copied back.

A project's conversation and the answer to a task's question have the same microphone. The text goes to the
field it was spoken to, whatever is open by then; leaving the project's page stops the recording and keeps
what was said.

The browser allows the microphone only over https (or `localhost`): open the panel at its https address,
not at a plain `http://100.x.y.z:8790`.

## Containers on another computer

Agents can run on one computer while their containers run on another: for example a small server
that is always on, and a strong desktop that builds images and runs test stacks.

1. Connect the computers in **Settings → Server** (each runs its own DeckAway).
2. In the **Containers** card, switch on the computers that may run containers. A Docker that is installed
   but closed is opened by the panel, then and whenever a command arrives (Docker Desktop, OrbStack, Colima,
   rootless Docker); "Docker not found" means it has to be installed or started by hand.
3. Choose one of them when you create a session (**Containers** in the new-session dialog), or later at the
   bottom of the status bar, which names the session's computer on the left and its containers' computer on the right. **Default for new sessions** in the same card presets that choice.

From the next new or restarted agent session, `docker` and `docker compose` in that session talk to
the chosen computer's Docker. The commands do not change, and there is nothing to configure between
the machines: the panels pass the connection over Tailscale with the login they already have. The
agent is told at the start of the session where its containers run. Each marked computer also gets
a Docker context named after it, for use by hand: `docker --context red ps`.

What is different from local Docker:

- **Local folders are not there.** A bind mount of a folder on the session's computer
  (`-v ./src:/app`, compose `volumes: - ./src:/app`) does not work. Put the code into the image with
  `COPY`, use named volumes, `docker cp` or `docker compose watch`.
- **Ports open on the other computer.** A container published on port 5432 is reached at that
  computer's Tailscale address, not at `localhost`.
- **A sleeping computer runs nothing.** The Docker command then says which computer does not answer;
  it never falls back to the local machine silently.
- Marking a computer gives every DeckAway connected to it full control of its Docker. Only the
  computer the others are connected to can send its containers elsewhere in this version.

## Project panel: changes, commits, files

Changes, Commits, Feature groups, Files and Questions share one panel with five tabs. On a wide screen it is
a sidebar on the right: the sidebar button at the right end of the session bar (like the one on the left)
shows and hides it, it stays open while you switch sessions (showing the open session's project) and is
remembered in this browser. Drag the inner edge of either sidebar to change its width (double click for the
default). On a phone it is a drawer like the menu, mirrored: swipe from the right edge or tap the sidebar
button at the top right; swipe it back or tap beside it to close. The phone's session bar keeps only search,
**⋯** and that button. In the drawer the tabs sit at the bottom, under the thumb, and code shows one narrow
line-number column; the code font size is in **Settings → General** (a wide screen also has A−/A+ in the panel). **Changes** shows what is not committed yet, or the last commit when the tree is clean.
With several git worktrees the panel shows the one the agent last named in its output (its path or branch),
marked "auto"; the picker next to the repository name chooses another.

## Project files

The **Files** tab of the project panel browses the session's folder and everything else in your home folder. Text files
up to 1 MB (including `.env`) open in an editor: copy from them, paste a secret in and save, or create a
new file — new files are private (`0600`), existing ones keep their permissions, and a file that changed
on disk after you opened it is never overwritten. The panel's own settings folder (`~/.config/cc-panel`)
is not shown. Any file can be downloaded, up to 40 MB, with the button at the end of its row in the list
(no need to open it) or from the open file. On an iPhone or iPad with the panel on the Home Screen the file is offered through the share sheet
(**Save to Files**), because such an app has no downloads. Works for
sessions on connected computers too.

<img src="screenshots/mobile-file.png" width="260" alt="Editing .env in Project files">

## Change history

The **Commits** tab of the project panel shows the commits of the session's repository: subject, author, time and line
counts; tap one for its full message and a diff per file with line numbers.

The **Feature groups** tab is always ready: the panel sorts new commits into features in the background, a
few at a time, so nothing has to be started or waited for. On top, **Now** shows who works on what: each
author with a commit in the last 7 days and the feature of their latest commit (Denis on the terminal
security, Pasha on the booking card). Commits the model has not sorted yet are listed as plain commits, then
the groups with their summary, authors, commit count and combined diff collected per file.

- Every 5 minutes the panel looks at the repositories of this computer's sessions (all worktrees share one
  history) and quietly fetches them every 15 minutes, so a collaborator's pushed branches show up by themselves.
- A pass starts when the newest new commit is 10 minutes old (an agent committing in a row is sorted once)
  or 20 commits wait; **Sort now** skips the wait. It sends only the existing group titles and up to 40 new
  commits: subject, author and file names, never code.
- Models, tried in this order: Claude Haiku (`claude -p`, no tools) and Codex's light model (`codex exec`,
  read-only sandbox without network) on your subscription, then Kimi with a saved key, then the first
  LM Studio model. Both CLIs run in an empty temporary folder; the answer only places real commits.

<img src="screenshots/mobile-commit.png" width="260" alt="A commit with its diff"> <img src="screenshots/mobile-groups.png" width="260" alt="Feature groups">

## Screenshots from agents

<img src="screenshots/mobile-images.png" width="300" alt="Agent output with clickable screenshot thumbnails">

When an agent prints the path of a PNG, JPEG, WebP or GIF file — absolute, `~/…` or relative to the
session folder, even if the terminal wrapped it across lines — the **Screen** view turns the path into a
link and shows a thumbnail under that line. Tap it for a full-screen viewer: swipe or use ←/→ between
screenshots of the same screen, **Open original** for full size. A file is served only while its path is
visible in that session's recent output, only as a real raster image (never SVG), up to 25 MB.
Thumbnails are scaled down to 480 px with `sips` on macOS or ImageMagick on Linux when available
(cached until the file changes); otherwise the original image is used.

The panel also copies each picture when it appears (`~/.cache/agent-deck/gallery`, private), so it stays
after the path scrolls away, the agent overwrites `/tmp/shot.png` with a new one or deletes the file: the
Screen view falls back to that copy. Up to 200 pictures and 300 MB per session, each kept for 30 days.

## Questions from agents

An agent that needs your decision and can carry on without it, a duty run every half hour above all, leaves
the question in the **Questions** tab of the project panel (the question mark) instead of the chat, where it
would scroll away. Agents learn how from the panel when a conversation starts, resumes or is compacted; the
command is `integrations/decisions.py` of this install (`ask` with the question as JSON, `list`, `done`).
The tab shows them for every session on every connected computer, newest first, with a count on the
session, on the tab and on the sidebar button; each answer goes to the computer its question came from. Tap an offered answer, type your own or dictate it with the
card's microphone; the draft is kept on the computer, so another device shows it. **Send** (or **Send all
answers**) types one message per session once that session is free; the agent also sees the answers in its
`list` until it marks them done. **Not needed** closes a question without an answer. A question belongs to
the session that asked it: once that session is closed, its answer has nowhere to go. Questions and answers
live in `~/.config/cc-panel/decisions.sqlite3` (private); closed ones are removed after 30 days.

Claude and Codex sessions started from the panel are asked to show a finished task on their own: screenshots
of the result and, for anything that opens in a browser, a link on this computer's Tailscale address rather
than `localhost`. **Settings → General → Finished task** turns the request off; it reaches a session at its
next start or restart.

Paths to other files with a folder in them (`/home/me/trip/plan.pdf`, `src/app.py`) are links too: a tap
downloads the file, with the same rules as Project files (inside your home folder, never the panel's
settings, up to 40 MB).

## Secrets for agents

**Settings → Agents → Secrets for agents** keeps named values on the chosen computer: API keys, tokens,
database addresses. The page shows names only; a value is typed once. An agent uses a value by name, in one
command's environment (`vault.py run NAME -- command`) or a project's `.env` (`vault.py write .env NAME`, mode
0600), so it never appears in the conversation. The `deck-swarm` skill and each session's note teach the commands.

A value the computer lacks is asked for in **Questions**: the card names the secret and why it is needed, and
offers **Take from** each computer that has it (DeckAway copies it computer to computer, never through the
page) or a field to paste it. **Don't give** closes the request. The agent gets a message once it is there.
Values live in `~/.config/cc-panel/vault.json` (private) on each computer. No agent gets SSH access for this.
The list shows every computer: which ones have each name, and **To all computers** copies a value to the rest.

## Limits for agents

Agents can plan their day by limits themselves: the `deck-limits` skill (installed with DeckAway) asks this
computer's panel what is left of Claude Code, Codex, Antigravity (Gemini) and Kimi, what should be left at the end
of the limit's current day, the spare or the overspend, which to spend first, and which local models are free to
use. The panel answers from the limits it already shows, so asking costs no requests to the services.

## Agent skills across computers

**Settings → Agents → Agent skills** lists your own skills (not DeckAway's `deck-*`) on every computer, with a
mark per computer: ✓ the same as the shared copy, ≠ another version, — missing. **Share from …** keeps a skill as
the shared copy on the server; **Install everywhere** or a computer's mark installs it for every agent there
(Claude, Codex, Antigravity). The settings files a skill names under `~/.config` (for example
`~/.config/beszel/env` with its password) travel with it, computer to computer, never through the page. A
replaced folder or settings file is moved to `~/.config/cc-panel/skill-trash`. The shared copy (up to 256 KB) and
every computer's secrets are in the encrypted backups.

## Notifications

<img src="screenshots/mobile-notifications.png" width="300" alt="Notification settings: devices, events and test message">

Agent questions and finished work from **every connected DeckAway** arrive as system notifications
on your phone or computer, even when the panel is closed. Tapping one opens that session, on the right
computer. No account with Apple or Google is needed: the panel signs notifications with its own key and
encrypts them for your device, so the push service only relays ciphertext.

Requirements:

- The panel is opened over **HTTPS** (see the `PUBLIC_DOMAIN` install option). Browsers do not allow
  notifications on plain `http://100.x.y.z:8790` addresses. Only the DeckAway you open in the browser
  needs HTTPS: it watches the connected computers and sends notifications for all of them.
- **iPhone / iPad:** iOS 16.4 or newer, panel added to the Home Screen and opened from its icon.
- **Android, Mac, Windows, Linux:** a current Chrome, Edge, Firefox or Safari.

Turn on: **Settings → Connections → Notifications → Turn on notifications**, allow the browser prompt.
A test notification arrives right away. Choose the events (agent questions, agent finished) with the
switches; each device can be turned off there or removed from any other device. On iPhone the app icon
also shows the number of sessions that finished.

## Telegram

<img src="screenshots/mobile-integrations.png" width="300" alt="Telegram integration: linked demo account, delivery switch and private token controls">

Receive questions from Codex and Claude in your bot's private chat and answer by
tapping a button. Codex questions can arrive while the agent continues working;
the panel opens the queued question, selects your answer and confirms it in the
correct session. Claude through Kimi uses the same Claude adapter; native Kimi uses
recognized active terminal menus. Custom text and multiple selections use the panel.

1. Open **Settings → Connections → Telegram → Configure** on desktop or phone.
2. Paste your existing bot token from [@BotFather](https://t.me/BotFather) and save.
3. Follow **Pair my Telegram** and press **Start** in the bot's private chat.
4. Answer a question using its buttons. The bot confirms when the answer reaches the agent. For a
   custom answer (*Other* / *Type something*), reply to the question message with your text.

The decisions agents file for you (the Questions tab) come to the bot as well, one message each, from every
connected computer: the question, its context, the session and computer, a button per offered answer; reply
with text for your own words. The answer is kept on the decision's computer and typed into its session once
it is free, as **Send** in the panel does. A question answered, closed or dismissed anywhere is deleted from
the chat (Telegram lets a bot delete only for two days; an older one just loses its buttons), and so is your
text reply once it went, so the chat holds only what still waits.

**Projects.** What a project's controller asks comes to the bot too, from this computer and every connected one: reply
with text, or tap a button where the project page offers buttons (which repository a task goes to is answered in words
here). The answer goes to that very question; if it was
closed meanwhile, or its computer is off, the bot says so. News of tasks (queued, taken on, mockup, ready, rolled out)
come with their pictures, and "Wait, don't take it" under them cancels the task. Connected computers need DeckAway 3.8
or later; the Telegram card names those that must be updated first.

On wide screens, opening a project replaces the session tabs in the right sidebar with Conversation and Watchers.
Drag its left edge to change the width for both views. Double-click the edge to restore the default.
On smaller screens, Work, Conversation and Watchers stay together above the project.

When a controller detects that Claude or Codex has signed out, it tells you once in the project's conversation
and through the usual project notification, naming the computer. Open **Settings → Agents → Sign in** on that
computer. Settings offers the sign-in button even if an old credentials file is still present. If Codex cannot
reach its sign-in service, the notice says so; restore that computer's connection to the service as well.
The controller immediately tries another suitable agent across stages, repository selection and conversation
replies; watchers also leave the affected agent out. These failures do not count as bad model results or use the
three-attempt failure allowance. With no suitable agent left, tasks ask for sign-in and continue automatically.
Changed credentials allow the next real request to try again; otherwise a real request may retry once every
15 minutes, including Claude sign-ins stored in the macOS Keychain. No extra model request is made to check
sign-in. One short conversation event confirms recovery. The known failure is kept in memory on this computer;
a panel restart forgets it, and the next failed request will report it again. Local models are unaffected.


When a repository has no rollout command, the controller reads its instructions, release skills, scripts and CI
in a read-only step after commit. It saves the discovered command in the project's repository settings and enables
automatic rollout; you can change both there. With no documented procedure, it fetches, rebases onto the configured
main branch (or the default), and pushes there with hooks enabled. Conflicts and push races are refitted automatically.
Only genuine choices such as multiple production environments or missing access ask you a question. Older finished
branches also have **Roll out**, which discovers the command first. Existing commands keep their automatic/manual
setting. Watcher tasks still wait for your release decision; preparation tasks never roll out. Without a remote for
the base branch, the result stays in its branch and the conversation explains why.

Where finished work rolls out by itself, the tasks of one repository are planned side by side, but write code and roll out
one after another, the oldest first, each from the newest main branch; the card says whose end a task waits for. Failed checks, conflicts and
network trouble are settled without you. A question means that this did not help, and says why; a hint in words is enough. For a
serious fault that stays after four fixes there are two buttons: try again, or accept the work as it is.

On Linux the agents need `bubblewrap` and `socat` for their sandbox (`sudo apt install bubblewrap socat`; Ubuntu 24.04 also
needs an AppArmor profile that allows `bwrap` user namespaces). Without it Codex takes no steps, and Claude may run little
more than the project's check command.

When every agent fit for the next step of a task is out of its limit, the task goes on by itself once a limit returns.
Its card and the bot's message have two buttons: **Do it now** tries the agents at once, whatever their limits say, and
**Wait for limits** takes the question away; the card then shows when the limit is expected back.

The bot also says when an agent finishes working (the same event as the "finished" notification). With
notifications on a device as well, each event is told once: Telegram gets the questions and the finished work
that waits for your answer or approval, a notification the rest. Without subscribed devices, or when no
device's push service accepted a notification, Telegram gets it instead.
Both carry the session's summary, rewritten at that moment by a model of the session's own provider:
what the goal was, what is done and what is next. It can take up to 30 seconds to arrive.
Reply to that message with text and it is sent to that session as the next prompt, on whichever
connected computer it runs; the bot confirms it. A reply is refused when the session was closed or has
an open question. The **Tell me when an agent finishes** switch in the Telegram card turns these
messages off.

The pairing link contains a one-time code and expires after ten minutes. The panel
gets the administrator's user/chat IDs from that authorized `/start` message;
an ordinary `/start` does not grant access. Only the paired account can answer.
Pause delivery with the switch or remove the token from the integration card.
Use a dedicated bot without another polling consumer or webhook. No public server
address, webhook endpoint or extra dependency is needed.

**Several computers, one bot.** Telegram delivers button taps to a single receiver,
so configure the bot only on the DeckAway you open in the browser and connect the
others in **Settings → Network → Other DeckAway instances**. Their questions arrive
in the same bot, labelled with the computer name, and answers are relayed back through
the authenticated gateway. Leave Telegram off on the connected computers: if the same bot is
still on there, Settings warns and offers **Turn off on <computer>** right in the Telegram card,
whose **⋯** menu also disconnects the bot here.

Settings stay in JSON files. Telegram credentials and pairing are in
`~/.config/cc-panel/integrations/telegram.json`; the durable question outbox is in
`questions.sqlite3` alongside it. Both files are private (`600`), and SQLite needs
no database server. Tokens are never returned to the browser or committed to git.
Answers are protected against stale buttons, repeated clicks and uncertain replays
after a restart. See [integration setup and architecture](integrations.md).

## Backups

<img src="screenshots/desktop-backups.png" width="760" alt="Backup settings: status per computer and restore">

**Settings → Backups** protects DeckAway settings, integration keys (Telegram, Kimi,
LM Studio, connected computers) and agent logins (`~/.codex/auth.json`,
`~/.claude/.credentials.json` on Linux, `~/.config/gh/hosts.yml`). The panel login and
password are set by the installer and are not part of a backup. On macOS the Claude login is read
from and restored to the Keychain, so no plaintext copy is written.

1. Click **Turn on backups** and store the recovery code (`AD1-…`) in a password manager.
   It is shown once; without it a backup cannot be decrypted on a new computer.
2. The DeckAway you open in the browser gives the same key to every connected
   computer, backs up each of them daily (and on **Back up now**) and keeps every copy on
   every other computer. Each computer keeps its last 14 copies per machine.
3. To replace a dead computer, install DeckAway on the new one, connect it under
   **Settings → Network**, then pick its backup and **Restore to** the new computer. To
   rebuild the main computer, connect any surviving one, choose it as the copy source,
   enter the recovery code and restore. **Download this machine's backup** gives an
   offline `.adbk` file for **Restore from file**.

Backups are encrypted with AES-256-GCM (`cryptography`), so other computers only hold
ciphertext; backups made by 1.5.0 remain restorable. Restoring first backs up the state it replaces, writes files only to their
known locations with `600` permissions and restarts the panel; tmux sessions keep running.

## Security

The panel gives a shell to whoever logs in. On Ubuntu it runs as the dedicated unprivileged
user (with rootless Docker); on macOS it runs as your logged-in Mac user. Keep the password private, and prefer the default Tailscale-only setup unless you need public
access. Answering in the local network is a separate switch per computer, off by default: there the
connection is not encrypted. A direct terminal (per computer, on by default; it waits until the tailnet has HTTPS Certificates on) listens on the
computer's Tailscale address, port 8791 (`AGENT_DECK_NEAR_PORT`), with Tailscale's certificate. It
serves nothing but terminals, each under a link that names one session and the page allowed to frame
it, signed by that computer and valid 12 hours; logging out ends these links too. The computer's name
appears in public certificate transparency logs once Tailscale issues the certificate.

A sign-in lasts 90 days. Logging out ends that browser's sign-in at once, also any copy of its cookie;
other devices stay signed in. Changing the password ends every sign-in. The login page never shows the
account name.
