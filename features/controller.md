# Controller: one conversation per project, every agent behind it

Start with a name and a message. Standalone files go into a private Git folder under the configured projects directory when no existing repository fits. Settings show the path. If the folder goes missing, the next standalone file task creates an empty one there. It cannot restore earlier files. Saving requires a clean main branch. Finder and Windows metadata are ignored. If interrupted, keep the task branch, resolve local changes and retry. Computer maintenance requests such as Docker cleanup receive instructions for opening a regular agent.

The owner wants to steer ideas, not terminals: talk to one controller of a folder, which splits the work, gives
each task to Claude, Codex or Gemini by what their limits allow, checks the result and keeps the duty.

Researched independently by Fable 5.2, GPT-6.3 Astra and Gemini Neon, merged here. All three arrived at the same
core. It replaces phases 3-6 of `harness-of-harnesses.md`, where the orchestrator was a skill inside one agent's
session. The owner's decisions of 2026-12-30 are in the next section and win over the rest. It becomes 3.0.

## Finding related repositories

Use **Find project repositories** in Work or ask the controller in the conversation. The controller checks the projects folder and siblings of connected repositories up to three levels deep. It skips symbolic links, hidden folders, worktrees and node_modules. It reads the repositories visible to the signed-in GitHub CLI and follows organization lists across pages. Other computers only supply identities for already connected folders. Missing access can leave gaps.

Search settings let you name organizations and opt into daily checks. A paused project skips automatic checks. By default the controller uses organization membership and references in tracked code. You can choose a local model, Claude or Codex. The chosen provider sees the project name and allowed repository names, descriptions and match signals, including unrelated candidates. Unknown visibility counts as private. Rejected suggestions stay dismissed until restored.

Selecting a result shows its commands. Confirm to prepare the reviewed revision. A different offer requires another confirmation. For a local result, preparation and retries use the latest commit in the selected folder. Later tasks use the configured base branch or the remote’s default branch, falling back to HEAD when no remote branch is known. A search sends a single project update and creates no coding task.

## Worktree preparation

List only task paths in `trees`. Leave duty trees out. The controller prefers clean registered worktrees, then unfinished ones, then missing paths. New worktrees start detached at the configured base. External parents must already exist. Keep project-specific ports and stand names in the setup command. The controller never expands a full pool.

Setup runs on onboarding and for new permanent copies. With no pool, opt in to setup per task with `each: "yes"`. Make setup repeatable. Keep dependencies and private settings ignored by Git or outside the checkout. Tracked changes and unignored new files are removed before the trial and after it. Temporary task copies skip the trial. A failed trial retries from setup in the reserved copy.

Automatic rollout keeps the checkout through commit and ship. A later manual rollout prepares a missing or unfinished checkout before restoring the task branch. While the pool is busy it retries every minute until cancelled. An error stops the wait and appears in the conversation. Only the program executes the ship command. When it is empty, the read-only rollout stage reads repository instructions, release skills, scripts and CI; it validates and saves the documented command with automatic rollout enabled. An owner edit made meanwhile wins. Without a documented procedure the program fetches, rebases onto the configured base (or default branch), and pushes HEAD there, with hooks enabled. Rebase conflicts abort and exit 75; a push race also exits 75 so the controller refits. Discovery is serialized per repository and retries three failed agent answers before asking. Ambiguous production targets or missing access may ask the owner; answers return to rollout. Older finished branches also offer Roll out and use discovery first. Preparation tasks never roll out; watcher tasks retain their release decision. A repository without a remote for its base finishes in its branch with an explicit explanation.

## Starting a queued task

