# DeckAway

[![Tests](https://github.com/matacoder/deckaway/actions/workflows/tests.yml/badge.svg)](https://github.com/matacoder/deckaway/actions/workflows/tests.yml)

**Your coding agents keep working. You check in from anywhere.**

Start a task at your desk, close the laptop, and answer the agent's next question from your phone with one
tap. DeckAway is a self-hosted page for [Claude Code](https://claude.com/claude-code),
[Codex](https://github.com/openai/codex), Antigravity, Cursor, Copilot and other agents running on your own
computers.

```bash
curl -fsSL https://raw.githubusercontent.com/matacoder/deckaway/main/get.sh | sudo bash
```

One command on a Linux server. [macOS, Windows, Docker, SteamOS](#install-anywhere) are one command too.

![DeckAway on a desktop: sessions of two computers, an agent's finished task with its screenshot, and the diff beside it](docs/screenshots/desktop.png)

## Why

| Answer with one tap | See what the agent built | Everything in your pocket |
|:---:|:---:|:---:|
| <img src="docs/screenshots/mobile-question.png" width="260" alt="Phone: an agent's question with answer buttons"> | <img src="docs/screenshots/mobile-images.png" width="260" alt="Phone: screenshots the agent made, inside its output"> | <img src="docs/screenshots/mobile-sessions.png" width="260" alt="Phone: sessions of two projects in one list"> |

- **Nothing stops when you leave.** Sessions live in tmux on your machine. Close the tab, lose the connection, reboot: the agent is still there.
- **Agents ask, you answer in a tap.** A question arrives as a phone notification or a Telegram message with the answer buttons on it. Project questions, news and controller replies come to the same chat from every updated computer. Use Reply on news or a controller message to continue the project conversation.
- **You see what was built.** Screenshots the agent made open inside its output; the diff, commits and files are one swipe away; "finished" says what was done in one sentence.
- **All your computers in one list.** A server, a laptop and a GPU workstation show as one workspace, and heavy `docker` runs can go to the strong machine.
- **Private by default.** Reachable only over your own [Tailscale](https://tailscale.com) network. No DeckAway account and no DeckAway cloud: the panel runs on your machine and talks only to the agents you installed.

## What is inside

| Waiting for you | Review on the go | Any agent, any model |
|:---:|:---:|:---:|
| <img src="docs/screenshots/mobile-inbox.png" width="260" alt="Phone: every session that waits for an answer, in one list"> | <img src="docs/screenshots/mobile-commit.png" width="260" alt="Phone: a commit's diff with a comment for the agent"> | <img src="docs/screenshots/mobile-new.png" width="260" alt="Phone: starting a new session with a choice of agent and repository"> |

- **Agents:** Claude Code, Codex, Antigravity CLI, Kimi Code, Cursor, GitHub Copilot, OpenCode, Qwen Code or a plain terminal, one per tab, grouped by project.
- **Watchers:** ask the controller to monitor Bugsink, Beszel or VictoriaLogs. Confirm access in Watchers. Checks use no model. Automatic diagnosis is optional and waits for permission to fix. For other sources, open a project and choose Watchers beside Conversation. Follow a Telegram group, folder, agent conversation, error log or public HTTPS page. The first check sets a baseline. Local models have priority, and cloud analysis requires an explicit choice. Review the full suggestion in the queue before any work starts. Releasing a watcher task always takes a separate tap.
- **Find project repositories** scans nearby folders and accessible GitHub organizations. Review evidence and commands before connecting any matches. Daily checks and model evaluation are optional.
- **Projects:** choose the controller in any "+", optionally select repositories, then write or dictate a request. Standalone files get a project folder automatically. Attach files if they help (the controller looks into screenshots, PDFs and text files itself); what you add later joins the task it belongs to, even while it is being done. It finds the repository the work belongs to, or asks you, plans the work, gives each step to Claude, Codex or Antigravity by their limits, draws a mockup before the code and shows the screen before and after in one gallery, has code, design and the user's journey reviewed, and leaves a commit on its own branch, with the whole history to open. Missing worktrees in a configured pool are created and checked on demand. Set concurrent tasks per project from 1 to 10 (default 2). During working hours the queue fills free working copies without an hourly cap. It shows who holds each slot and when agent quotas return. Start now can skip a named prerequisite after you confirm. A task that runs out of limits waits and goes on by itself when they return, or at once on your tap. Open a task to see each step’s authors, reviews and returns. Compare models on reviewed attempts over the last 30 calendar days. Ask for it, and your own local model writes the code; work that had to be sent back stays marked "Bad result", so you see when a better model is needed.
- **A project from GitHub:** pick a repository of your account; the panel downloads it, prepares it and tries its checks. A repository can bring its commands in `.deckaway/project.json` (see this repository's own).
- **Board:** every agent on every computer at a glance, as tiles by project or computer: what each is doing, questions answered in place, a short reply without opening the session, or "no reply needed" for work that only has to be seen.
- **Models:** your subscriptions, any Anthropic-compatible service, or local models from LM Studio with no quota. One line under the message field shows what is left of each subscription and whether the local model is free or how fast it writes.
- **Questions from agents in one place:** decisions an agent needs from you during a duty run or a long task wait in the side panel (one session or every session of a computer) instead of scrolling away in the chat; answer by tapping, typing or dictating, from any device, one by one or all at once.
- **Skills for every agent:** support duty (chats, monitoring, logs, tasks in Dotasker or any tracker), the next task (parallel work trees, work given to other agents as the limits allow) and server setup (Dokploy, Uptime Kuma, Beszel, Bugsink, VictoriaLogs, backups), placed where Claude Code and Codex find them; each project keeps its own settings in `.deckaway/`.
- **Cleans up after agents:** dev servers, emulators and test runs an agent left in the background are listed with their memory and stopped in a tap; closing a session stops what it started.
- **Fast terminals from far away:** with a gateway on a server, a computer's terminal can still come straight from that computer over its Tailscale HTTPS name, so typing does not travel to the server and back.
- **Limits at a glance:** what is left of each subscription and whether you are ahead of plan.
- **Send later:** hold a prompt until a set time, a free session or a limit reset.
- **An icon on your own computer:** the macOS menu bar, the Windows notification area or a Linux desktop's tray shows the version, agents and limits, and opens the panel as an app window with a working microphone.
- **Dictation:** speak instead of typing; whisper.cpp on your own Mac recognises it, and a ten-minute dictation survives a lost connection.
- **Review:** changes, commits grouped by feature, a file browser with an editor, where several files are picked at once and shared together (to Photos or a chat on a phone) or downloaded; tap a line to comment on it for the agent. A Markdown file named on the screen opens rendered, and comments on its paragraphs go to the agent as one review. A folder printed on the screen opens in the file browser on a tap. Paths and commands of the agent's last answer, whole even when the terminal wraps them, are chips under the screen: copy, open or download, or run in a terminal of its own. The next step Claude Code suggests in its empty input box is a button that sends it.
- **Yours to keep:** encrypted backups of settings and sessions; 16 interface languages; five themes (dark, warm light, black for OLED screens, blue-grey dusk, fresh mint) or the system's.

## Install anywhere

| Where | Command |
|---|---|
| **Linux server** (Ubuntu, Debian, Raspberry Pi OS 64-bit) | `curl -fsSL https://raw.githubusercontent.com/matacoder/deckaway/main/get.sh \| sudo bash` |
| **macOS**, without sudo | `curl -fsSL https://raw.githubusercontent.com/matacoder/deckaway/main/get.sh \| bash` |
| **Windows 11 x64**, Windows PowerShell | `irm https://raw.githubusercontent.com/matacoder/deckaway/main/install-windows.ps1 \| iex` |
| **Docker** | `git clone https://github.com/matacoder/deckaway.git && cd deckaway && docker compose up -d --build` |
| **SteamOS** | `git clone https://github.com/matacoder/deckaway.git ~/agent-deck && ~/agent-deck/install-steamos.sh` |

The installer prints the address and how to get the login and password. Closed the window? The sign-in page ("Where are the login and password?") gives the command that prints them again on that computer. Then:

1. Open the address and log in.
2. Sign in to your agents in **Settings → Agents**.
3. On a phone, add the page to the Home Screen.

On Windows 11 x64, sign in to Tailscale first. DeckAway runs under your Windows account and opens PowerShell sessions on your Windows drives. The controller also runs natively using your Windows agent sign-ins; install Git for Windows for repository commands. See [native controller limits](features/controller.md#native-windows). If you want a Linux environment for your agents, use the separate [WSL2 installer](docs/install.md#windows-11-wsl2).

Your own domain with HTTPS, a Russian interface from the first launch, memory limits and the other options:
[Installing and updating](docs/install.md).

## Learn more

- [deckaway.mtkv.ru](https://deckaway.mtkv.ru): the project's site, in Russian.
- [Using DeckAway](docs/guide.md): how it works, the phone, notifications, Telegram, the project panel, backups, security.
- [Agents, models and several computers](docs/agents-and-computers.md): LM Studio, other agents, connecting your machines into one list.
- [Installing and updating](docs/install.md): every platform in detail.
- [Architecture](docs/ARCHITECTURE.md): components, trust boundaries, design choices.
- [Details and troubleshooting](docs/DETAILS.md) · [Tests](docs/TESTING.md) · [Contributing](CONTRIBUTING.md) · [Security policy](SECURITY.md) · [Changelog](CHANGELOG.md)

**Security.** The panel gives a shell to whoever logs in. Keep the password private and prefer the default
Tailscale-only setup unless you need public access. [More](docs/guide.md#security)

[MIT](LICENSE)

<sub>Screenshots use demo data. Formerly Agent Deck: installed paths and service names keep the earlier name, so updates continue to work.</sub>