The queue names unfinished prerequisites. Start now asks before starting without their changes.
It bypasses hours, project pause and retry delays. Repository preparation, the project’s active
slots and available working copies still apply. The queue shows the reason and any retry time.
Set simultaneous tasks per project from 1 to 10 (default 2). The hourly limit is retired.
Each task with an assigned worktree holds a slot through questions, reviews, quota waits and waits to write.
Lowering the setting leaves existing work alone. Repository selection uses no tree. Preparation and manual
rollout check capacity before taking one. A blocked repository does not delay others in the same queue.
An exhausted first agent pool leaves the task queued. An explicitly requested busy local model is retried in 30 seconds; automatic loans use cloud immediately.
The computer serving the model reserves it across requests for one controller build at a time.
Update older providers to enable reservations. Automatic rollout keeps one writer per repository.

Earlier pages can raise priority but cannot remove a prerequisite.

## The owner's decisions (2026-12-30)
- A project, not a folder: several repositories, also on other computers , which the controller may
  find and add itself; several working groups (Telegram chats where people write what they want).
- Work starts without asking. A notice "taking this" with "Wait, don't take it" replaces approval; it is held two
  minutes, then goes. A question only when the answer changes the result for people, money or data.
- Every task: journey, architecture, architecture review, build, the project's checks, code review, design review
  (when something visible changes), journey review. Design and the journey are where the work is weakest today.
- Originally one task an hour, superseded by project concurrency in 3.15. "С 23" was unclear: 10:00-23:00 is assumed, a setting per project.
- Duty may spend 10% of a day's share; it settles what needs no code and files the rest in the project's own tracker.
- History of every run: agent, task, each review, how often redone, log, result. Never the model's thoughts.
- The sidebar is grouped by project; sessions can be folded away.
- One entry point, a project manager: the owner says what is wanted and gets it back finished. A wish starts at once,
  beside a running task if need be; only what "can wait" goes to the queue with its working hours.
- Every task shows five phases: planning, design, building, review, rollout.
- DeckAway is its own first project: the controller is improved by tasks given to that controller.
- Pilot of another project, afterwards.
- Mockups as pictures before the work, and pictures of the result, for every task with a screen.

## 1. A program with a replaceable brain
- `integrations/controller.py` + `controllers.sqlite3` (0600). Clocks, limits, queue, locks, permissions, checks
  and duty are code. A model is asked only for judgment: understand the owner, split an idea, write a brief,
  weigh a result. It returns JSON by schema; the program acts.
- The conversation, tasks and decisions belong to DeckAway. Any model can continue them; a restart, an update or
  a spent limit loses nothing.
- Rejected: a model with tools as the orchestrator. Its memory, timers and limit are one vendor's.

## 2. Which model is the brain
- A light, quick model of the vendor with the most spare, among those the owner allows. It stays: a switch only
  when its limit is nearly gone, or it is over pace while another has plenty, and then at most once in 30 minutes,
  between turns. The owner can pin one. Every switch is a line in the conversation with its reason.
- A new brain gets the folder's memory, open ideas and tasks, and the last turns as text: about 4-6 thousand
  tokens. The same vendor resumes its own conversation.
- Rejected: another vendor every turn (cold cache each time, plans that change style).

## 3. Speed
Measured 2026-12-30 on the server, one-word answers, one run each: time to the first text.

| | cold | first turn of a new process | next turns |
|---|---|---|---|
| Claude, stream-json (Haiku / Opus low) | - | 2.8 / 2.9 s | 0.6-0.7 / 0.8-1.0 s |
| Codex Sol low, app-server | 6.3 s (`exec`) | 3.6 s | 1.3-1.6 s |
| Gemini Helium low, stream-json | 5.0 s (`-p`) | 2.6 s | 1.3-1.4 s |

- One warm brain process per controller in use, started when its page opens, closed after 10 idle minutes.
- No model at all for: limits, what runs, stop, pause, duty on and off, proof, approve. Drawn from kept state.
- Codex app-server is marked experimental: `codex exec` stays as the fallback.

## 4. Delegation
- A run is the agent's headless command inside its own tmux session, hidden from the session list, events in a
  file. It survives a panel restart, `leftovers.py` sees it, and one tap shows it or takes it over.
  (Fable: ordinary interactive sessions, hard to know when done. Astra: plain headless children, lost on update.)
- A run that writes gets its own git worktree; reading runs share the folder. Runs never push, deploy or delegate.
- Who gets it: first who is fit for this kind of task and allowed by the project, then who has the most spare.
  Not equal shares: those give hard work to the wrong model.
- Before a start the expected cost (S/M/L, learned from real runs) is reserved in each window, so parallel runs
  do not spend the same remainder. 10% of each window stays for the owner.
- A limit in the middle: a reset within 15 minutes is waited for; otherwise another vendor continues in the same
  worktree from the brief, the diff and what was left.

## 5. Checking
- First the project's own checks, run by the program. Then, for anything not small or risky, a reviewer of
  another vendor who sees the goal and the diff. Then the brain compares with what was asked.
- Every check has its own number of returns (`controller_recovery.py`); reviews of polish then pass with a list of what is left, real faults stop with the reason. Technical trouble is never a question before the program has tried its own way out (18 + 4 tasks studied on 2026-12-31: none of the questions they asked needed the owner).
- The owner sees a proof: was -> now, checks, size of the change, screenshots, the reviewer's verdict.

## 6. Shared memory
- Per folder, at most 12 KB: owner's decisions, facts about the project, current dangers, latest results. Each
  with date and source; a fact about a changed file is marked stale. Private in the panel, editable by the owner.
- A brief gets only the relevant part. Never: secrets, clients' data, raw transcripts. Text from chats is quoted
  as data and never becomes memory by itself; permissions are enforced by code.

## 7. Watchers

Ask the controller to watch Bugsink, Beszel or VictoriaLogs. It records each request with the conversation reply. The project computer checks its repositories’ deck-support profiles and local credentials. A shared key needs confirmation on Watchers before discovery. Select a project, servers or containers there. A manual key is a Bugsink bearer token, a Beszel token or email:password, or a VictoriaLogs token or user:password. Use an HTTPS origin without a path. Plain HTTP is limited to loopback IPs. Credentials stay in the computer vault.

Monitoring reads existing incidents, including the last hour of matching logs, without a model. Log windows overlap by five minutes. Oversized windows split until one second, then retry from the previous cursor if incomplete. Very late events and expired data can be missed. First approval starts work. Optional automatic diagnosis on a monitoring card starts up to five tasks per rolling day across the project. It pauses before setup or file changes. Confirm the fix and later the release separately.
Open Watchers beside Conversation. Each project has its own schedule. Checks run without a browser, with two slots per computer and local checks first. Pausing the project stops checks. Project hours and pace apply to approved tasks. The next interval starts when a check ends.

- Add the paired bot to a Telegram group and allow it to read messages in BotFather. The group appears after the bot receives a message. The project waits for subscription confirmation. The bot stores text only for subscribed groups, for up to seven days or 20,000 messages per group. Delivery resumes after a disconnected project returns. Each project inbox keeps at most 20,000 messages per watcher for seven days from receipt, including during pauses and while waiting for proposal review. The card reports dropped messages until acknowledged. Edits and media are excluded.
- Choose a session on the project computer, a regular log file, a folder (names of new and changed files directly inside it, up to 2,000 entries), or a public HTTPS page (visible text, UTF-8, up to 512 KiB). First access sets the baseline. A replaced log starts at the beginning of the replacement.
- A local worker lease is the default. Selecting Claude or Codex sends changed data to that provider. Cloud calls share a rolling cap of 48 per project per day. Empty checks need no model. A failed check keeps its input for retry. Each failure doubles the delay up to four hours or the configured interval if longer. Success restores the schedule. Two consecutive failures open a help request.
- Up to three suggestions enter the queue per check. Remaining suggestions wait in the database. At 20 pending suggestions, review some before collection continues. Repeated titles can add evidence to a pending suggestion. Approval checks its revision and creates one queued task in a single transaction. Telegram can approve a suggestion when its full text fits, or reject it. A separate release decision is required even in automatic repositories.

## 8. The screen
- Idea -> tasks -> proof. A terminal is a detail of a task.
- First: limits, what waits for the owner, ideas in work, the field to say something. The plan of an idea shows
  who does each step. Desktop adds folders on the left and the chosen task with its proof on the right.
- Limits: per vendor the week and the 5 hours, what is reserved, and which one is the brain.
- Beside today's sessions, which stay. Questions are the same as in the Questions tab and Telegram.
- Not built: agent graphs, a kanban, live terminals in cards, streams of tool calls, a model picker per task.

## 9. To fix first
- Claude's 5-hour window was removed from the limits on 2026-10-02 (c5c42f3); the controller needs it.
- `limits_plan.verdict` joins Antigravity's two separate groups: one spent group blocks the other.

## 10. Rules of the subscriptions
Only the vendors' own unmodified programs under the owner's sign-in, never their tokens, no rotation of accounts.
Anthropic counts `claude -p` in the subscription now; that has been under change. Unattended work for third
parties' messages is the grey part with every vendor, one more reason for a duty that is code. Paid overage
off where the vendor lets it be.

## Phases
1. Built: project with repositories of this computer, conversation, agent by limits, the pipeline with all reviews,
   notices with cancel, pace and hours, history. The result is committed in `deckaway/task-N`, then released by the configured or discovered ship command.
2. Built: a repository's own settings (fixed trees, base branch, commands for screenshots, tracker and commit), a mockup
   before the code and pictures before and after. The rollout uses the repository's command, automatically when enabled or on a tap; a missing command is discovered and saved automatically.
   The page opens these pictures in the panel's one viewer. A result hides the mockup; work sent back hides the earlier
   result (`redo` in the task) from the page until it is built again, while its builder still gets those pictures.
3. Duty as code, working groups.
4. Repositories on other computers; finding them; several tasks at once with reserved limits.

Files of the owner (3.3.0):
- They belong to a message, not to a task: a file sent before a clarifying question must reach the task made after it.
  The model of the conversation names the files a task needs; a task without that choice gets those of its request.
- Kept with the conversation on the project's computer, never in a repository. Drafts lie among the uploads and leave
  after seven days; sent files stay.
- The agents of the stages get paths.
- The model of the conversation sees what is in the files (3.12.0): a program decides by content what each one is. Text goes into
  the brief between random marks, after all our own rules; pictures and PDFs are copies in the empty folder it answers from. Codex
  takes pictures with the request itself, and no PDF. The model is told no path of the stored files, and of a file it cannot see
  it is told why and what to ask for instead.
- New files come first, then the latest of the earlier messages the model is shown. What was sent in a task's card is never new here.
- Claude may only read, and only in that folder (`--restricted`); Codex has its commands switched off; Antigravity receives only
  inline text and the names and reasons for unavailable attachments. Its plan mode does not guarantee confined reads.
  Claude must return a successful Read matching the temporary copy. Codex receives inline images with the request.
  The controller tries other available readers for up to 240 seconds and allows 300 seconds overall including a text fallback.
  It retries missed pictures on later messages for up to three conversation turns. Earlier files go to a new task,
  addition or answer when identified by number or when the owner answers a clarification question
  about a request with unassigned files. Remote downloads use separate request slots from project updates.
- The signed-in page opens pictures and downloads files by message and index. The project computer supplies their names.
  An upload failure stays in the draft. Retry before reloading, choose the file again after reloading or confirm sending without it.

Several messages, one task (3.7.0):
- The model of the conversation sees every open task with its request and additions and only names the task; the program decides, at
  the moment of the change, whether it can still take it (`takes`: open, not a preparation, not at the commit or the rollout).
- What is new is told by `heard` of the project, moved once a usable answer came and before anything is done: a wish may be lost by
  a stop in between, which the owner sees, but it is never done twice.
- Any addition to begun work returns it to the plan, however small: slower, but nothing is finished without it. It is not a round.
  A task that waits for an answer keeps its question; it is planned again after the answer.
  Words in the conversation do not answer the question with two buttons (`choice`): a cloud agent takes over only on the tap.
- Code already written is kept under `refs/deckaway/aside/N` while the plan, the data and the mockup are made on a clean tree, and is
  laid back when the building begins, with the notes that were still to be fixed. Reports and pictures after the plan are dropped.
- Wrong joining is worse than a double, so: in doubt a question, always a notice, and an addition can be taken out by words.
- The project's own commands still get only the first request in `DECKAWAY_BODY`: a long history could exceed the system's limit.

Project conversations, questions and news in Telegram

- With Telegram enabled, every controller response goes to the paired private chat, including project details and errors.
  Reply with up to 4000 characters to any part or to task news. The project keeps the text with the rest of the conversation.
  Older messages include a short quote and news replies include the task title. Replies to task questions still answer the task.
- The bot keeps message links while the bot, computer and project remain connected. Clearing or pairing the bot resets links.
  When a computer is offline the bot queues replies in order for up to 24 hours. Turning Telegram off discards pending replies.
- The separate conversation cursor starts at most one hour back and skips time when Telegram was disabled.
  Older open conversation questions are included separately. Update both computers to get replies and answer news.
- The computer with the bot comes for them; a project's computer sends nothing. It need not know who has the bot, and what was not
  collected waits there for a week.
- A question is read from the state of the task, never from a queue: it is in the chat exactly as long as it is open.
- An answer names its question (`<database>.<task>.<number of the question>`), and the project's computer checks the name under its
  lock. So an answer may be tried again safely, and one to an earlier question never reaches the next.
- A message is written down before it is sent. Clearly refused = sent again; perhaps arrived = never again, said in the card.
  A message Telegram does not take for what is in it is passed over after three tries, or it would hold all the news after it.
- The model of the conversation says itself whether its reply waits for the owner (`waits`); a question mark proves nothing. Such a
  question closes when the owner writes anything in that conversation, on the page or in Telegram.
- A computer that comes for the first time gets the news of the last hour, not the week's. News while Telegram is switched off go to
  notifications and do not come to the chat later: switching it on is a new beginning (`enabled_at`), the cursors of before are
  dropped and each computer is asked for the seconds since then (`back`; a length of time, as the clocks of computers differ).
- Pictures travel as bytes by the number of the news; no answer names a path. A picture drawn anew since is not sent.
- Where the notices were lost was found in the code: one try, only by the bot of the project's own computer, a failure only in the
  journal. The journal itself was not read.

Which model answers (3.5.0): the page names the one asked right now (`thinker`), and an answer keeps the one that gave it;
there is no fixed brain to name before a message is sent. Every agent's limit used up is said in words of its own.

Local models (3.6.0):
- Only the code. A fresh size-S plan lends its first build to a ready, free local model automatically. Repairs, refits
  and plans over set-aside work use cloud agents. The plan and reviews stay with cloud agents.
- "Bad result" is a judgment of the work, so it comes only from what looked at the work: checks, pictures, reviews, an
  answer in no usable form. A computer that is off, a lost connection or too little time says nothing about the model.
- The mark belongs to a run, not to the task, and stays after the rework: the question it answers is whether the model
  should be replaced. Only the owner removes it.
- Automatic loans fall back to cloud immediately on trouble or an empty build, preserving partial work and the repository writer turn; returned work is fixed in cloud.
- Explicit local requests still wait when busy and ask before cloud takeover, for limits or privacy.
- Not marked: a local model's help inside an ordinary session (`deck-local`).

Which repository (3.9.0, `controller_routing.py`):
- The model of the conversation sees only names and descriptions, and its guess was taken for a decision. It names no
  repository any more: with several of them a task begins at the stage `place`, where a light agent reads the folders and
  the program checks the number it answers. No clear answer is a question with buttons, never the first repository.
- `place` takes no tree and does not count for the pace. Until it ends, the task's `repo` in the database is a stand-in
  and is shown nowhere.
- The journey, architecture, build and plan, code and journey review stages may say that the work belongs elsewhere. The program moves a task once by itself; then the
  owner decides, and what they chose is not doubted again. Once code exists, only startup recovery can move it automatically, saving it under `refs/deckaway/parked/<task>` first.
- An addition that comes while the place is looked for starts the search again; code put aside for a new plan counts as
  written, and goes to `parked` with the rest when the owner sends the task elsewhere.
- On startup, a task stuck after repeated returns or an empty build gets one new search if the last return came from a plan, code or journey review and points to a different repository in the project. This includes the retry and accept buttons after four code review returns. Other button questions stay open. For an empty build the builder’s explanation counts too. A planning question and its review must explicitly dispute the same placement. The task keeps its files and answers. The search receives the objection. A statement that the functionality already exists in another repository counts only when the review also names the current repository. Simply naming both is insufficient. A button can resume the same review. A written answer may add requirements, so it triggers fresh planning. The same choice resumes checks for an existing change or returns an empty tree to planning with the latest review notes. A different choice saves the old code under `refs/deckaway/parked/<task>` before releasing the tree. An interrupted move resumes on the next pass.
- One open task or a new one is asked on a card with two buttons (`choice: 'merge'`); between two open tasks the
  conversation still asks in words. A wrong guess about an addition costs one tap: a part can be made a task of its own.
  A finished task keeps its code, and only remembers that this part has left (`split`).
- Every new task passes `place` in a project with several repositories, also one made of an addition that came too late.
- Before a return to an earlier version: end or cancel tasks at `place`; that version does not know the stage.

Waiting for limits (3.10.0, `controller_limits.py`):
- A task no fit agent can take stays in the state `asks` with `choice: 'limit'`, so an earlier version still shows it as a
  question. It goes on by itself in either case; "wait" only makes it quiet, and that lasts until any other question.
- The oldest waiting task goes first, one at a look, before the queue and whatever the hour and the pace: its work has begun.
- The limits are read before the engine's lock and only while a task waits for them. A window whose reset has passed counts
  as free: the next refusal corrects it at the cost of one try.
- An agent that refuses while its limit looks free is tried after 15, 30, then every 60 minutes, without a notification.
- "Now" tries every fit agent once, on a pause too. It is the owner's word, so it may go beyond two tasks at once.
- No fit agent on the computer is another trouble (`choice: 'again'`): no limit will return there, so nothing is promised.

Learned from the first live run: Codex cannot work in a tree where Linux forbids its sandbox (Ubuntu 24.04 without
an AppArmor permission), so it is left out there and the page says so; an agent without a browser takes no screenshots,
and the design review then judges by code only.

Learned from fitting the pilot:
- A stand's data is either empty (a test client) or real people. Neither may go to a model or to Telegram, so an agent
  writes invented server answers once and all pictures of the task use them. They prove the look, not the server.
- The project's own command decides how a screen is taken (stand up, pictures,
  stand down; every request that is not a read is refused).
- Clean main can fail its checks on a computer the project is not developed on (CPU limits, fonts). That must never
  reach the builder as its own mistake, nor be solved by skipping the project's hooks: exit code 78 asks the owner.

Unknown until tried: how well a task's cost is predicted; how often a second vendor redoes half-done work
instead of finishing it; warm processes on macOS and Windows.

## For the owner to decide
- Push, merge, deploy and replies to people: proposed with approval, unless the project's profile says otherwise.

## Reviewing model results

Open a task to see attempts in order within each stage. Plan review judges the plan, the first screenshots judge
sample data, and checks, result screenshots and reviews judge code. A return belongs to the attempt that produced
the work. A later commit or rollout problem can add a return without changing its grade. Conflict resolution,
owner additions, technical interruptions and limits do not count against the model.

Model comparison covers today and the preceding 29 UTC dates across the project. Each reviewed attempt counts once.
The numerator counts clean acceptances. The denominator also includes returns and work passed with comments.
Manual local marks, ungraded attempts and unfinished runs do not affect that fraction. Older runs without decisions
are excluded. The program directs the stages. Conversation models are identified separately under their replies.

## Native Windows

The controller uses the agents and sign-ins of the Windows account running DeckAway; WSL is optional.
Install [Git for Windows](https://git-scm.com/) before adding a repository. The controller finds `sh.exe`
beside the installed `git.exe`, including when only Git's `cmd` directory is on PATH. Setup, checks,
screenshots, commit and ship commands remain shell lines, executed by that shell. A PowerShell command
must explicitly invoke PowerShell; npm shell commands use Git Bash's npm launcher, never `npm.ps1`.
Commands written for Linux still need their own tools installed on Windows.

Each native run has the same private `in`, `out`, `err`, and atomic `exit` files as other platforms.
`controller_windows.py` starts an isolated Python supervisor directly, without psmux: headless programs
need pipes rather than a terminal, and a Job Object provides descendant ownership. A waiting Python
child is assigned to the kill-on-close job before a stdin handshake allows it to launch the agent.
The supervisor requests `CREATE_BREAKAWAY_FROM_JOB` so it also leaves a launcher job; where the outer job forbids that, the run stays in it and still outlives the panel's process. The supervisor outlives the panel. A short startup reservation and durable cancel file also cover a restart before the supervisor publishes its identity. Its PID, Windows creation time and random job name are kept in
`process.json`; a new panel holds a process handle and verifies its creation time before opening the
job. Stop terminates and drains the job, then waits for that original supervisor. Natural completion
also stops remaining descendants before publishing the exit code. A supervisor crash closes the job;
it leaves no successful exit file. Turning the computer off interrupts a run, as on other platforms.

Briefs are UTF-8 stdin, never arguments. Launch metadata is in a private file, keeping the supervisor's
command line short; Windows still limits an individual program's argument list to 32,767 characters.
No-window launches use `python.exe` even when the panel itself uses `pythonw.exe`.
The installer copies the supervisor with every other `integrations/*.py` file and the updater includes it.

Claude's native Windows shell has **no OS sandbox**. Anthropic documents that its Bash sandbox requires
macOS, Linux or WSL2 ([sandbox documentation](https://code.claude.com/docs/en/sandboxing)). The controller
therefore omits the unsupported sandbox settings, keeps `acceptEdits`, disables inherited settings and
hooks for writing stages, limits tools to reading/editing files and Bash, disallows PowerShell and subagents, and explicitly allows only the repository's exact
check command for Bash (no Bash when no check is configured). Other shell requests remain subject to
Claude's native permission checks; headless runs cannot grant a new approval. Commit and push tool denials and the Git push redirect remain.
These are application permissions, not filesystem/network isolation: an allowed check runs with the
Windows user's rights, file tools retain Claude's own boundaries, and a malicious process could bypass
Git environment restrictions. Only use trusted check commands. Codex retains `workspace-write` or
`read-only` and approval policy `never`; its native sandbox must pass a probe with the Windows built-in
`cmd.exe /d /c ver`. The probe does not make a model request or change sign-in settings.

Portability audit (all native branches live in `controller_windows.py`, with call-site seams):

| Assumption found | Native answer |
| --- | --- |
| tmux, `run.sh`, exports, umask, POSIX redirection | Detached supervisor, explicit argv/environment and binary file streams; stdin gate and Job Object. POSIX script bytes stay unchanged. |
| `os.killpg`, `SIGKILL`, `SIGHUP`, `start_new_session` | Job termination and draining; no SIGHUP registration. Local workers use a nested gated job too; forced stop releases their relay lease by heartbeat expiry. |
| PID alone identifies a run | Verify creation FILETIME on a retained handle; persisted random job name; no signal to a reused PID. |
| `true` sandbox probe | Host `codex sandbox -- <absolute cmd.exe> /d /c ver`. |
| Bare agent names, Unix bin directories, `.ps1`/`.cmd` shims | Absolute `.exe` discovery in native install locations and absolute PATH entries; no current-directory/relative PATH search. No command shims are required. |
| PATH `:` and shell environment setup | Native `;`, native agent/Git directories and `CLAUDE_CODE_GIT_BASH_PATH`; owner Windows profile retained. |
| `sh -c`, `sh -n`, `shlex` | Git for Windows shell by absolute path, also for syntax validation and tracker notes. POSIX quoting remains correct because these lines still go to sh. Never select System32 bash or a checkout's sh. |
| Git path lengths and CRLF | `-c core.longpaths=true` for direct Git calls; process-only Git config for shell runs. No autocrlf/eol override, no repository or user config changes. |
| Immediate worktree/directory removal | Bounded retries for Git worktree removal and recursive cleanup after descendants stop. Dirty-tree refusals remain. |
| Case-sensitive path strings, Git forward-slash admin paths | Native `Path` comparisons, including occupied-tree checks and parsed `gitdir` records; normalized case/separators for duplicate repositories and preparation markers; resolved paths and `samefile` retain filesystem checks. |
| Exclusive libc rename | Windows exclusive `os.rename`; reserved characters and device names sanitized for project folders. |
| Default text encoding | Explicit UTF-8 only on Windows for subprocess text, metadata, sign-in config, Git admin paths, HTML and sample JSON; binary logs never transcode. |
| chmod, 0600/0700 | Windows chmod is not a confidentiality boundary; native installer owner-only ACLs on the private config tree are inherited. Existing private atomic writer remains in use for briefs. |
| Symlinks and no-follow | Link refusal also covers Windows reparse points (including junctions); no new symlink creation or developer-mode requirement. Windows lacks POSIX `O_NOFOLLOW`; opened attachment metadata is still checked. Reparse-point races are not fully eliminated. |
| `/dev/null` | Python uses `DEVNULL`; Git for Windows recognizes `/dev/null` in the private folder Git helper's hooks setting. |
| `/tmp`, XDG, fcntl | No hardcoded `/tmp`, XDG path or fcntl in controller runtime modules; `tempfile` uses Windows TEMP. Private state and credentials stay under `%USERPROFILE%/.config`, `.claude`, `.codex` (explicit CODEX_HOME remains supported). |
| Chromium Unix/macOS paths | Installed Microsoft Edge in Program Files / Program Files (x86) / LocalAppData. |
| Local worker and private-folder `python -I` launchers | Load only the installed sibling helper by full path, with no repository import path; local worker keeps token redaction and lease renewal. |

`tests/backend/test_controller_windows.py` checks command construction, discovery and lifecycle decisions
on Linux without patching `os.name`. The existing Windows CI job runs those tests and extends
`native-smoke.ps1` with `controller-smoke.py` using the shipped embedded Python. That smoke test runs
stand-in agents through the real pipeline, paths with spaces/Cyrillic, checks, commit and a local bare
remote rollout; kills/restarts the controller during a build; checks PID mismatch handling, descendant
stop and supervisor crash; and exercises the local launcher, standalone project-folder saving and Edge mockups. It uses no paid model or real sign-in.

Remaining proof requires a real Windows run: vendor authentication and permission behavior, Codex's
installed sandbox policy, Edge rendering, antivirus/file-lock timing, and Scheduled Task stop/restart
behavior under the owner's Windows policies. CI covers job/process behavior on its runner but is not
proof for every desktop policy. In particular a parent Job Object imposed by another launcher may
restrict breakaway or nested jobs; a run that may not break away stays in the launcher's job, and failure to assign its own job fails it closed before the agent starts.
