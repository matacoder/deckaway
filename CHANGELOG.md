# Changelog

Versions follow [semver](https://semver.org). Install a version with `sudo ./update.sh vX.Y.Z` (older than the installed one: `sudo FORCE_DOWNGRADE=1 ./update.sh vX.Y.Z`).

## 3.20.0

- Create project watchers from conversation and investigate Bugsink, Beszel and VictoriaLogs incidents with optional automatic diagnosis and owner approval before fixes.

## 3.19.1

- The Windows installer also works from an administrator's window: before, the panel could not read its own settings afterwards and did not start.

## 3.19.0

- **Controllers work in Windows itself.** Agents run with the sign-ins you made in Windows, without WSL, and go on while the panel restarts. Repository commands need [Git for Windows](https://git-scm.com).

## 3.18.1

- Codex without a sign-in on the project's computer gets no work from the controller and you are told once; a sign-in in Windows does not count for Linux (WSL) on the same computer.
- An agent that hangs without a word is stopped after 10 minutes (30 once it has begun) and another one takes the step; you are told when it does not respond at all. Before, the step waited an hour and went to the same agent again.

## 3.18.0

- Start a controller conversation without a repository. Standalone files get a local project folder automatically. Settings show its path.

## 3.17.3

- On wide screens, Conversation and Watchers now share the session sidebar and its saved width. A drag that leaves the sidebar at its original width keeps your preference for larger screens.

## 3.17.2

- Telegram now carries controller replies from each updated computer. Reply to any part or to project news to continue in that project's conversation. The bot keeps replies for an offline computer for up to a day.

## 3.17.1

- **You are told at once when an agent is signed out.** One notice names the agent and the computer, Settings → Agents shows "Sign in" for it, and another agent takes the work meanwhile. Tasks that had nobody left go on by themselves after you sign in. Before, every step just failed with "no answer in the needed form".
- Projects can discover related local and GitHub repositories, review commands and connect selected matches.

## 3.17.0

- **Controllers roll finished work out instead of leaving it in a branch.** Where a repository has no rollout command, the controller reads the project's instructions, skills, scripts and CI, saves the command it finds, tells you about it and rolls out by itself. Without a documented procedure it rebases onto the main branch and pushes there with the project's hooks on. You can change the command and switch automatic rollout off in the project's settings.
- Finished tasks left in branches earlier now have the "Roll out" button too.
- **A free local model writes the code of small tasks by itself.** If it is busy, unavailable or its work is sent back, a cloud agent takes over without a question. Update DeckAway on the model's computer to 3.15.0 or newer. A task you asked to be done locally still stays local.

## 3.16.3

- New versions are published as GitHub releases by themselves once all checks are green, so every connected computer can update to them.
- Desktop projects show Conversation and Watchers together above the right column and hide the session sidebar until you return to the session.

- Controller conversations now preview photos, download saved files and ask before sending without a failed upload. When a reader misses a screenshot, the controller tries another reader and can still start work from the message.

## 3.16.2

- Project conversations start below the tabs. Compact task and watcher cards show live stage activity, distinguish waits and explain missing watcher fields.
- Projects show task and conversation placeholders immediately, explain slow responses and retry failed loads without losing drafts.

## 3.16.1

- Opening a terminal session on another computer now closes the project or board on the first click. A delayed project response can no longer cover the selected session.

## 3.16.0

- Controllers create missing worktrees from the configured pool, prepare and check them before planning, explain blocked copies and retry queued rollouts. Temporary worktree setup is opt-in.

## 3.15.0

- Projects can use 1–10 working copies at once, with two by default. Queued work starts as space and agent quotas allow during working hours. The hourly cap no longer applies.
- Project settings explain fixed worktree limits and automatic rollout. The queue names tasks holding slots. Controllers reserve local models on the computer serving them and wait when busy. Update DeckAway to 3.15.0 or later on the computer hosting the local model too. Otherwise tasks using that model stop and ask for your input.

## 3.14.1

- **Controller** gives plan, code and journey reviewers the selected repository and respects the owner’s choice. On startup it rechecks tasks blocked by explicit repository disputes once, preserving unfinished work.

## 3.14.0

- Project watchers check sources on a schedule. Review each suggestion in the queue before it can become a task. Watcher tasks always require a separate release decision.

## 3.13.1

- **The oldest waiting task writes its code next.** The turn of a repository used to go to the task after the one that had just ended, so an earlier task could wait all day behind newer ones.
- **Code reviews come to an end.** A repeated review sees what was sent back before, checks that first and returns the work only for a serious fault. Small remarks are fixed along with it, or listed in the result as left for later.
- When a serious fault stays after four fixes, the question says in plain words what is wrong and has two buttons: "Try again" and "Accept as it is"; a hint in words works too, also in Telegram.
- A task that stopped at the fifth code review in an earlier version goes on by itself after the update.

## 3.13.0

- **Controller** shows who did each stage, which checks returned their work and which attempts ended without a result. Compare reviewed attempts by model over the last 30 calendar days.

## 3.12.2

- **Controller** marks planning and review complete when work moves on, even if the last review left comments. A failed rollout stays unchecked until the task ships.

## 3.12.1

- **Start now** shows which task is holding up the work and lets you start without its changes after confirmation. The queue shows when a slot, a working copy or a repository is unavailable and when a failed start will be retried.

## 3.12.0

- **The controller looks at the screenshots and files you send.** In a project's conversation it opens pictures, PDFs and text files and answers by what is in them, so a screen no longer has to be described in words. A screenshot whose name ends in `.heic` opens too when the browser has turned it into an ordinary picture.
- A file sent without words gets an answer: what the controller sees and, when it is not clear what you want, one question.
- A new task or addition gets the file itself and, in words, what matters in it.
- When a file cannot be opened (a real HEIC, a video, an archive, a damaged or very large file), the controller names it, says why and what to send instead. The other files and your text are answered all the same. Claude opens pictures and PDFs. Codex opens pictures. Antigravity gets text only. If one program rejects a picture, the controller tries another that can read it first.
- Files of recent messages can be referred to without attaching them again. An answer with pictures may take longer: each program has four minutes for it instead of two.

## 3.11.1

- A task stopped at the very moment its local model was starting no longer leaves the agent running unseen.

## 3.11.0

- **A task no longer asks what the program can settle.** "Reworked 3 times, go on?" is gone: failed checks and every review have a count of their own, and what the design and journey reviews still wish for after two returns is listed in the result instead of holding it. Real faults that stay stop the task with the reason, and a hint in words helps the next try.
- **Tasks of one repository write code one after another** where finished work rolls out by itself. They are still planned side by side; the card says whose end a task waits for. Finished work no longer has to be fitted to somebody else's again and again.
- **Work always begins from the newest main branch**, also after hours in the queue. What was released while a task was being written is laid under it before the checks. After a conflict at the rollout only the fitting is checked, without new pictures and reviews.
- **"The agent changed nothing" is looked into.** Its reason goes to the architect, who plans again or sends the task to the right repository; you are asked only when that does not help, and see the reason. The builder and the plan's reviewer can say too that a task belongs to another repository.
- Network and Git trouble is tried again by itself after one and after five minutes. A broken task no longer holds the others.
- The agent that writes code is told the project's check command and may run it, also where its sandbox does not start.
- A wish that has to wait is said to be in the queue, not taken. A task that builds on another one waits for it.
- The model you talk to knows the rules of the program and does not repeat a question you left unanswered.
- Questions of these kinds left open by an earlier version are taken up by themselves after the update.
- For projects with a rollout command of their own: its exit code 65 means that the work does not pass the checks on the newest main branch, and gives it back to the builder.

## 3.10.0

- **A task that ran out of limits goes on by itself.** When every agent fit for the next step is out of its limit, the task waits and continues from that same step once one of them is free again, also after a restart of the panel. Tasks an earlier version left with "Try again?" for this reason begin to wait too.
- **Two buttons instead of an answer field**, right under the explanation and in Telegram: "Do it now" really starts an agent, whatever its limit says and also on a pause, and if it is refused, the card names who was tried. "Wait for limits" calms the card down: it says when the limit is expected back, is no longer counted among the questions, and its message leaves Telegram.
- An agent that refuses although its limit looks free is tried again after 15 minutes, then 30, then every hour. No more than two tasks of a project go on by themselves at once, and none during a pause.
- When no agent on the computer can do the step at all, the card says which ones are missing and has one button, "Try again".
- A limit whose reset time has passed holds no agent any more, and words about limits in a project's own files are not taken for a used up limit.
- Slow reading of the limits no longer holds up the buttons of a task or answers from Telegram.

## 3.9.1

- **The answer to a project's question has one field and one send button.** The arrow stands in the row of the field, like everywhere else in the panel, instead of a separate "Answer" button under it. On a computer Enter sends the answer and Shift+Enter starts a new line.
- On a phone the field of the conversation leaves the "Work" tab while a question waits for your answer, so two fields no longer stand on top of each other. It is on the "Conversation" tab all the time, and returns once the question is closed. A file pasted or dropped there goes to the answer.
- When an answer could not be sent, the cursor stays in the field together with the text and files.

## 3.9.0

- **A task goes to the repository it is about.** In a project with several repositories an agent first looks into them and finds the place; the model you talk to no longer names one. When it is not clear, the card asks: one button per repository, the likely ones first, or an answer in words. Nothing is started in a guessed repository. A project with one repository works as before, without an extra step.
- **A task in the wrong repository is moved.** When the first steps show that the work belongs elsewhere, the task moves by itself once, with your answers and files, and says so; the second time it asks you. What it had written in the earlier repository is kept in Git, under `refs/deckaway/parked`.
- **"An addition or a new task" is one tap.** When the controller cannot tell whether your words add to an open task, a card asks with two buttons, in Telegram too. Every addition under "What was asked" has the button "Make it a separate task"; a finished task keeps its work as it is.
- The repository is named on the task's card, in the queue, in the history and in the notice that a task was taken.
- "What is in it" in a repository's settings can be edited: the controller goes by it when it looks for the place.

## 3.8.0

- **Questions of your projects come to Telegram, and you answer them there.** Reply with text, or tap "Try again" or "Hand over to a cloud agent" where the project page has these buttons. The bot says that the answer was passed on and removes the question. A question the controller asks in a project's conversation comes too, when it cannot go on without you.
- **One bot is enough for every computer.** The computer with the bot collects the questions and news of projects from the computers connected to it, and takes your answers back. Until now news went only to a bot set up on the project's own computer, so without one they reached nobody's Telegram.
- An answer counts only for the question under which it was given. When that question is closed, the bot says so; when its computer is off, the question stays and can be answered again.
- News no longer get lost when Telegram or a computer is away for a while: they wait up to a week and arrive in their order. What may have arrived is not sent twice; the Telegram card says so instead. News told while Telegram is switched off do not come to the chat after you switch it on.
- The Telegram card names connected computers with an older DeckAway, whose projects cannot be asked, and leads to their update. **Update the connected computers too.**
- An error of one kind of message no longer hides or holds the others.

## 3.7.0

- **Several messages about one thing stay one task.** The controller compares what you write with every open task of the project, and what belongs to one is added to it instead of becoming another. A new task is made only for another subject. When it is not sure, it asks one short question and changes nothing.
- The conversation and Telegram say where your words went: "Added to the task …". This notice has no button that cancels the whole task.
- An addition reaches work already begun. The current step stops, the task is planned again with everything you asked for, and code already written waits and comes back when the building begins. This is not counted as a rework.
- "What was asked" opens your request and every addition, with their times and file names: in the current tasks, in the queue and under "Done".
- An answer to a task's question may be written into the conversation. An addition that does not answer it leaves the question open. The choice between a local model and a cloud agent is still made only with its two buttons.
- "Let the local model do it" may come in a later message too: it counts for the task already made.
- "No, that is another task" works: the addition leaves its task, with its files, for a task of its own, or for good if you do not want it.
- When it is too late to add (the work is being committed, rolled out or is finished), a new task is made, and the controller says whether the earlier work is already in it.

## 3.6.0

- **The limits line shows your local model.** Under the message field of a session and of a project, after the subscriptions: "ready", "42 tok/s" while it writes, "waiting for an answer" while it reads a request, "in use" while an agent holds it, "unavailable" when it is off. The hint names the model. It stays in sight on a phone, where only the subscriptions fold under "…"; with no local model nothing is added.
- It is the model of the computer the session or project lives on, or one of a computer connected to it. Only work that goes through DeckAway is seen: a model loaded past it shows as "ready".
- **A project's local model can write the code of a task.** Ask for it in the conversation ("do it with the local model"): the step "Code" goes to a verified model of the project's computer, or of a connected one; the plan and the reviews stay with the cloud agents.
- **You can see that a local model did it.** The running task, its steps and the finished task name the model and its computer.
- **Bad work of a local model is marked "Bad result".** The mark appears when the checks, the pictures or a review send its work back, or when it gives no usable answer, and it stays after the work was redone, given to another agent or finished. You can set or remove it yourself in the opened task; a button leads to the local models, to replace one that fails again and again.
- A model that did not start, was cut off or ran out of time gets no such mark: the task says what happened. A lost connection is tried again by itself; otherwise the task asks with two buttons, "Try again" and "Hand over to a cloud agent". A cloud agent never takes over without your tap.

## 3.5.1

- **A project shows the same limits line as a session.** It stands under the message field, on a phone under both tabs: what is left of each subscription, the plan and the time to the reset, Kimi included, with "…" for what does not fit. The numbers are of the computer the project lives on. The project's own line along the lower edge is gone, and with it its notes such as "not installed" and "no sandbox".
- **It is plain that a controller takes several repositories.** Every repository in the list has a box to tick, and under the list stands "Selected: 2" with the names; the cross beside a name takes it back. The button repeats the number: "Create · 2".
- Ticking a repository no longer opens its commands inside the list, so its neighbours stay where they are. The commands are folded under the chosen one, and a missing check command, loading or an error is seen without opening it.
- What you ticked and typed stays when you search, when the GitHub list arrives and when you look at "One agent" and come back.
- A repository that could not be added while the project was created stays ticked on the project's page, with the reason and the check command you typed.
- Adding repositories to an existing project works and looks the same.

## 3.5.0

- **You can see which model a project's controller uses.** While it answers, the conversation says for example "Claude Haiku is thinking…" with the icon of the program whose limit is spent; when another model has to be asked instead, the name changes.
- The name stays under every new answer beside its time, also after a restart. Answers from before this version, notices and error messages have none.
- A task's card and its steps name the model in the same words: "Claude Opus", "Codex · GPT-6 Astra", "Antigravity · Gemini Helium". When Codex chose the model itself, only "Codex" is shown. The model's full name is in the hint.
- When every agent's limit is used up, the controller says so instead of asking to write again.

## 3.4.1

- **On a phone you can write to the controller from "Work" too.** The field with the paperclip, the microphone and the send button stands at the bottom of both tabs of a project. It is the same field: its text, files and recording stay when you switch tabs.
- A message sent from "Work" opens the conversation, where the message and the answer are. If it could not be sent, you stay where you are with the text and files kept.
- A file pasted or dropped on "Work" appears in that field without switching the tab.
- **The limits of a project stand at the bottom,** as on a session's page: one line along the lower edge that stays in place while tasks and the conversation scroll, on both tabs of a phone. It hides while the phone's keyboard is open.
- The row above the tasks is gone; the pencil "Project settings" is in the page's header.
- On a phone, where the words do not fit, the colour of the number says that a limit runs out too fast or an agent cannot work.

## 3.4.0

- **A task's pictures open over the page.** A tap on a picture of a task opens it in the panel's own viewer instead of a bare file in a new tab: "2 / 4 · Result · Phone", arrows and swipes through all pictures of the task, and closing returns to the same place.
- Once there are pictures of the result, the mockup is no longer shown, neither among the small pictures nor in the viewer; "Before" stays. While a task is being redone its earlier result is hidden, and the mockup is back until new pictures are made.
- The viewer reads long screenshots: they open at the width of the screen and scroll, others open whole, and a tap or a button switches between the two. The same goes for pictures in sessions. A picture that did not load says so.

## 3.3.0

- **A controller for a project you already have, in one step.** Every "+" offers two things side by side: a controller or one agent. For a controller the dialog lists the repositories of that computer and of your GitHub: tap one or several, their commands are shown and the name is filled in. The "+" of a folder brings its repository chosen.
- Projects look like sessions in the sidebar: a state, a name and what is being done now. The board shows them above the sessions.
- A page left open over an update says so and offers to refresh; the footer no longer shows the new version's number on an old page.
- The preparation of a repository shows what its command prints while it runs, says that checks can take minutes, and no longer shows a scrap of a warning under a step that went well.
- **A task can roll out by itself.** A repository with a rollout command has a switch: once the checks and every review pass, the command runs without a tap. When others' work reached the main branch first, an agent fits the task to it and all the checks look again. DeckAway's own project has it on.
- A command that failed is run again with one button instead of a question with an empty field, and says that the command could not work on this computer.
- DeckAway's own preparation brings the browser for pictures the libraries a server lacks, without a password.
- **Files and dictation in a project.** The conversation with the controller, and the answer to a task's question, have the paperclip and the microphone of a session. Up to 10 files of 200 MB go with a message, with text or without; each shows its progress and can be taken away. They are kept on the project's computer with the conversation, and every agent that works on the task is told where they are.
- The conversation shows which files went with a message. The controller itself sees only their names and says so instead of guessing what is inside.
- **A file dropped or pasted on a project's page goes to that project,** no longer to the session hidden behind it.
- Dictation in a project needs no open session, puts the text into the field it was spoken to and never sends it. Leaving the page stops the microphone; what was said is kept.
- What is typed or attached in a project survives an error, switching projects and a reload.
- **One look for the whole panel.** Text, spacing and the height of fields and buttons follow one scale in every theme: buttons of one kind have the same height and corners, a label stands at the same distance from any field, and secondary buttons are grey with a border everywhere, also those that had no style at all.
- **On a phone** the message row, answers, settings tabs and dialog buttons are 44 px high, enough for a finger; the round shapes are left to the send button. The buttons of an agent in Windows stand under its name, so its state is no longer cut into pieces.
- Every list has the same arrow, also "Group" on the board and the choice of a computer. On a phone the answer field of a tile has the corners and spacing of the message field.
- Questions on an agent's screen and questions it filed look the same: one card with the session, the question and the answers.
- The buttons of the "path or command" and "paste with pictures" dialogs stand in the row at the bottom, as in every other dialog, and no longer scroll away with the content.

## 3.2.0

- **A project begins with its name.** The "+" of a computer offers the controller beside the agents: choose it, give the project a name, and it is created on that computer. No folder is asked for.
- **Repositories are added inside the project,** as many as it needs. The page lists those already in the computer's projects folder first, then the rest of your GitHub; one tap shows the commands of a repository, the next adds and prepares it. Each repository has its own check command.
- **Projects stand under their computer,** above its sessions, for every connected computer, and open from any of them. The separate section and its second "+" are gone. A project that waits for you counts in the badge.
- The newest result of a project stands open while nothing else is going on.
- While a repository is being prepared, only its own tasks wait; the rest of the project goes on.

## 3.1.0

- **A project from GitHub with one button.** New project lists the repositories of your GitHub account. Pick one: the panel downloads it (or finds the copy already in the projects folder), prepares it and tries its checks on a clean copy, then says that it is ready or what failed, with "Try again". What you ask for meanwhile waits until then.
- **A repository can describe itself** in `.deckaway/project.json`: name, what it is, check command, memory, and the commands for preparation, pictures, the tracker, commit and rollout. The page shows them before anything runs, and later changes of the file are not taken over by themselves.
- A repository's settings have a preparation command. DeckAway carries its own project file, so it can be improved by its own controller.

## 3.0.0

- **Projects with a controller.** A project in the sidebar has one or more repositories of this computer and one conversation: write what should change, and the controller creates the task, notifies you and starts by itself. Each task goes through the user's journey, a plan and its review, the code, the project's own checks, and reviews of the code, the design and the finished journey, by Claude Code, Codex or Antigravity according to their limits; the reviewer is another vendor than the author when one is available. Notes send the work back, three rounds at most, then you are asked. The result is a commit on a branch of its own (`deckaway/task-N`): nothing is merged, pushed or deployed.
- **A wish starts at once.** What you ask the controller for begins immediately, also beside a task already running (two at a time); say that it can wait and it is queued, and only the queue follows the working hours and the pace. The page lists every task with five phases: planning, design, building, review, rollout; the steps are inside. The rollout is the repository's own command and runs only when you press "Roll out".
- **A mockup first, pictures of the result after.** For a task that changes a screen the controller draws a mockup before any code, at phone and desktop width, and sends it to Telegram with the same "Wait" button; the work goes on by itself. A repository can name its own screenshot command: then the screen is taken as it was and as it came out, both with invented data, never real people's. The page shows the three side by side, the design reviewer compares them, and a result without pictures asks you instead of passing silently.
- **Repositories with their own rules.** Settings of a repository: its fixed work trees (one is taken only when it is clean, has no commits of its own and no terminal is open in it, and is given back clean), the branch to start from, commands for screenshots, for the project's tracker and for the commit. Such a command can answer with exit code 78, "this computer is at fault", and the task asks you instead of going back to the builder.
- "Wait, don't take it" under the Telegram notice, or "Don't take it" on the page, cancels a task; two minutes pass between the notice and the start. New tasks start in working hours (10 to 23 unless changed) and at most one an hour.
- The history of a project shows every step: which agent did it, what it decided, how many times the work was redone, what it was asked and what it did.
- Sessions in the sidebar can be folded away when there are projects.
- Codex takes part only where its sandbox starts; elsewhere the project's page says "no sandbox".

## 2.7.0

- An icon in the macOS menu bar, the Windows notification area and the tray of a Linux desktop shows that DeckAway runs, its version, how many agents are started and working, how many wait for your answer, and what is left of every limit. "Open DeckAway" opens the panel as an app window, already signed in, at `127.0.0.1`, where dictation works without HTTPS. It appears by itself after an update (on Windows, after running the installer again). On a Mac it is built on the spot by Apple's command-line tools into `~/Applications/DeckAway.app`; on Windows the window is Microsoft Edge in app mode; on Linux it is Chrome, Chromium, Edge, Brave or Vivaldi in app mode, else a tab of the default browser. "Remove the icon" keeps it away until you open DeckAway from Applications, the Start menu or the desktop's application list. Linux needs `python3-gi` (the installer adds it on a computer with a desktop) and a desktop that shows tray icons: plain GNOME needs its AppIndicator extension. DeckAway installed in WSL, in a container or on a server without a desktop has no icon.
- On macOS, native Windows and Linux with a desktop the panel also answers at `127.0.0.1` on its port (20 higher when that one is taken), with the same sign-in. `AGENT_DECK_TRAY=0` in the panel's environment switches off both.
- Disconnecting a computer from a server it dials closes its waiting connections at once; the server used to show it connected for up to 20 seconds.

## 2.6.4

- The sidebar keeps the selected computer's country flag next to the computer selector; a sidebar narrower than 300 px used to hide it, so a connected computer looked as if it did not know where it is. Only a sidebar under 200 px drops it now.

## 2.6.3

- Skills on a WSL computer with Windows agents: a shared skill and its key files are now installed into the Windows profile as well (`C:\Users\<user>\.claude\skills`, `C:\Users\<user>\.config\...`), so Claude Code and Codex in Windows get them; the page lists the Windows agents and shows "≠" while the Windows profile lacks the shared copy. DeckAway's own skills reach the Windows profile again: writing them failed with "Windows skill setup could not be completed: PermissionError", because the Windows drive in WSL refuses changing a file's mode; that drive's own Windows permissions apply instead.

## 2.6.2

- Skills page: a shared skill's key files are named as shared. Its row says "Shared, with keys" and where their copy lives (the gateway and its backups, then every computer the skill is installed on); sharing a skill with key files and installing it with them each ask first, naming the files. A computer that has the shared skill but not its key file shows "✓ no keys" and is offered the install.

## 2.6.1

- Windows local models: an agent no longer loses about ten seconds on every request. Before each one DeckAway proves that the model's own program listens on its port; that looked through all Windows processes, two or three times, and held up other agents' requests meanwhile. It now looks at the one listening process, once, on every engine.
- Qwen4 on Seppia answers agents again: Seppia drops a connection that stays silent for five seconds, which the slow check exceeded, so every request failed with "Local model server did not respond". A connection dropped during the check is now opened and checked again.

## 2.6.0

- Windows local models: Qwen4 35B-A3B Heretic and Qwen4 35B-A3B now also run on Seppia, two to three times faster than on Basalt on an RTX 3090 (the source measured 430-540 tok/s on code, about 160 on Russian text, 430-470 for four agents together). The heretic one is the new default of the install form; installed Basalt models stay as they are. Seppia needs NVIDIA driver 580 or later and is free for personal use and companies under $1M (BUSL-1.1).
- A model file that already lies on another drive is used from there after its checksum, instead of being copied to the system drive. Removing the model in DeckAway leaves that file alone. A `models` folder at the top of any internal drive is searched by itself.
- The live speed of a local model is right for engines that send several tokens at once; it was shown up to ten times too low.

## 2.5.1

- Settings → Local models is half as long. Every installed model is one line with Start or Stop; any of them can be started in place of the current one (before, only the previous one, by "Roll back"), and deleting moved into its menu. The load card is one line and one chart of tokens per minute; tap a bar for its minute, with the requests at once. Installing a model, connecting a server and web search are closed lines at the bottom. Connected computers are listed only when they have a model to use. A model you stopped yourself no longer puts a yellow dot on the tab.

## 2.5.0

- HTML files open as pages inside the panel, with their pictures, styles and scripts: tap a path on the screen, in the terminal or in an answer, or a file in the file browser. Any folder the panel's user can read works, on any connected computer (which needs this version too). Pictures may lie beside the page or anywhere else, and may be written as absolute or `file://` paths. The window has buttons for the source text, reload and a new tab. A page runs sandboxed: it cannot reach the panel, and its signed address stops working after two hours or a sign-out.

## 2.4.9

- "To new output" goes straight to the bottom of the screen. It scrolled smoothly before, and a redraw of the live screen during that scroll could stop it halfway, which a phone showed as an empty screen. Redraws right after the tap keep the bottom in view; scrolling yourself cancels that.

## 2.4.8

- Selecting text on the screen, in the terminal or in the conversation opens a small comment field right beside it. Start typing (or tap the field), press Enter, and the agent gets the selection as a quote with your comment; Esc closes it, the pencil puts both into the message field instead. Copying the selection still works, and what is typed in the message field stays there.

## 2.4.7

- The status line under a session no longer draws the context over "Open folder" and the computer's name in a narrower window: the names are shortened instead. On a phone the context bar is left out (the number and its colour stay), so the context fits beside the buttons.

## 2.4.6

- Local model load: a request from another computer counts as one more agent running now (it carries no session on the computer that owns the model).

## 2.4.5

- Settings → Local models has a "Local model load" card: tokens per second being generated now, requests and agents running at once, and bar charts of tokens per minute and requests at once over the last hour or day (tap a bar for its minute). The relay counts this per minute for a day in `local-load.json`: counts only, no prompts or answers. Requests from other computers to this computer's model are counted on this computer.

## 2.4.4

- The conversation view shows a line with three dots under the messages while the agent works ("Claude is working…"), and hides it once the agent waits. What it does stays on the screen.

## 2.4.3

- Select text on the screen, in the terminal or in the conversation and a "Quote the selection" button puts it into the message field as a quote, with room for your comment under it. Nothing is sent until you send it.
- Windows Basalt recipes: the install no longer fails at once with "MethodInvocationException" (the engine and Python downloads went into folders that were not created yet).
- A Windows model failure DeckAway did not foresee names the innermost error type and the function it happened in.

## 2.4.2

- Windows local models on Basalt now come as the source's menu of three: Qwen4 35B-A3B Heretic (first, the default: no refusals, the same quality, 150-176 tok/s), Qwen4 35B-A3B and Qwen3.8 Flash-Next for hard tasks (one answer at a time, needs ~95 GB of free RAM).
- The heretic pack is built on the computer: the pinned heretic GGUF is converted by Basalt's own converter with the MTP head of the stock pack, and the result must match the pinned checksum. A pack already converted the same way is reused, and so are a GGUF or stock pack already on the computer.
- The `deck-local` skill runs independent tasks as several workers at once on a Qwen4 Basalt model (three answer at once, eight stay cached).

## 2.4.1

- Basalt recipe: the embedded Python also searches Basalt's own folder, since Basalt starts its server as `python -m serve.server`; the install checks that import before it downloads the model.

## 2.4.0

- New local model recipe for Windows with an NVIDIA RTX 30xx: Qwen4 35B-A3B · Basalt · 256K (Settings → Local models). Basalt, ildargiv's sm_86 build, serves Qwen4-35B-A3B with its MTP head at 115-152 tok/s, reads long prompts ~3.5x faster than llama.cpp and keeps eight conversations cached; a gate admits three answers at once, the rest wait. Everything is pinned and stays in the release folder: the engine, the files its archive lacks, an embedded Python with the server's packages, the model. A `.basalt` pack already on the computer is reused after its checksum.
- Windows model discovery also finds Basalt model packs and looks in `%USERPROFILE%\basalt\models`.

## 2.3.29

- Claude's suggested next prompt is found for an agent in Windows too (its prompt mark is ">" there, not "❯").
- Tapping the suggestion puts it into the message field, after any text already typed, to be edited or sent; it is no longer sent at once.

## 2.3.28

- The screen of an agent in Windows no longer scrolls sideways with empty space on a phone: Windows' console clears every row with spaces to its end, so tmux took each row as wrapped and the screen joined unrelated lines with a row of spaces between them. Screens, the live screen, search, board tiles and pictures of such sessions read the rows as they are.

## 2.3.27

- A computer's own panel over HTTPS: with "Terminal directly" on (the default), the panel also listens at `https://<its Tailscale name>:8792` with the same Tailscale certificate (`AGENT_DECK_HTTPS_PORT` to change the port), so dictation and other features a browser keeps for secure pages work there. ↗ opens that address when the computer has it, ahead of the local network address (Tailscale between two devices on the same Wi-Fi goes directly over it). Settings → Terminal directly shows the address. The terminal door on 8791 still serves terminals only.

## 2.3.26

- Claude Code 2.1.340's form of several questions is a question again on every step, including the last one ("Submit answers / Cancel"): it shows a tab row ("Ask  Size ✔  Color  Submit") instead of "Question 1/2" and no longer writes "Ready to submit your answers?". The tab row is no longer part of a question's title.

## 2.3.25

- Claude Code's permission questions are seen again (answer buttons on the page, in notifications and in Telegram): Claude Code 2.1.340 moved "Esc to cancel" to the end of the dialog's footer ("Tab to amend · ctrl+x r to report unwanted prompt · Esc to cancel"), and DeckAway looked for it only at the start of the line.

## 2.3.24

- A local model on Windows starts again after a reboot that left its port inside the block WSL reserves (mirrored networking takes a random block of the dynamic ports at each boot; the start said "The Windows model loopback port is already in use"): when nothing listens there, the model moves to another port and its profile follows. New models get ports below 49152, outside that range.

## 2.3.23

- Sharing the network ("One network from any computer") works: the server's request that gives each computer the others was refused by its own proxy rules since 2.3.20, so a computer's own panel (↗, or opened at its local address) showed neither the server nor the other computers and their local models.

## 2.3.22

- The right panel opens on Questions (what agents wait for) by default; a tab you chose on a wide screen is still remembered.

## 2.3.21

- Links without Tailscale (Settings → Server → Other computers): a computer dials the server's public https address itself (port 443, a WebSocket upgrade any reverse proxy passes) and keeps a few connections open; the server reaches it through them. Neither Tailscale nor an open port is needed, and to a national filter it is ordinary TLS to a web site. An already connected computer gets its link from its menu ("Link without Tailscale"); a new one pastes a one-time code (30 minutes, once) made on the server. The server signs in over the link with a pair key the computer gives when it joins, never a password; a link is one more address of the computer, tried after Tailscale and the local network. An optional entry point (host:port of a forwarder in your own country) is dialled instead while the certificate is still checked against the server's name. Removing the computer on the server ends its link.
- ↗ (open a computer's own panel): a browser in the same local network as that computer continues at its local address (when the computer's "Local network" switch is on), so a page pinned from that tab opens over the local network instead of Tailscale; elsewhere it stays on the Tailscale address.

## 2.3.20

- Shared network (Settings → Server → Other computers, off by default): the server gives every connected computer the connections to all the others and to itself, so the panel of any computer, opened directly, shows the whole network without adding each one again. Sign-ins go only to computers the server already signs in to, over Tailscale, and each computer connects them itself (sign-in, check, pairing) as if the owner typed them; computers it already knows are left alone, nothing is removed. Repeated every 6 hours and after each new connection.

## 2.3.19

- New agent skill `deck-limits`: an agent asks this computer's DeckAway how much of Claude Code, Codex, Antigravity (Gemini) and Kimi is left, the plan for the day (what should be left when the window's current day ends, as on the page), the spare or the overspend with an explanation, which to spend first and which to save, and the local models that cost no subscription. DeckAway answers from the limits it already keeps (no extra calls to the services), over the private local relay `deck-local` uses (`GET /limits`).

## 2.3.18

- Connected computers over a relayed link: a read whose connection dropped before it was sent (pictures, session lists) is tried once more instead of failing at once; changes are still never sent twice. The gateway's log names why a request to a computer failed (place and error type), so a slow computer and a dropped link can be told apart.

## 2.3.17

- Agent skills across computers (Settings → Agents → Agent skills): which of your own skills each computer has, and whether it matches the shared copy. "Share from …" keeps a skill as the shared copy on the server (`~/.config/cc-panel/shared-skills.json`, up to 256 KB), "Install everywhere" or a computer's chip installs it for every agent there. The settings files a skill names under `~/.config` (such as `~/.config/beszel/env`) travel with it, server to server, never through the page. What an install replaces goes to `~/.config/cc-panel/skill-trash`; nothing is deleted. DeckAway's own `deck-*` skills are not listed.
- Secrets for agents now list every computer: which has each name, and "To all computers" copies a value to those that lack it (server to server).
- The encrypted backups now carry the secrets (`vault.json`) and the shared skills.

## 2.3.16

- Secrets for agents: each computer keeps named values (Settings → Agents → Secrets; names are shown, values never). An agent uses them by name, in one command's environment or a project's `.env` (0600), without the value entering its conversation (`integrations/vault.py`, taught by the new `deck-swarm` skill and the session note).
- A value the computer lacks is asked for as a question: the card offers the computers that have it (DeckAway copies it panel to panel, never through the page) or a field to paste it. The agent hears that it came and how to use it.

## 2.3.15

- Questions from agents: http(s) addresses in a question, its explanation and a sent answer are links (they open in a new tab); the rest stays plain text.

## 2.3.14

- Screen view: a picture whose path is on the screen more than once (the agent read the file, then named it in its answer) no longer blinks while the agent works; every copy after the first was rebuilt on each frame. A picture is no longer moved when lines above it go away.

## 2.3.13

- Screen view: Claude's spinner no longer shakes the text beside it (its symbols are not in monospace fonts and were drawn at changing widths); each now takes one character cell.
- Screen view after the window was resized: the agent's screen redrawn at each size (Claude Code's header once per resize) is shown once, and a rule from the wider window no longer glues itself to the next line ("─────> Try …").
- Screen view: the live screen replaces only the lines that changed, so a picture on screen no longer blinks while the agent works, and long screens redraw faster.

## 2.3.12

- Settings: the heading has a computer list when computers are connected; choosing one switches the page and keeps settings open on the same tab, now for that computer.
- Settings: the former "Computers" tab is now "Server", first and set apart: what the server keeps for every computer (connected computers, network, local network, direct terminals, containers). Agents' background processes and sleep/daily restart are per computer and moved to "Agents".
- Local models: an error says which model and which step it is about ("Installing Qwen3.8 Flash-Next Heretic · 256K: …"). A failed install is shown by the install button, not under the model already installed. When the GPU is busy, the error names the model server found on that computer. Installing a new model is set apart under its own heading.

## 2.3.11

- New agent skill `deck-models`: which local models the owner has, on which computer and whether they answer now, a direct question to one, and the list itself (`~/.deckaway/models.json`, keys only by environment variable name). Works without the panel; models DeckAway manages are listed from `deck-local`.

## 2.3.10

- Flash-Next heretic on Windows reuses model files already on the computer (`%USERPROFILE%\models`, LM Studio, Hugging Face cache, or a folder you add): a file with the pinned checksum is linked instead of downloaded, or copied when it will be patched. Your own copies are never changed.
- Settings → Local models: for a model in several files, the single "Model file" list is replaced by a line saying how many of its files are already on the computer and how much will be downloaded.
- The Windows model scan skips `venv`, `node_modules`, `site-packages` and `__pycache__`, which used up its limit before the model files were reached.

## 2.3.9

- Fixed: with tmux 3.5 or newer, a message to a session open in the Screen view was refused with "client is read-only" (since 2.3.7). The live screen no longer attaches read-only; it still never resizes the agent's window.

## 2.3.8

- Local models on Windows: a recipe for heretic Qwen3.8-Flash-Next (125B-A6B) at 256K context on one 24 GB NVIDIA card, served by Strata. DeckAway downloads the pinned Strata Terminal and unsloth's UD-Q4_K_XL shards, applies huihui-ai's abliteration patch in place (no extra programs, checked tensor by tensor) and starts the model on loopback with its own key. Needs 128 GB of RAM and about 120 GB of disk.

## 2.3.7

- Screen view is live: the computer sends the open session's screen as it changes (about ten times a second while an agent works) instead of the page asking every 2.5 s, and only the lines that changed. The agent's window is never resized for it. A computer on an earlier version keeps the old way.

## 2.3.6

- Screen view: tables an agent draws in box lines are shown as tables that fit a phone, also while they are still being written.
- Screen view: reading older output is no longer moved by new output; the arrow at the bottom takes you to the newest.
- Chips under the screen also offer text the agent proposes for pasting (a quote or a text block), copied without Markdown marks, and a `!` command can be run in the Claude session itself.

## 2.3.5

- Windows sessions on a WSL computer no longer inherit the markers of an agent that started WSL: Claude Code saves its conversation again (summary, context and titles come back), the screen keeps its colours, and links in the terminal open. No-colour settings inherited that way are dropped; the owner's own agent settings stay.

## 2.3.4

- New session in Windows: the projects folder list is shown even when the folder is empty, and GitHub repositories are offered as in Linux; a picked repository is cloned into the Windows projects folder.
- Installing an agent in Windows shows what it does instead of a screen of encoded command, and downloads without PowerShell 5.1's slow progress bar.

## 2.3.3

- Direct terminal: turning the switch on answers at once instead of waiting for the first certificate (which could outlast the gateway and leave the row showing "Off"). The row says what the computer is doing — saving, checking Tailscale, getting the certificate — and updates by itself until the address or an error appears.
- Direct terminal is on by default for every computer that has not switched it off. It starts only once the tailnet has HTTPS Certificates turned on in the Tailscale admin console; until then the row says what is missing.

## 2.3.2

- Mobile output search keeps its close button reachable in WebKit. Folder and repository search keep a stable results viewport. Folder discovery shows a loading skeleton and offers retry after an error. A failed sign-out reports an error and keeps the page available for retry. Network settings wait for the saved state before becoming editable and keep pending switches protected during refreshes.
- Browser regression now records frontend metrics and actual control interactions, with an optional V8 function coverage report. CI runs a fast smoke gate and isolated performance budgets on every change; complete Chromium/WebKit regressions are sharded for nightly and manual runs.

- Mobile forms follow the visible viewport when the iOS keyboard pans the page. Session names disable contact autofill. New sessions default to Windows when available; an explicitly saved runtime choice is retained.

- Direct terminals avoid cross-origin document and terminal-object access in WebKit.
- Certificate tests remain compatible with Python 3.10. Direct-terminal browser checks cover settings confirmation, signed frame selection and gateway fallback.

## 2.3.1

- Direct terminal on macOS: the Tailscale app's binary is run as its command-line tool (`TAILSCALE_BE_CLI=1`), so a panel started by launchd gets an answer instead of opening the app. The certificate comes on standard output and the panel writes it to its private folder, which also works with the sandboxed App Store version.

## 2.3.0

- Direct terminal: a connected computer can serve its terminals straight from its own Tailscale HTTPS name (Settings → Computers → Direct terminal, off by default). When the browser reaches that address, keystrokes no longer travel to the gateway and back; otherwise the terminal keeps coming through the gateway. Needs MagicDNS and HTTPS Certificates in the Tailscale admin console. Hotkeys, copy replacement and link handling inside such a terminal are not available yet.

## 2.2.0

- Apple Silicon Macs with at least 16 GiB of unified memory can install a pinned Qwen3.5 9B Metal recipe with a 32,768-token context. Setup reuses verified cached GGUF files, checks memory pressure during loading and model probes, and registers a source after text and tool calls pass.
- Local Pi sessions and delegated workers use compaction budgets that fit smaller local models. Pi installation requires a supported Node.js version.

## 2.1.2

- Claude's Review your answers screen shows Submit answers and Cancel in the panel instead of returning to an earlier question. Submitting checks the current answer summary before sending Enter.
- Terminal scrollbars use dark tracks and visible thumbs in Chromium and WebKit, including isolated terminals.

## 2.1.1

- DeckAway keeps the cursor steady in embedded terminals while retaining the agent's cursor shape and visibility changes.

## 2.1.0

- New sessions show an unavailable saved Docker computer and let the owner explicitly select local Docker without losing the draft.
- Long Markdown files keep their rendered preview across pages instead of silently switching to source text.
- The bundled `deck-local` skill lets Claude Code, Codex and Antigravity hand work to a managed local or paired DeckAway model and verify the result in the current session.
- Settings → Local models lists the installed copies and lets the owner remove an inactive copy, including a rollback copy after confirmation. Saved paired model connections can be disconnected separately.
- Session headers show the model and its computer once. Wrapped output offers a Full answer button that starts at the latest recorded reply and keeps earlier messages available above it.

## 2.0.1

- Claude Code and Pi can use a managed model running on a paired DeckAway computer. Attach the model under Settings → Local models, then choose it as the source for a new session. Existing sessions keep their original model bindings.

## 2.0.0

- DeckAway installs on Windows 11 as a native PowerShell application. Existing WSL panel installs remain supported as a legacy option.
- Settings → Local models installs pinned Qwen3.8 27B recipes on supported RTX 3090, 4090 and 5090 cards. Windows uses a native CUDA runtime, and Linux x86-64 has its own runtime. DeckAway scans model caches and offers matching files or a download. A release becomes a model source for Claude Code and Pi after a message and tool-call check.
- Settings can install missing Windows agents, start or stop the model, and roll back to a verified release. Existing sessions retain their model and conversation. See [local model setup](docs/local-models.md) for requirements and hardware verification.
- Local Claude Code and Pi can use SearXNG through a local Docker Engine or an existing loopback search service. Windows users can opt into Docker Desktop with the Hyper-V backend where supported.
- Update controls retain focus and respond to presses during release status refreshes.

## 1.96.2

- Windows subscription limits: `/api/usage` now checks Windows agent sign-in alongside WSL so Claude, Codex, and Antigravity limits show up on Windows PCs where agents run in Windows (not WSL) — reading Claude and Codex credentials from the Windows profile (preferring the fresher token when both exist) and running Windows `agy.exe -p /usage --output-format json` via PowerShell when WSL has no signed-in Antigravity CLI.

## 1.96.1

- Windows sessions in the file browser: fixed home (`~`) and parent navigation so Windows sessions use the Windows user folder (`C:\Users\<user>`) instead of Linux `$HOME`, stop at a Windows Drives view (`C:\`, `D:\`, …) instead of ascending into Linux `/mnt` and `/`, and never flash Linux folders in the new-session dialog while Windows folders are loading.

## 1.96.0

- Windows PowerShell probe: fixed `UnicodeDecodeError while starting PowerShell` on non-English Windows (CP866/CP1251 stderr or BOM/console-encoding errors) by decoding subprocess output with `errors='replace'`, avoiding nested-array unrolling in the agent check, and emitting ASCII-safe base64 UTF-8 JSON (`DECKAWAY_B64:`).
- Filesystem freedom: the file browser, project directory setting, new-session paths, and Windows sessions are no longer restricted to the home directory (or `C:\Users\<user>`); any folder the OS user can access (`/opt`, `/Volumes`, `/mnt/d`, `D:\...`, symlinks, etc.) can be browsed, created, or opened in a session while `~/.config/cc-panel` remains strictly blocked. The file browser now navigates all the way to `/`, supports Windows drive breadcrumbs (`C:\`), jumping to any path, and creating new folders (`/api/file_mkdir`).
- Open folder on this computer: when the browser is on the same computer as the selected panel (`here.js` + `integrations/local_open.py`, `/api/open_folder`), an "Open folder" button in the status bar, session menu, and file browser (plus "Reveal in folder" when viewing a file) opens the directory directly in Finder (macOS), Windows File Explorer (WSL `explorer.exe`), or `xdg-open` (Linux desktop).
- Clearer session runtime & path display: sessions running in Windows now show a `Windows` badge and real Windows paths (`C:\Users\...` instead of `/mnt/c/...`) in the header, sidebar, and tooltips; sessions on WSL hosts clearly distinguish `Windows` vs `WSL`, and duplicating a Windows session preserves its Windows runtime and folder.

## 1.95.0

- Windows (PowerShell) sessions: added Antigravity CLI (`agy`) support (detection, launch, `--continue` resume, `--dangerously-skip-permissions`, install and sign-in via PowerShell from both the new session dialog and Settings → Agents), defaulted Windows projects to `C:\Users\<user>\dev` (auto-created and configurable in Settings → General), showed the searchable list of Windows `dev` folders and recent Windows projects in the new session dialog, remembered the chosen Windows/WSL runtime per computer, grouped Windows sessions by project folder, and enabled the file browser for files inside the Windows user folder.

## 1.94.2

- Antigravity CLI: idle sessions stop blinking as busy (the panel now ignores terminal-mode keepalives that leave the visible screen unchanged), and permission dialogs / numbered prompts are detected for the question card, Questions tab, push notifications and Telegram.
- Installers: replaced remaining user-facing "Agent Deck" labels and ttyd window titles in the Windows, Linux/systemd, macOS and Docker installers with "DeckAway", while keeping existing service, task and file names intact for upgrades.
- Hardening and concurrency fixes: prevented the schedule loop from holding locks across usage checks and sends; tightened SSRF and timeout enforcement for image fetching (rejecting multicast and CGNAT/Tailscale ranges on Python 3.10+, enforcing total transfer deadlines, and falling back across IPv4/IPv6 addresses); restricted `/api/here?` to loopback with CORS preflight support; added symlink, path-containment and atomic-update guards for uploads, Windows folders, skills and backup restore; fixed container socket failover and thread-safe caches across the panel.

## 1.94.1

- Windows installer: when the Linux distribution does not start, it shows what WSL itself said and advice for that cause (virtualization off, a restart pending, otherwise how to check and retry) instead of always asking to create a user in it.

## 1.94.0

- Antigravity is a main agent beside Claude and Codex: the new session dialog always offers it (with an Install step until it is installed), and its limits are in the limits line under the message field: the weekly Gemini window first, the five-hour one and the Claude and GPT group in the full list. They come from Antigravity's own `/usage` (`agy -p /usage --output-format json`, every five minutes, never updating itself in between), not from Google's service with its sign-in.
- Gemini CLI is gone from the panel: Google no longer lets Google accounts and their subscriptions into it. A session left with it reads as a plain terminal.

## 1.93.1

- A long address an agent cuts into lines is one link again, in the live terminal and in the screen view: indented pieces and pieces with empty lines between them (Antigravity's sign-in link) are joined, and a tap on any piece opens the whole address. A piece is joined only after a line that filled the terminal's width, or after an empty line when it is clearly part of an address, so text under a short link stays apart.

## 1.93.0

- Antigravity CLI (`agy`), Google's successor to Gemini CLI, is an agent: installed and updated from Settings → Agents, signed in with a Google account (Google AI Pro/Ultra included) by opening the link it prints and pasting the code back, started without questions by `--dangerously-skip-permissions`, continuing the folder's last conversation after a restart. Gemini CLI stays for a paid API key; its card says that Google accounts now need Antigravity.

## 1.92.3

- An answer to a decision reaches its agent exactly once. Sending first writes the answers down as sent together with the prompt to deliver, in one transaction, then queues the prompt under that delivery's own name; a panel that stopped in between delivers it at its next start, and the queue (Schedule) never adds or types a named prompt twice. A queue that refuses leaves the answers waiting.
- The gateway gives up on a quiet computer in time: a request's timeout now covers waiting for a free slot and for another request's sign-in, not only the connection, so requests queued for an offline computer no longer add up their waits. The Questions tab's reads give up after 8 s.

## 1.92.2

- Questions tab reacts at once: each computer's decisions are drawn as soon as it answers, so an offline computer (which took 25-35 s to fail) no longer holds back the list; healthy computers are asked every 4 s while the tab is open, and at once when a session list shows a changed count.
- Taps are never lost: cards are updated in place instead of redrawn, and nothing changes under a pressed finger or mouse (Safari does not focus a pressed button, so a redraw could swallow Send or an option).
- Sending one answer no longer disables every other card or waits for all computers to be read again; the card shows "Sending…" and becomes "Sent" at once. Draft saves of one question run one at a time, and the server sends an answer once even when the panel and Telegram send it together.

## 1.92.1

- Questions tab: a question answered elsewhere (Telegram, another device) closes its card at the next check even while its answer field has the cursor, so its Send no longer fails with "No answers to send". A Send or draft that reaches a closed question reloads the list and says it was already answered.

## 1.92.0

- DeckAway brings three skills for every agent and puts them into Claude Code's and Codex's skills folders: `deck-support` (support duty: chats, monitoring, logs, tasks in Dotasker or any tracker), `deck-next-task` (take and deliver the next tasks in parallel work trees, delegating to other agents) and `deck-server` (Dokploy, Uptime Kuma, Beszel, Bugsink, VictoriaLogs, backups). A project's own settings live in its `.deckaway/` folder. A folder of the same name that is yours is never touched.

## 1.91.1

- The age in a session's row is how long its agent has run since it was last started (a restart, a wake, the daily restart), so it tells how old the running version may be. The conversation's age stays next to the context bar.

## 1.91.0

- A session's row shows how long its conversation has gone on, under its tokens, red after three days. A restart that continues the conversation keeps its age; `/clear` or a new session starts again.

## 1.90.1

- The inbox button in the sidebar's header is gone: the Questions tab is the one place. The panel button in the session's bar shows how many questions wait, as a number, on a desktop too.

## 1.90.0

- The decisions agents file (the Questions tab) come to Telegram too: one message each, from every connected computer, with a button per offered answer; reply with text for your own. The answer goes to the decision's computer and its session, as "Send" in the panel does.
- Telegram keeps only what still waits: a question answered, closed or dismissed anywhere is deleted from the chat, and so is a text reply once it went. A message older than two days, which Telegram no longer lets a bot delete, loses its buttons as before.

## 1.89.0

- One place for everything agents wait for. The sidebar's "Waiting for you" dialog is gone: its button opens the Questions tab, which now lists questions on agents' screens first, then the decisions agents filed, from every session on every connected computer in one list (no "This session / All sessions" switch). Each answer goes to the computer it came from; the count on the button, the tab and the app icon covers both.
- Each session in the list shows the tokens it spent today, on the right of its row; the tooltip splits them into input, cache write, cache read and output, and gives yesterday's total. Counted on each computer from the agent's own conversation files (Claude Code with the agents it starts, and Codex), every minute, across every conversation the session has had since the panel started.

## 1.88.0

- Agents no longer pile up on old versions. Once a day an agent that has run for a day is restarted with the same conversation after three hours without activity, and so runs the installed Claude Code or Codex. An agent idle for three days is stopped: the session stays in the list as asleep, and "Wake" under the message field, or simply sending a message, continues the conversation (the message goes once the agent is ready). Neither happens to a session with an open question, a held message, a limit it waits for or text typed in its input box. Settings → Computers sets the days (0 = never) and turns the daily restart off, per computer.

## 1.87.3

- "Waiting for you" lists only agents' questions. A session that has just finished work waits for nothing; it stays marked in the session list and on the board.

## 1.87.2

- Screen digests on the board ask Codex for gpt-6.1-sol. The model was picked from Codex's own model cache, which can list a Sol a ChatGPT sign-in is refused (gpt-6.2-sol), and then every digest failed.

## 1.87.1

- Agents now really get DeckAway's notes when a conversation starts: an installed panel keeps its helpers next to the session hook, and the hook looked for them one folder up, so the note on filing questions for the owner (and, before it, the note on other agents ready for a task) never reached them. The note also says plainly to file decisions during duty, loop and scheduled runs instead of asking with a question tool.

## 1.87.0

- Questions from agents get a tab of their own in the side panel, in place of Gallery. An agent that needs your decision and can carry on without it, a duty run every half hour above all, files it there instead of asking in the chat, where it scrolled away between runs. The tab lists the open session's questions or every session's on this computer; the count is on the session, the tab and the sidebar button. Tap an offered answer, type your own or dictate it with the card's microphone; drafts are kept on the computer, so a phone and a desktop see the same. "Send" or "Send all answers" types one message per session once it is free, and the agent can read its answers itself until it marks them done. Agents learn this when a conversation starts, resumes or is compacted.
- The folder path in Files has a line of its own above the buttons instead of being squeezed beside them.

## 1.86.1

- The list of agents' background processes no longer shows the running agents themselves on a Mac. macOS does not let a program read the environment of its own programs (the session's shell, `sh -c`), so a process is now part of its session when the session's pane process is above it, and only what has come off a session is listed. The search never climbs to tmux, the panel or whatever adopts orphaned processes.

## 1.86.0

- DeckAway cleans up after agents. Closing a session in the panel also stops what it left running in the background: dev servers, emulators, test runs. Settings → Computers lists what agents left on the selected computer, with memory and age: processes of sessions that are gone (closed in the terminal or before this version) first, then what live sessions run detached. "Stop" ends one, "Stop everything from closed sessions" all of them. Only processes started from this panel's sessions are listed or stopped, recognised by the tmux pane they came from.

## 1.85.1

- A long suggested next prompt of Claude Code wraps onto several lines above the message field instead of ending in "…", so all of it can be read before a tap sends it.

## 1.85.0

- The question card under a session shows only the answers: the question itself is on the terminal right above it. The title is still shown when the terminal does not show the question (a Codex question behind its composer) and in the inbox.
- Claude Code questions of several choices (checkboxes) are answered from the card: tap the options to mark them, type your own one in "Type something" if needed, then "Reply". The panel sets each box in the terminal, types the text into its row and confirms. These questions stay off Telegram and the inbox, where one tap is one answer.
- Claude Code's "Type something" row now reaches the card for every question, not only those read from the screen, so a question can be answered with your own text from the phone. "Chat about this" is left to the terminal.

## 1.84.0

- The file browser picks several files at once ("Select", then a tap per file or "Select all") and shares them together, as the files themselves, never an archive: on a phone the share sheet saves pictures and videos to Photos, or sends them to a chat or by AirDrop. "Download" saves them one by one where a browser has a downloads folder.

## 1.83.0

- A question card can be hidden (the × in its corner): for a question the panel cannot answer, or one already answered in the terminal. It stays hidden in this browser until the agent asks something else; the terminal and the key row still answer it. Error messages show a close mark; a tap anywhere on them closes them, as before.

## 1.82.0

- Answering a long Claude Code question from a phone no longer fails with "answer the previous question in Telegram first". A phone-sized window scrolls the top of such a question off the screen, and the panel took the rest of it for another question; the end of the question and its options are now enough to recognise it.

## 1.81.0

- Claude Code forms of several questions follow the screen. When one question of a form takes several choices (which the panel cannot answer), the card no longer offers a later question that a tap could never reach, so it no longer hangs: the form is answered in the terminal until the screen shows a question the panel can answer. The Submit tab now reaches the card, the board, the inbox and Telegram once the answers are given, instead of the already answered questions staying there.

## 1.80.0

- A message can carry up to 10 attachments instead of 4. A computer on an earlier version still refuses more than 4 with its own message.

## 1.79.0

- Attachments reach agents in Windows sessions. They were named by their place in WSL, which a Windows program cannot open; now each is copied into `%LOCALAPPDATA%\DeckAway\uploads\<session>` and named by its Windows path. The copies are removed after 7 days like the originals, and with the session.

## 1.78.0

- Telegram no longer sends the same permission question every few seconds. Claude Code now counts down before it denies a request by itself ("will automatically deny this request in 0:22"); that line changed every second, so each second looked like a new question, a new message, and a tap on the previous one was refused. The countdown is no longer part of the question (on the session's computer), and the bot on the gateway sends at most one message per session and menu every 30 seconds while the session keeps asking, whatever the computer's version.

## 1.77.0

- A session no longer looks busy for a few seconds, and then "finished", just because a terminal attached to it somewhere (a phone, another tab, a page coming back): the redraw that follows a change of window size is not counted as activity. That burst was what lit the "ready" dot on old sessions where nothing had changed.

## 1.76.0

- A Codex question asked while it works and left open after its turn ended no longer sticks with "Could not open this question": Codex 0.160 shows such a question only as text and has no form to open, so a tap on an option (here, in the inbox or in Telegram) sends that option as an ordinary message, which is how Codex expects the answer. With several questions the message names the one answered.

## 1.75.0

- "No reply needed" is kept by the session's own computer (and survives its restart), so a tile marked on the phone leaves "Waiting for you" on every device; the finished mark goes on every open page too. A computer on an earlier version cannot keep it: update it first (the board says the mark was not saved).

## 1.74.0

- A board tile that waits for you because the agent finished or its summary says it waits has a "No reply needed" button: the tile leaves "Waiting for you", the finished mark goes as if the session was opened, and the summary does not ask again until the next one. Kept in this browser. A real question on the screen stays until it is answered.
- Codex's approval dialog with a long command above its options ("Would you like to run the following command?") is recognised as a question again, so it reaches the board, the inbox and Telegram instead of the session looking busy.

## 1.73.0

- Board tiles can be arranged by hand: drag a tile by its handle (the six dots) to another place in its group, with a mouse or a finger, or focus the handle and press the arrow keys. The order stays in this browser; tiles pinned in 1.72.0 keep their place at the top.
- Each tile has a size, S, M or L (the letter at its top right): S keeps the name, state and one line; L takes two columns on a wide screen and shows twice as much of the screen.
- The pin button is gone: dragging a tile to the front of its group does the same.

## 1.72.0

- Board (the grid button at the top, ⌥B): every session of every connected computer at once, as tiles grouped by project, by computer or not at all. A tile shows the agent's state, what it last did (its summary), how full the conversation is and the bottom of its screen; a question is answered in the tile and a short message is sent from it, without opening the session. Sessions that ask or have finished come first under "Waiting for you"; the rest keep their place, pinned tiles first. The grouping, pins and drafts stay in this browser, and a tap on a tile's name opens the session.
- Settings → General → Board: "Screen digest by Codex". While the board is open, Codex (the Sol model) on the session's computer writes one line every few minutes about what the screen shows right now, for any agent or a plain terminal. Off by default: the screen text goes to OpenAI on that computer's Codex subscription. A computer on an earlier version shows its tiles from the session list only.

## 1.71.2

- Session titles come back after a reboot. The title a model keeps for a session was not saved with the session list, and a restored session got its own name as the owner's title, which kept the model's title away for good. Both titles are saved and restored now, and a session already restored that way takes the model's title again the next time its summary is read.

## 1.71.1

- A picture opened on an iPhone can be closed again after zooming into it. A pinch zooms the whole page there, and the close button and the bottom bar were left past the edge of the screen; they now stay over the visible part at their usual size, closing returns the page to its normal size, and a swipe down closes the picture too.

## 1.71.0

- Text copied from a session (the Screen view, or a selection in the terminal) no longer brings the agent's own wrapping: Claude Code breaks long lines at the screen's width with a newline and an indent, and pads them with spaces. The copied piece is found in what the agent wrote (its conversation file, whitespace aside) and the original goes to the clipboard, so a command wrapped on a phone pastes as one line. Tool output is not in that file; there the padding at line ends is dropped.

## 1.70.1

- A Mac's terminal opened through a gateway connects again. A phone's page asks one computer for many things at once; the panel listened with a queue of 5, and macOS resets the connections beyond it, so the terminal page and other answers failed with 502 and the terminal kept "connecting". The panel now queues 128 connections, and a gateway keeps at most 4 requests in flight to one computer, which helps a Mac not yet updated too.
- A remote terminal opens faster: the gateway asks for ttyd's page packed (190 KB instead of 730 KB) and sends it packed to the browser.

## 1.70.0

- The new session form lists the folders of the projects directory (`~/dev`), the ones worked in last at the top with when that was, and a search over their names: a tap fills in the folder and the session name, for when the folder's name is forgotten. A folder picked after a GitHub repository is used as it is, not cloned into. A computer on an earlier version gives the names only.

## 1.69.0

- Links an agent prints with their address hidden behind the text (Claude Code's "Ozon" or "DRIVE2" links) open on a tap, in the Screen view and in the terminal: tmux now passes them to the browser terminal (`hyperlinks` in `tmux.conf`, and the panel turns it on in a running tmux after an in-panel update), and the Screen view draws them as links. Only http, https and mailto addresses open; a `file://` one opens the file browser.
- Folders and files printed in the terminal are links too, as they already were in the Screen view: a folder opens in the file browser, a Markdown file in the viewer, anything else downloads.

## 1.68.0

- The installers end with the login and password in a box of their own, as the last thing on the screen, with the command that shows them again. On Windows they are read from WSL and printed after the Linux installer's lines, before the browser opens.
- The sign-in page has "Where are the login and password?": it says the installer showed them and gives the command for this computer (Linux, macOS, Windows PowerShell, Docker) that prints them again. The command never names the account.
- Several messages copied together on an iPhone (a photo and the messages around it) are pasted whole through "Paste with pictures": the page took the clipboard's text, which Safari gives for the first copied item only, and lost the others (all of them when the photo came first). The text is now taken from what the paste really put in, when that holds more.

## 1.67.0

A review of the whole product from five sides (speed, reliability, backend, frontend, UX) and the fixes it led to.

**Nothing is typed twice or into the wrong place**
- Held prompts go one at a time: each is taken from the file just before it is typed, the open question is checked again before each one, and the next waits for the session to go quiet. A failed send no longer drops the prompts after it, a cancelled prompt is never sent, and a save that failed (full disk) leaves nothing behind to send twice.
- A Telegram reply to a "finished" message is recorded before it is typed, so a restart in between never types it again. A question whose sending may have reached Telegram without an answer is marked uncertain and shown, instead of being sent twice; a request that never left (no connection) is still sent later.
- Settings files reach the disk with their folder, so a power cut cannot bring back a prompt that was already sent.
- A command chip runs on the computer it was tapped on, even if another one is chosen meanwhile.
- A session whose Docker computer is not available does not start against the local Docker silently; it says what to do.
- Two Windows Codex sessions in one folder no longer take each other's conversation.

**Edits are not lost**
- Text typed while a file is being saved stays marked unsaved; a new interface version never reloads the page over an unsaved file.
- "Send review" sends only the review: the message being written and its attachments stay.
- Review comments are kept per computer and file, never mixed between two computers with the same path; two devices saving one file at once cannot silently overwrite each other.

**Updates and installs**
- An update cut off half-way (power, kill) is put back on the next run instead of losing its backup.
- A session that could not be restored after a reboot is tried again instead of being forgotten.
- The macOS installer waits for a running update and its rollback restores the previous settings and launch agents. `install.sh` checks the same `ttyd` it writes into the service.
- Backups include the Anthropic-compatible providers and their keys.

**Faster**
- The page is sent compressed (about a quarter of the size) and built once per version and language.
- The session screen is sent only when it changed; the conversation file is read again only when it changed; new files in Changes no longer start a git process each; feature groups and the GitHub check are cached.
- One computer that does not answer no longer holds back the lists of the others. At most six terminals stay open.
- Very long lines (base64, hex) no longer freeze the screen; a large text file opens page by page.

**Interface**
- The new session form says whether the chosen agent is installed and signed in, with the step to take.
- On a phone the send state and errors stay visible with the keyboard open; an unreachable computer keeps its heading, says it is unreachable and retries on a tap.
- The open conversation view follows new messages; the inbox keeps keyboard focus; Tab moves through the page again on the screen view; review comments can be added from the keyboard; the quick switcher announces the chosen result to screen readers.
- Author colours in History are readable on light themes. "All computers are up to date" is said only when every version is confirmed.
- Fixed: turning Telegram off on another computer, dictation started twice by a double tap, dictation install hanging on a second tap, a folder link of a remote session checked on the wrong computer, search results left from another computer.

**Security**
- A pair proof must name this panel's own port, not only its address (outside containers and WSL).
- History and group diffs never show files from `~/.config/cc-panel`, as the file browser already did.

## 1.66.0

- Three more themes in the settings beside dark and warm light: **Black** (true black for OLED phone screens), **Dusk** (a calm blue-grey night with a lavender accent) and **Mint** (a fresh, cool light page with a teal accent). The sign-in page follows the chosen one; a test keeps text contrast at WCAG AA in every theme.

## 1.65.2

- A folder named like a version (`/Users/me/app/store/1.4.0`) opens in the file browser instead of downloading as a file `.0`: an extension needs a letter. A home path without a slash at its end and without an extension opens as a folder when it is one and downloads otherwise; paths outside home-like roots (`/api/send`) stay text.

## 1.65.1

- A question with a long command no longer pushes its answers off an iPhone's screen: WebKit neither shortened nor scrolled the text of a button, so the text is now a block of four lines that opens on a tap and scrolls in its own box.
- An answered question does not flash back for a moment, in the session's card or in the inbox: the agent's screen still shows it right after the answer, so it is left out for a few seconds.

## 1.65.0

- A folder the agent prints on the screen (`/Users/me/reports/run-2026-10-24/`, `~/dev/`, `./out/`) is a link: a tap opens it in the file browser, like `open` on a Mac. Only a path with a slash at its end, so `and/or/` and web links stay text.

## 1.64.1

- On a wide window the pencil of the quick prompts is back beside the keys: Claude's suggestion and the chips of the last answer sit below that row instead of pushing it to a line of its own.

## 1.64.0

- A light theme: warm cream paper, white cards, a coral accent, rounder corners and a rounded font where the device has one. Settings → General → Appearance: dark (as before), light, or the same as the system. Chosen per browser, drawn from the first paint, the sign-in page included.
- On the light theme agent output stays readable: greys are mirrored (white text and dark boxes become dark text on pale ones), light colours are darkened.
- Every colour, shadow, radius and font of the panel is now a token, so a theme only sets tokens.

## 1.63.1

- Claude Code's suggested next step is found when its input box is focused: the cursor drawn over the first letter and other colour codes no longer hide the button.

## 1.63.0 — 2026-10-24

- **Claude Code's suggested next step is a button.** When Claude finishes it often suggests what to say next, as dim text in its empty input box (“commit it”, “push and deploy when Fable is done”). The panel now shows that suggestion above the message field; one tap sends it to the session. Text you type there yourself, and the box's own “Try …” hint, are not taken for one.

## 1.62.1 — 2026-10-23

- The version under the session list opens the project's GitHub repository in a new tab.

## 1.62.0 — 2026-10-23

- **Paths and commands of the agent's answer, whole, with a tap.** A long path or a `! command` the terminal wraps across lines could be neither tapped nor copied. The panel now reads them from the conversation file, where nothing is wrapped, and shows the last answer's files, folders and commands as chips under the screen. A chip shows the full text and offers **Copy**; a file is downloaded (Markdown opens in the viewer), a folder opens in the file browser, and a command can **Run in a new terminal**: a terminal session of its own in the session's folder, where the command is typed and run. A file name with spaces ("…/Коэффициенты 1,22 и 1,55 сверка.pdf") is taken up to its extension.

## 1.61.4 — 2026-10-23

- **The Submit step of a Claude Code form of several questions gets its buttons.** That last tab (“Ready to submit your answers?”) names no keys under its options, so it was not taken for a question and the card kept offering the first question. The card now offers **Submit answers** and **Cancel**.

## 1.61.3 — 2026-10-23

- **Opened keys fill the width of a wide window.** The three rows under **…** stopped at 560 px and left an empty gap beside them.

## 1.61.2 — 2026-10-22

- **A Claude Code form of several questions moves on to the next one.** Claude writes the answers only at Submit, so the card under the screen kept offering the first question after it was answered. The card now offers the question the form shows.

## 1.61.1 — 2026-10-21

- **Claude Code installed in Windows by its own installer is found.** That installer puts `claude.exe` in `%USERPROFILE%\.local\bin` and only asks to add the folder to PATH; a Windows session without it there stopped with “claude is not installed in Windows as a program”. The folder is now searched too.

## 1.61.0 — 2026-10-21

- **Paste** among the keys under **…** (beside **Terminal** and **Wrap**) opens **Paste with pictures** in one tap: a message copied from Telegram on a phone lands there with its pictures, which a paste by the system menu into the message field cannot bring.

## 1.60.0 — 2026-10-21

- **Review a Markdown file and send the review to the agent.** A `.md` path an agent prints (“Plan written to plans/db.md”) now opens the file in the file viewer, rendered, instead of downloading it. **Comments** there turns on commenting: tap a paragraph, a list item or (in text view) a line, write what you think of it, and the block is marked with your note under it. **Send review (N)** puts one message in the field and sends it to the session: the file's path and, for each note, its line numbers, the quoted lines and your comment. Notes are kept in this browser until sent, like a draft.

## 1.59.0 — 2026-10-21

- **Claude Code always starts with its classic renderer in DeckAway sessions.** Its fullscreen renderer (offered by Claude Code itself, `/tui fullscreen`, and on by default on some computers) draws on the terminal's alternate screen, where tmux keeps no scrollback: the page showed one screen and nothing above it. Sessions now start with `CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1`, in WSL, on macOS and in Windows; a running session switches at its next restart. Switching with `/tui fullscreen` inside a session still works for that session.

## 1.58.4 — 2026-10-20

- **Claude installed in Windows with npm starts again.** npm leaves an extensionless `claude` script next to `claude.cmd`; PowerShell lists it as a program, the session started it, and Windows only asked which app should open “claude”. Only `.exe`, `.cmd` and `.bat` are started now, and a missing one is named in the session.

## 1.58.3 — 2026-10-20

- **A Claude session in Windows can be created again when a Claude account or model was picked for WSL.** That choice is hidden for Windows but was still sent, and the computer refused with “only Claude, Codex and the terminal run in Windows”.

## 1.58.2 — 2026-10-19

- **Codex in Windows can update itself.** Its update calls `powershell.exe` by name, and the PATH a Windows session reads from the registry did not always hold PowerShell's folder (“could not find update command `powershell.exe` on PATH”); PowerShell's and System32's folders are now added to it.

## 1.58.1 — 2026-10-19

- **Codex in Windows keeps its conversation.** Codex there runs no DeckAway hook, so its conversation id is now read from the file Codex writes in the Windows user's folder (same folder, started since the session or its last restart). The session gets its context bar, summary, questions and **Restart — continue conversation** back; until that file is found, continuing resumes the folder's latest Codex conversation instead of failing with “Codex conversation id is not saved”.
- **Codex in Windows starts as administrator too.** It now runs without its background server (`--no-daemon`, as in WSL): an elevated Codex refused to start one and stopped at once.

## 1.58.0 — 2026-10-19

- **Windows agents can run as administrator.** Run the Windows installer with `$env:AGENT_DECK_WINDOWS_ADMIN = '1'`: its keep-alive task then starts WSL with the highest rights, and agents in Windows sessions, the PowerShell terminal included, run elevated without a UAC prompt, so they can change services, scheduled tasks and `HKLM`. Without the option nothing changes; running the installer again for an update keeps whichever was chosen.
- When several WSL windows are open, Windows sessions are started through the elevated one if there is one, and the new-session dialog says whether the agent runs as administrator.

## 1.57.0 — 2026-10-18

- **An agent can run in Windows itself, not only in WSL.** On a Windows computer (DeckAway in WSL) the new-session dialog asks **Where the agent runs**: Linux (WSL) or Windows. Windows starts the Windows build of Claude Code or Codex (or a PowerShell terminal) in PowerShell, in a folder inside your Windows user folder, so it can read processes, services, the registry and startup items. The screen, keys, permission questions and reconnecting from the phone work as for any session.
- **No administrator rights.** The agent runs as the signed-in Windows user, unelevated; a step that needs more shows the Windows UAC prompt on that computer, where someone has to approve it.
- **Move to Windows / Move to Linux (WSL)** in the session menu starts the same work in a new session on the other side. The conversation does not carry over; the new agent gets the old session's summary as its first message once it is ready, and the old session stays as it is. A Windows session is marked **Windows** under the message field.
- **The opened keys fold with the same “…”** again, lit while open; the arrow that stood in its place in 1.56.7 did not read as a way back.
- A session started by the panel's systemd services gets WSL's interop socket named on its command: such services have none, a known cause of `UtilBindVsockAnyPort: socket failed`.

## 1.56.7 — 2026-10-18

- **The keys a phone needs most stay in sight: 1 2 3 4, ← → and ⏎.** Folded, the row now holds the four numbers, both arrows and Enter; ↑ ↓, Codex's question keys, Esc, Tab and ^C wait behind **…**. On a narrow screen the higher numbers fold first and Enter last.
- **Opened, the keys stand in three even rows by purpose**: answering, control, view. Each row fills the width whatever it holds. **Terminal** and **Wrap** look like switches with a dot that lights up when on, ^C is red, and **…** turns into a fold arrow.
- **The agent's /compact and /new (or /clear) are no longer quick prompts.** They duplicated the buttons of the session line below the field; only your saved prompts remain. On a phone the pencil beside them is gone too: **Edit quick prompts** is in the session menu, and with nothing saved the row is not drawn.

## 1.56.6 — 2026-10-18

- **The screen shows the conversation above what tmux kept.** Claude Code clears the terminal when it redraws (`ESC[3J`), and tmux then forgets everything above, sometimes all but one screen. Now what tmux lost is drawn above the terminal from the agent's own conversation file, Markdown included, without the turns still on screen; no button to press.
- **A photo copied together with its text is offered when pasted on a phone.** A paste by the menu put only the text into the field and dropped the picture without a word (the rule that keeps a picture of copied table cells out). Now a notice offers **Attach**; copied tables still bring only their text.

## 1.56.5 — 2026-10-18

- **A notification about another computer opens the panel again**, not `{"error": "not found"}`. Its link names the computer (`/?deck=…`), and the page was served only at a bare `/`.

## 1.56.4 — 2026-10-17

- **"Conversation" opens in place of the screen**, no longer as a window over everything: the message field, the answer keys and the microphone stay usable, so you can read an answer and reply to it, by voice too. The same button closes it.
- **The top of the screen offers the whole conversation** when tmux holds nothing earlier. tmux forgets what was above when the agent clears the screen (as Claude Code does on a full redraw); the agent's own file still has all of it.
- **Photos from the iPhone library attach to another computer again.** Safari exports such a photo while sending it, and what it sent could differ from the size it declared; the gateway took it for a cut-off upload and failed at 100%. The page now reads a file of up to 64 MB whole before sending it, and a gateway logs how far a failed relayed upload got.

## 1.56.3 — 2026-10-17

- **Older output you are reading stays in place while new output arrives.** The screen dropped its top line for each new one, so the text crept up under your eyes.

## 1.56.2 — 2026-10-17

- **The screen keeps more of the conversation.** It drew only the last 200 lines, often less than one long answer; scrolling to the top now draws earlier lines, up to the 2000 the computer sends, and the place you were reading stays put.

## 1.56.1 — 2026-10-16

Dictation says what it does.

- **A line above the message field follows each dictation**: the recording's time, then "Recognising… the text will go at the end of the field", then "Text added at the end of the field". It stays visible with the keyboard open. What you typed is kept, and the dictated text goes after it.
- **Voice input is one line about who recognises** (the computer and its model); the other computers are folded under "Computers", and recent dictations are two lines each with "Copy" and "To the field".
- **A computer where whisper.cpp was just installed is used at once.** "No computer" was remembered for five minutes, and a computer up for less than a minute counted as having none; a sleeping computer no longer holds the search.
- **The answer keys stay on a 320 px screen while typing.** The keyboard button took their room and ⏎ could be pushed out; Codex's question keys now go under "…" first.
- **The agent's replies in "Conversation" are drawn as Markdown**: tables, headings, lists and code instead of pipes and hashes. Your own messages stay as typed.

## 1.56.0 — 2026-10-14

Dictation.

- **A microphone next to the message field.** What you say is recognised by whisper.cpp on one of your own computers and put into the draft; nothing goes to another service. A copy already installed is used (whisper.cpp from Homebrew or built by hand, a model in a `whisper.cpp/models` folder or inside Audio Hijack or MacWhisper); a long press shows each computer's state, the copies it uses, and on a Mac with Homebrew installs only what is missing (`brew install whisper-cpp`, and an 870 MB model, resumed and hash-checked, only if none was found).
- **A long dictation is not lost.** It is cut at pauses into pieces of up to 18 seconds, each kept in the browser until its text is in the draft; a closed tab, a reload or a sleeping computer costs at most the last three seconds. The text of every dictation is kept for a week.

## 1.55.0 — 2026-10-14

Claude Code's permission prompts reach Telegram, and an architecture review.

- **Claude Code's "Do you want to proceed?" is a question again.** Since Claude Code 2.1 the permission dialog ends in "Esc to cancel · Tab to amend" and names no Enter key, so the panel did not see it: no Telegram message, no notification, no answer buttons. It now does, and the question carries the command it asks about (with its description), not only "Do you want to proceed?". A connected computer needs this version too for its own prompts.
- **Unexpected server errors are logged.** A 500 answer left nothing in the journal; now the method, the path and where the error happened are written there, never the error's text, which can carry a token.
- **Settings and secrets are written by one helper**: always mode 0600, through a symlink never, flushed to disk before the rename. Five slightly different copies had grown; the sessions file used a fixed temporary name, and a leftover one from an earlier version is removed.
- **No child process inherits the panel's standard input**, so `gh` or `git` can never wait for an answer that does not come; a test checks every call.
- **CI also runs ruff, ShellCheck and the browser tests** (Chromium and WebKit at an iPhone size). The page build fails when a script is missing from the bundle list or a top-level name is declared in two files.
- **New documents:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (components, the path of a question, trust boundaries, design choices, the three names in use), [SECURITY.md](SECURITY.md), [CONTRIBUTING.md](CONTRIBUTING.md); outdated passages of DETAILS.md and TESTING.md updated.

## 1.54.0 — 2026-10-14

The rest of the review, and the picture viewer.

- **The picture viewer fits the screen.** A tall screenshot (a phone's) was shown at its own size, running off the screen and under the caption bar; it now fits between the buttons on a phone and on a desktop.
- **"How it works" is in the "…" menu on a phone.** The bar keeps its button on a desktop.
- **"Sent", "Files attached", "Answer sent" are shown for four seconds** before the limits line comes back in their place; they were replaced at once.
- **The limits line is readable for every subscription.** The others were dimmed to 55%, below the contrast the rest of the page keeps; now they are in plain text and the session's own one is bold.
- **The computer selector keeps its room in a narrow sidebar or phone drawer**: the header is tighter there, and in the narrowest one the flag gives way to it.
- **Logging out ends that sign-in.** A copy of the cookie stopped working only after 90 days; now logging out ends it at once, other devices stay signed in. The login page no longer fills in the account name.
- **Pictures on screen:** the whole path must stand on screen, not only its end.
- **A slow clone does not hold other new sessions.** Creating a session from a repository kept every other new session and every rename waiting for up to five minutes.
- **Telegram does not hold the panel while it sends.** Questions and their buttons were sent with a lock held that status polls and button taps need.
- **Less work and traffic per poll.** A question scan parses an agent's conversation file again only when it changed, and asks tmux less; the open session's screen is sent once per answer, not as two copies.
- **macOS installs nothing with pip.** Processor and memory load come from macOS's own commands; installs that already have psutil keep using it.
- **Installers.** Linux: a failed Docker or memory-limit step is reported with the command to retry and no longer stops the installation. SteamOS: the script updates its own checkout first, keeps the previous image, puts it back when the new one does not answer, and removes only DeckAway's own older image.
- **A terminal session shows no agent controls again**: the attach button and the "restart", "conversation" menu items had come back for a plain terminal.
- **Settings no longer scroll sideways on an iPhone** when a local model's name is long.
- **The browser tests pass again** (192 in Chromium and WebKit); they had not been updated since the limits moved.
- **Unused interface text removed** from the 16 languages (143 strings), and the limits line, the question card and the keyboard shortcuts moved out of `app.js` into their own files.

## 1.53.4 — 2026-10-14

Fixes from a review of the whole code.

- **An unsaved file stays on its computer.** Choosing another computer with an unsaved file open in the editor is refused with a message; Save used to write the file under the same path on the computer chosen later.
- **A question card answers the question it shows.** A card with a typed answer was not redrawn when another session was opened or the question was replaced, while its buttons answered the new one.
- **Signing out leaves nothing behind.** Leaving the page wrote the screens, summaries and commit lists back after sign-out; the computer's name and addresses were kept too.
- **Limits are shown on short phones.** A rule from before the limits line hid it on screens up to 720 px high, together with its "…" button. The line is also measured again when the sidebar folds, the project panel docks or the keyboard closes, not only when the window changes.
- **Attaching.** A file that failed among others no longer leaves "Uploading… 100%" for good, and an error under the message field goes away with the next typed character.
- **Smaller ones on the page.** A quick prompt sent just before a computer switch no longer marks a session of the other computer; processor and memory load of the previous computer no longer overwrite the new one's with "—"; the closed-drafts button keeps its icon beside the text; lines around a hit in the output search are no longer pushed to the right; the port field and the worktree list no longer zoom the page on iOS.
- **One session that cannot be restored does not keep the others away.** After a reboot, a session of an agent this version does not know stopped the restore of every session after it, every five seconds, and the session list was never saved.
- **A stalled tmux no longer hangs requests.** Three commands had no time limit.
- **Summaries: two models at a time.** Ten sessions finishing together started a model process each, per language.
- **Telegram:** a batch of very long messages could exceed what is read at once and be fetched again forever; batches are smaller now.
- **Security, all low.** `POST /logout` without a sign-in no longer ends isolated terminal links; the cookie of a sign-in by a one-time link or a pair key is `Secure` behind https; `sessions.json`, `uploads/` and `backups/` are created private (their folder already was); the file browser refuses the settings folder by identity too (a file system that ignores case reached it as `~/.Config/cc-panel`); the picture fetch refuses IPv6 addresses that wrap a private IPv4 one.
- **Kimi settings:** a damaged file reads as "not set up" instead of failing the agents list.
- **Installers.** Windows: a failed download inside WSL is reported instead of "running", and the WSL restart notice stops the script as intended. Linux: a failed Claude Code or Codex download is said and does not undo the installation; the closing hint names Settings instead of a sidebar button that is gone. Docker: `WITH_CLAUDE` and `PANEL_USER` from `.env` reach the container.
- **For maintainers.** `release.sh` checks the built page and can be run again after a failed publish; `deploy.sh` says when the panel did not start; the installer tests that need no root run with the others; README screenshots show the current interface; unused styles are removed.

## 1.53.3 — 2026-10-13

- **Limits that do not fit the line fold behind "…".** On a narrow screen the line under the message field keeps the subscriptions that fit (the one the open session spends always among them) and a "…" button that shows the rest on a second line; a second tap folds them back.

## 1.53.2 — 2026-10-13

- **Processor and memory load moved to the sidebar's bottom row.** Under the message field they pushed the limits onto a second line on a phone. They now stand where "3 sessions · 1 working" was, next to the version; that counter is gone (the list above shows the same). On a phone they are seen with the session list open.

## 1.53.1 — 2026-10-13

- **The limits line is quieter.** What is left and what the plan expects were one bold `95%/86%`. They are two numbers now, without the slash: what is left stands out, the plan value and the time to the reset are plain.

## 1.53.0 — 2026-10-13

- **Limits moved from the sidebar to the line under the message field.** The sidebar's table of limits is gone, with its GitHub mark (GitHub is in Settings → Connections). Under the message field, instead of the agent, its model and one limit, there is every subscription in one line: its icon, what is left and what the plan expects (`95%/86%`), and the time to the reset in days, then in hours once less than a day is left. The subscription the open session spends is at full strength, the others are dimmed. Exact reset times are in the hint on hover.
- **The sidebar no longer has a line per local model.** The speed is still shown under the message field of a session that runs on that model, and the measurements are in Settings → Models.

## 1.52.9 — 2026-10-13

- **The line above the sidebar's bottom row and above the session's is one line.** The row with the session count and the version was lower than the row under the message field, so the border broke between them. It now takes that row's height, measured, since it differs between sessions and on a phone. In the phone's session list the row also stays at the bottom when the list is short.

## 1.52.8 — 2026-10-13

- **The bottom of the session list on a phone keeps the limits only.** A computer that does not answer, the local model's speed line and the "How it works" button are no longer shown there; all three stay on a desktop (help is the **?** in the session bar). The line with the session count and the version now has the same left and right edge as the limits above it, on a desktop too.

## 1.52.7 — 2026-10-13

- **A "finished" message in Telegram is two lines.** It carried the sentence about what was done, then a paragraph retelling the same, then the session, then "Reply to this message to send the agent the next prompt" every time. Now it is the sentence and the line with the session, computer and agent. A reply still goes to the agent as the next prompt; Settings says so once.

## 1.52.6 — 2026-10-13

- **The sidebar has one header row.** The computer selector had a row of its own above the flag and the buttons. It now sits in the same row: flag, selector, search, new session, waiting for answer; the row is as high as the session bar beside it, with one computer too. The button that opened the computers' settings from there is gone: they are in Settings → Network.

## 1.52.5 — 2026-10-13

- **The selected computer is not named twice.** With several computers the list began with a heading that repeated the name already chosen in the selector above it; that heading is gone, so the sessions start right under the row with the flag. A computer further down the list keeps its heading. Where the selector is not shown, the name stands next to the flag.

## 1.52.4 — 2026-10-13

- **The top of the session list is one row.** The address and the search field took two rows above the sessions. Now there is the country flag (the address, city and Tailscale address are in its hint), a search button, the new-session button and the waiting-for-answer button. The search field opens from its button; Esc closes it and clears the filter, so a hidden field never keeps sessions out of the list.

## 1.52.3 — 2026-10-13

- **An event is told once, not as a notification and in Telegram.** With both in use, Telegram now gets what needs you: an agent's question (answered there by a button, no longer also a notification) and finished work where the agent waits for your answer or approval, which the summary's model marks. Everything else that finished is a notification only. With no subscribed device, or when no device's push service accepted the notification, it goes to Telegram instead; whether a device then showed it cannot be known.

## 1.52.2 — 2026-10-13

- **Telegram messages open with their meaning.** A message began with the computer, the agent and the session, so the chat list showed only those. A "finished" message now opens with what was done and a question with the question itself; the session, computer and agent follow below.
- **A session is not announced as finished again when nothing happened in it.** "Finished" is read from the terminal going quiet after activity, and activity is not always work: typing, a redraw, a background task's counter. The same notification could arrive several times in a few minutes. A "finished" message whose summary is the one already sent for that session is now dropped, as push and in Telegram; sessions without a summary are announced as before.
- **The three headers of a desktop page are one height.** The computer switcher on the left was 54 px, the session bar 44 px and the project panel's tabs 49 px, so the line under them broke twice; all are 44 px now.

## 1.52.1 — 2026-10-13

- **A "finished" notification says what has just been done.** It carried the summary's topic line and the start of its text, which opens with the goal: the two lines a notification shows told what the session is about, not what happened. The model now also writes one sentence about what the agent has just finished or is asking, with the concrete result, and the notification is that sentence under the conversation's name; the Telegram message opens with it. The agent's latest message reaches the model four times longer than the earlier ones, so the result is not cut off.

## 1.52.0 — 2026-10-13

- **The conversation can be read when the terminal no longer holds it.** A restarted or shortened conversation leaves only its last screens in the terminal, and a question from the agent then refers to options that are nowhere to scroll back to. A **Conversation** button in the line under the message field (and in the **⋯** menu) shows what was said — your messages and the agent's answers, without tool output — from the agent's own conversation file, including what came before a compaction. Claude Code (and services run through it) and Codex; a connected computer shows it once it has this version.
- **Sessions are named after what is going on in them.** The model that already writes the summary also gives the session a short name in Latin letters (`fix-payment-webhook`), in the same request, and is asked to keep it until the work really moves to another task. It is shown wherever the session's name was: the list, the bar, notifications, Telegram. A session you renamed yourself keeps your name. On by default; **Settings → General → Session names** turns it off for the sessions of that computer. Claude Code and Codex.
- **Notifications say what was done, not that something finished.** A "finished" notification with a summary is now headed by the conversation's name (and the computer's, for a connected one) and carries only the summary; the line "Claude finished working" stays only when there is no summary to show. The Telegram message drops the same line.

## 1.51.1 — 2026-10-13

- **The context size is right at once after a conversation is shortened.** After `/compact` (or Claude Code's own compaction) the line under the message field went on showing the size from before until the agent answered again, because the size was read from the last answer. It is now taken from the compaction record itself.

## 1.51.0 — 2026-10-12

- **Pictures of messages copied from Telegram (and other apps) are attached.** Safari gives a text field only the text of such a copy — no files, no pictures — but pastes the pictures too into an editable block, as Notes receives them. A paste by ⌘V / Ctrl+V into the message field is now caught by such a block out of sight: the text goes into the field as before (undo included), the pictures are attached. A paste by the menu (a phone, a right click) cannot be caught that way: when its text names a picture, a notice offers **Paste with pictures**, a dialog with an editable block, also in the **⋯** menu.
- **A page left open says when it is outdated.** The interface reloads itself for a new version only when nothing is in use, which on a desktop with a terminal open was never: the page stayed on an old version for days and went on showing what later versions had fixed. A **Reload the page** button now appears in the top bar when the interface was updated and the page could not reload itself; drafts and attachments are kept. The check also runs every five minutes, not only when the tab comes back.
- **The line under the message field no longer disappears by itself.** One answer saying the session has no conversation hid the context, age and restart buttons until the next check half a minute later; the line now goes only when a second answer says the same.
- **A sent picture leaves the field together with the text**, not a moment later when the session list comes back.

## 1.50.0 — 2026-10-12

- **The message field no longer loses the keyboard in the middle of typing.** Every refresh of the session view put the whole message area back where it already was, which takes it out of the page for a moment, and the field lost focus: right after the page opened (now that it opens with the remembered list, typing starts before the first answer), after a session switch, whenever the view was redrawn. It is moved only when it really changes place, and then keeps focus and caret.
- **Folded keys use the whole row.** 1.49.1 always kept room for the quick prompts, so keys stayed hidden beside empty space. The room is kept only for saved quick prompts; without them the folded row takes the full width.
- **Terminals of the sessions in the list are opened ahead** on a desktop that uses terminals: the five most recent running agents, one at a time, after the open one is ready, so a switch shows a live terminal instead of "connecting". Each is a real tmux client laid out at its real size. Not on phones, not for shells or stopped sessions.
- **The project panel remembers what it showed per session**: commits, feature groups, the picture gallery and the home folder are on screen at once on a switch back and are replaced by the fresh answer; a failed read of the gallery shows the error instead of remembered pictures. Where nothing is known yet, placeholders stand in for "Loading…" in Commits, Feature groups, diffs, Files and Gallery.
- **Open a connected computer directly.** With a computer selected, the arrow beside the computer list opens that computer's own panel in a new tab at its Tailscale address, already signed in, so on the machine under your hands nothing travels through the gateway and back. The link signs in once and within a minute; its secret is given by the computer to the gateway only, and the attempt limit is the one passwords have. Both sides need this version. (A page served over https may not call a plain-http address, so the shortcut cannot happen silently inside the gateway's page.)
- **"This computer" can be set by hand** where the browser does not allow the automatic check (Safari): Settings → Network → ⋯ of the computer.
- A commit or a group's combined diff opened once is not fetched again; folders of the file browser open from memory and refresh behind; commits and feature groups survive a reload of the tab.
- README: a new opening and feature overview, screenshots retaken on current demo data.
- CPU and RAM show the last figures of that computer until the next ones; the GitHub block of the New session dialog shows the known sign-in and repositories at once.

## 1.49.1 — 2026-10-12

- **The key row no longer blinks.** At some window widths the row hid a key that did not fit, became narrower by that, was measured again, showed the key, and so on without end; the last key was drawn cut in half. The row is now fitted when the room it is given changes, not when its own width does, and that room no longer depends on whether the quick prompts are shown.

## 1.49.0 — 2026-10-12

The page stops jumping while it loads and stops showing "loading" for what it already knew.

- **The page opens with what it showed last time.** Sessions, the computer switcher and the other computers' lists, limits, local models, the version: all are drawn at once from what this browser saw before, per computer, and replaced in place by the fresh answers. Before, the list was empty, the switcher and the computer headings arrived a second later and pushed everything down. The very first time on a computer, placeholders of the final size stand in for the session list, the limits, the footer and the CPU/RAM figures. Signing out forgets all of it.
- **Switching sessions shows the screen at once.** The screens of sessions not opened yet are fetched quietly after the list (the eight most recent), so a switch shows text immediately and the fresh screen replaces it. A switch made while a list request was on its way no longer waits for that one and then for its own. Screens survive a reload of the tab (kept only in the tab's own storage, the end of each screen, gone with the tab).
- **A switch back keeps the summary, the context bar, the "send later" count and the Changes tab** of that session on screen while they are read again, instead of collapsing and reappearing. An unchanged diff is not redrawn, so a comment being typed under it stays.
- **The last lines of the screen are no longer cut off after a switch.** A row appearing above or below the screen (summary, context, a question) made it shorter without scrolling it; text that was being followed now stays followed.
- **Pictures of a pasted chat message are attached more often.** Most sites do not let another page read their pictures, so the pictures of rich text copied from a chat were silently left out. The panel now fetches such a picture itself: only from a public https address on the usual port (every address of the name is checked and the checked one is dialled, so a name cannot lead into your network), without cookies, up to 12 MB, and only if the bytes are a picture. A picture that needs its site's sign-in, or exists only inside that page, still cannot be fetched: save it and attach the file.
- **A terminal that finishes connecting no longer takes the keyboard away.** The terminal focused itself when its connection opened, seconds after the session was shown and again after every reconnect, so text being typed into the message field, the search or an answer went nowhere from that moment. It now leaves the focus alone while a field of the page is in use; a click on the terminal focuses it as before.
- The New session dialog opens at once instead of after the list of folders; the question card is asked for alongside the session list, not after it.
- With the project panel docked, switching to another computer that has a session of the same name no longer leaves the previous computer's changes on screen.

## 1.48.1 — 2026-10-12

- **The session list no longer slides sideways on a phone.** The enlarged touch area of the "+" in a group's row reached past the right edge of the list, so the sidebar could be dragged left and right. The area now stays inside the row, and the sidebar does not scroll horizontally at all.

## 1.48.0 — 2026-10-12

Fixes from a review of the last week, a first step towards talking to your own computer directly, and a tidier screen.

**Both sides must be updated for a computer to be reached at an address of the local network** (or at any address other than the Tailscale one it was connected by): the proof of the pair key changed. Until then such a computer is reached over Tailscale as before; one connected only by its local address does not answer the gateway until both have updated, which each does by itself within six hours.

- **"Continue after the limit resets" answers a limit notice once.** A notice without a date ("resets 3pm") left on an idle screen was answered with `continue` again the next day and after every panel restart; what was answered is now kept in the file and forgotten only when the notice leaves the screen.
- **A typed service key no longer outlives Settings.** The editor of "Claude on other models" stayed open behind a closed Settings dialog, so a key typed for one computer could be saved to another after a switch. It now closes with Settings and asks before dropping a typed key, like the other editors.
- **Local network sign-in is stricter.** An address that proved the pair key is asked again after a minute and in every other network; the proof names the address the gateway dialled, so a machine that only passes the question on to the real computer gets nothing; pair keys stop working when the panel password changes; a search answer no longer pushes out an address already kept; renaming a saved connection does not send its password again; a panel installed on its local address no longer trusts `X-Forwarded-For` from its neighbours.
- **Sessions come back after a reboot as they were:** Claude Code on another service's model resumes instead of opening a bare terminal, and an agent keeps the Docker it was started with.
- **"Send later" stays with its session.** The dialog names the session, a shortcut does not switch sessions under an open dialog, and if another session is on screen by the time you press the button nothing is sent until you press again. It moved from the message field into the three-dots menu; while something waits, the clock with the count is back by the field.
- **The quick message editor reads the list before it opens**, so a list that did not load, or was changed on another device, is not replaced by an empty or old one.
- **"This computer".** When the browser runs on one of the connected computers, the list and the bottom line of a session say so. The page asks `127.0.0.1` whether the installation with that id is here; only the right id gets a readable answer, and nothing else is served there. Asked on a desktop with more than one computer.
- **Keys that do not fit go behind "…" on a desktop too**, instead of wrapping into three half-empty rows in a narrow window; on a phone the row is spread over the whole width. Settings is a gear in the top row on a phone as well.
- **Settings → Agents is shorter:** agents that are not installed wait folded under "Other agents", a working agent's card drops its line about signing in, and "Add another service" is a visible button. A session on another service's model says so in the header and in the message field.
- A picture that failed to load once is tried again after a minute instead of never; a pasted fragment with dozens of pictures downloads only the ones that fit, never asks addresses inside the local network, and gives up on a slow or huge one.
- An update no longer restarts the panel in the middle of a `docker build` or a pull going through it; a computer that fell asleep is noticed by the Docker tunnel in about two minutes.
- A terminal-only agent that is not installed is refused with a message instead of opening a session on `command not found`; one that hangs on `--version` no longer holds up the list of agents; Codex is no longer told to hand a task to Codex.
- `sudo ./update.sh` points an existing checkout at the renamed repository.
- `integrations/decks.py` is split into connections, transport (`deck_transport.py`) and search (`deck_discovery.py`).

## 1.47.0 — 2026-10-12

- **Five more agents: Cursor, Gemini CLI, GitHub Copilot, OpenCode and Qwen Code.** Settings → Agents installs each with its vendor's own command and opens its sign-in; an installed one appears in the new session dialog with its "without questions" switch. A session keeps its conversation across restarts (OpenCode continues the last one of the folder), and the agent's own compact and "new conversation" commands sit behind the "more" chip. Context size, summaries and limits are not shown for them yet.
- **Claude Code on other models.** Settings → Agents → "Claude on other models" saves a service with an Anthropic-compatible address — GLM in one tap, or any https address — and a new Claude session offers it under "Model source". The key stays in a 0600 file and reaches Claude Code only through its environment.
- **Claude Code leads.** A Claude Code or Codex session is told in one line which other agents on the computer take a task in one command, so it can ask one for a second opinion or hand a task over when you say so.
- **Agents of the "program in a terminal" kind are described once** (`integrations/agents.py`, `frontend/agents.js`), so the next one is an entry, not new code paths.
- **The compact button has an icon that looks like compressing**, not like leaving full screen.

## 1.46.1 — 2026-10-12

- **The repository is now `matacoder/deckaway`.** Install commands, the update check and the installers use the new address. The old address keeps working: GitHub redirects it, so installed panels update as before and earlier install commands still run.

## 1.46.0 — 2026-10-12

- **Away Deck is now DeckAway.** The name changed in the panel, its 16 languages, the sign-in page, the installed app, Telegram messages, the installers and the documentation. Nothing moves on disk: `/opt/agent-deck`, `~/.config/cc-panel/` and the service names stay. Computers on earlier versions are still found and connected; Docker contexts created as `Away Deck: ...` are still kept in step and removed, new ones are described `DeckAway: ...`.
- **Pictures on the session screen no longer blink** while the agent's timer runs: the screen was rebuilt on every change of its text, and each thumbnail with it. Thumbnails already drawn are now kept.

## 1.45.1 — 2026-10-12

- **The bottom of the session list takes less room on a desktop.** Limit rows are lower, a local model is one line (its name, the last answer and the speed), and Settings is a gear in the top row next to the actions and the search instead of a wide button below. A phone keeps its Settings button in the session list.

## 1.45.0 — 2026-10-12

- **Text copied together with pictures (a chat message, a page fragment) is pasted with them.** The text goes where a paste always goes; the pictures are attached beside it, up to four. Emoji and avatars drawn as small pictures are left out. A picture its site does not let other pages read cannot be fetched by the browser: the panel says how many were attached, the rest are saved and attached as files.
- **A "compact the conversation" button** sits third in the bottom line of a session, after the two restarts; it sends `/compact` to Claude Code or Codex.

## 1.44.1 — 2026-10-12

- **A computer that takes a few seconds to answer is no longer reported as "did not respond".** 1.44.0 gave every connection four seconds; a waking Mac needs longer over Tailscale. The short wait now applies only when the computer has another address to try.
- **A picture is pasted from the clipboard anywhere on the page**, the live terminal included, not only with the cursor in the message field.
- **Scrollbars are dark on Windows**, in the panel and in the live terminal.
- **Claude Code on a Mac is no longer shown as "not running".** Its own installer starts the program from a file named after the version (`2.1.296`), and macOS reports that name; the panel took it for a stopped agent, so the state, "finished" notifications and resuming after a restart were wrong for such sessions.

## 1.44.0 — 2026-10-12

- **Works in an ordinary local network, next to Tailscale.** **Settings → Computers → Local network** has a switch per computer: when on, the panel also answers at the computer's local address (`192.168.x`, `10.x`, `172.16–31.x`). It is off by default and asks first, because the connection there is plain HTTP. The gateway can switch it for every connected computer.
- **One computer, several addresses.** **Find on the network** searches Tailscale peers and the local network (the `/24` around the gateway) and shows a computer seen in both as one row. A connected computer is reached over Tailscale first and over the local network when Tailscale does not answer; its row says which is in use. Connections accept local addresses, so computers without Tailscale can be connected.
- **A password never follows an address into another network.** The saved password is sent by itself only to the Tailscale address you entered. Any other address first proves a key the two panels agreed on while signed in; a foreign machine holding the same local address gets neither the password nor the cookie.
- **LM Studio is searched in the local network too**; a server found over Tailscale and locally is listed once.
- **Wide windows lose two rows.** The keys and the quick prompts share one row, and the computer and container names sit on the line of the context instead of below it. Phones are unchanged.
- Computers before this version keep working over Tailscale; they get a local address after they are updated.

## 1.43.2 — 2026-10-12

- **The bottom line changes after a restart.** It was drawn only when a session was opened, so a session moved to another computer's Docker kept showing the old name until the page was reloaded.

## 1.43.1 — 2026-10-11

- **One "…" on a phone instead of two.** Where the keys row has its own three-dots button, it now opens the agent commands (`/compact`, `/clear`, `/new`) together with the other keys; the second button is gone, and so is the row that held only the pencil (it appears with the commands).

- **The bottom line names the Docker the session really uses.** It showed this computer's default, so a session started before a computer was chosen for containers looked as if it already ran them there. Now the session remembers what its agent was started with; sessions started before this version show this computer until their next restart.

## 1.43.0 — 2026-10-11

- **Each session chooses where its containers run.** The new-session dialog has a **Containers** list (this computer or one marked for containers), and a new line at the bottom of the status bar names the computer the session runs on (left) and the one that runs its containers (right, with the Docker whale); tap the right one to change it, then restart the session to apply. The choice in Settings → Computers is now the default for new sessions. Sessions started before keep following that default.
- **Agent commands moved behind "…".** `/compact`, `/clear` and `/new` no longer sit in the row of quick prompts: the three-dots button shows them, and they hide again after one is sent.

## 1.42.0 — 2026-10-11

- **A closed Docker is opened by the panel.** A computer whose Docker is installed but not running can now be marked for containers: marking it opens Docker, and so does a command that arrives later while it is closed (the command waits up to a minute instead of failing). Works for Docker Desktop and OrbStack on macOS, Colima, rootless Docker on Linux and Docker Desktop on Windows; a system Docker that needs root is not started.
- The Containers card tells a Docker that is closed ("not running") from one the panel cannot find or start ("not found").

## 1.41.0 — 2026-10-11

- **Containers run on the computer you choose.** In Settings → Computers, mark a connected computer as one that runs containers and pick it for this computer's sessions: `docker` and `docker compose` typed by an agent then run on that computer's Docker, with no change to the commands. Agents stay on the weak machine, builds and checks go to the strong one. Nothing to set up between the machines: the panels already trust each other over Tailscale, so there is no SSH and there are no keys. Applies to a new or restarted agent session.
- **A Docker context per such computer**, named after it (`docker --context red ps`), created and removed by the panel; contexts it did not create are never touched.
- **The agent is told where its containers run**: at the start of a session it learns the computer's name and address, that local folders cannot be bind-mounted there, that published ports open on that computer, and how to run a container locally instead.
- A computer that is asleep or no longer marked answers the Docker command with the reason instead of a connection error.
- Limits of this version: folders of the session's computer are not mounted into remote containers (put code into the image, use named volumes or `docker compose watch`), ports are reached on the other computer's address, and only the computer the others are connected to (the gateway) can send its containers elsewhere.

## 1.40.0 — 2026-10-11

- **"Finished" notifications and Telegram messages say what was done.** When an agent finishes, the panel rewrites the session's summary right away and adds it to the notification and to the Telegram message: one line and a few sentences on the goal, what is done and what is next. Written by a model of the session's own provider, in the language of each device and of the bot, also for sessions on connected computers. The message waits for the model up to 30 seconds; a session whose provider cannot summarize (Kimi Code, Pi, not logged in) gets the earlier short message.

## 1.39.0 — 2026-10-11

- **Agent Deck is now Away Deck.** Another project already uses the earlier name. The new name is shown in the panel, the login page, the home-screen app, notifications, Telegram messages, installer output and the documentation. Nothing moves on disk and no setting changes: `/opt/agent-deck`, `~/.config/cc-panel`, service and container names, the repository address, the Windows Start menu shortcut and scheduled task, and the macOS log folder keep their names, and computers on earlier versions stay connected.

## 1.38.0 — 2026-10-11

- **Quick prompts.** A row of buttons above the message field sends a message with one tap: your own saved prompts (edited with the pencil at the end of the row, up to 24, one list for every connected computer) and the agent's commands, `/compact` and `/clear` for Claude, `/compact` and `/new` for Codex. Commands that drop the conversation ask first.
- **Send later.** The clock next to the send button holds a message until a set time, until the agent is free, or until the subscription limit that stopped the session resets. Waiting messages are listed there and can be removed; they survive a panel restart, are never typed into an open agent question and are sent at most once.
- **Continue after the limit resets.** A per-session switch in the same dialog, off by default: when an agent stops with a limit notice, the panel waits for the reset time named in it (Claude Code and Codex notices; the provider's counters when no time is named) and sends `continue`, once per reset.
- **Telegram says when an agent finishes,** and a reply to that message is sent to that session as the next prompt, also on connected computers. On by default for a linked bot; the **Tell me when an agent finishes** switch in the Telegram card turns it off. Installations on a plain Tailscale address, where browser notifications are unavailable, get the "finished" event this way.

## 1.37.0 — 2026-10-10

- Claude and Codex sessions started from the panel are asked, at the start of a conversation, to show a finished task: screenshots of the result (their paths appear as pictures on the Screen and in the gallery) and, for anything that opens in a browser, a link on this computer's Tailscale address instead of `localhost`. Work with nothing to look at is left alone. On by default; **Settings → General → Finished task** turns it off. It reaches a session at its next start, restart, `/clear` or compaction, and never agents started inside another agent or outside the panel.

## 1.36.4 — 2026-10-10

Fixes from a review of the last two days of changes.

- The panel no longer freezes while a session shows a very long line (`base64 -w0`, minified code): the picture search for the gallery took seconds on such a line, every five seconds, and every request waited for it.
- Feature groups: a deleted or failing repository no longer stops the grouping of the others; groups keep their language across a panel restart instead of being sorted again; a failed re-sort in another language keeps the groups there are; "Refresh" pressed while a pass is running is not lost; a model that answers with nothing is followed by the next model instead of sending commits to "No group" within seconds.
- Context size no longer drops to zero after Claude Code's own notices (an API error, an interrupt), and is still shown, with the conversation age, when the last message is a pasted picture of several megabytes.
- A session whose saved model source cannot be read gets no summary instead of one written by Claude; a provider that cannot summarize is asked again every few minutes, not on every poll.
- The gallery folder `~/.cache/agent-deck/gallery` and its lists are private to the user (the folder was created readable by others).
- The background fetch refuses `ext::` remotes.
- Phone project drawer: messages are no longer cut off inside it or laid over its tabs; a wide table, code block or diff scrolls sideways both ways before a swipe closes the drawer; it comes back with the file it showed, and unsaved text is never dropped without the question; closed, it is skipped by Tab and screen readers from the start.
- With the keyboard up on a phone, an opened summary gives its room to the conversation. A failed check no longer blanks the summary and the session strip for half a minute. Selecting summary text with the mouse does not close it.
- The gallery of a session is not shown for a session of the same name on another computer, and keeps refreshing after a computer switch.
- A download says it started, and more taps on the same file do not start it again.
- Context limits in Settings can be typed in any order; nothing is saved until red is above yellow.
- A commit opened from "not sorted yet" goes back "To groups"; the line-number column on a phone fits four-digit new line numbers.
- Tests for the 1.27.0 terminal-link, framing and paste fixes now run with the unit tests; the ttyd pins of the installer and the image are checked against each other.

## 1.36.3 — 2026-10-10

- The closed summary under the session bar is its headline only, shown in full (wrapped, not cut with an ellipsis); the first sentence of the description is no longer shown until the note is opened.

## 1.36.2 — 2026-10-10

- The summary under the session bar reads as a note: an accent edge, a tinted background, a bold headline and brighter text; the expand arrow is gone, and a tap anywhere on the note, the opened text included, opens or closes it.
- The conversation age is shown for conversations that begin with a picture: their first record is a single line of megabytes, which the start lookup now skips.

## 1.36.1 — 2026-10-10

- iPhone and iPad, panel opened from the Home Screen: downloading a file no longer leaves a blank white page. The file is offered through the share sheet (**Save to Files**); when the download took long enough for the tap to expire, a message with **Save** appears instead. The picture and PDF preview in **Files** downloads the same way.
- A notification that replaces an earlier one for the same session (or a repeated test) alerts again in Safari on iPhone and Mac: the earlier one is closed first, because Safari replaces a notification with the same tag silently.

## 1.36.0 — 2026-10-10

- Session strip, bottom row: **new conversation** and **restart** moved to the left, slightly larger and further apart; the context bar moved to the right, and before it a clock shows how long the conversation has been running (from the first timestamp in the agent's conversation file). `/api/session_info` returns it as `started`.
- The closed summary under the session bar takes two or three lines: its headline and the first sentence of the description; a tap still shows all of it.

## 1.35.0 — 2026-10-10

- The context bar's limits are set in **Settings → General** (this browser): yellow from 80k and red from 150k tokens by default (red was 160k). No official number exists; Claude Code users most often report the quality drop around 150k.
- Every file in **Files** has a download button right in the list, so a video, an archive or a huge log downloads without opening it first.

## 1.34.0 — 2026-10-10

- Session strip: under the session bar a quiet one-line summary of what the conversation is about (tap for a few sentences and when it was written); at the bottom, where the session tabs were, how full the context is (green, orange from 80k tokens, red from 160k; Codex also against its window) next to **new conversation** and **restart** icons. Read from the agent's own conversation file (Claude Code, also on Kimi or LM Studio, and Codex); the summary is written by a model of the same provider as the session, at most every 5 minutes while the session is open. New endpoint `/api/session_info`.
- The bottom row of session tabs is gone; sessions and **Waiting for you** are in the menu.

## 1.33.1 — 2026-10-10

- The phone project drawer no longer blinks or jumps back when a swipe lets go (half way or at the end) and slides in when opened with its button: the fade-in all dialogs share also moved it and restarted on every release, overriding the slide.
- The phone project drawer moves on its own compositor layer, isolated from the page, so iOS does not repaint a long diff on every frame of a swipe; the check for new changes on reopening waits until the drawer has slid in and the finger has let go.

## 1.33.0 — 2026-10-10

- The phone project drawer opens as smoothly as the menu on the left: closed, it now stays laid out past the right edge instead of being re-laid out on every swipe (with a long diff that took most of a second on a phone). On a phone it is no longer a modal dialog; the dimmed area beside it closes it, as with the menu.
- The code font size moved to **Settings → General** (Этот браузер); on a phone the A−/A+ buttons are gone from the project drawer and its five tabs share the full width. A wide screen keeps A−/A+ in the panel.

## 1.32.0 — 2026-10-10

- On a phone the project drawer keeps its tabs at the bottom, under the thumb, and diffs and files show one narrow line-number column (the new number, or the old one for a removed line) with less padding, so code gets most of the width.
- The phone project drawer moves as smoothly as the menu: reopening it keeps what it showed while a quiet check runs (no "Loading…" and full redraw mid-swipe), it slides out when closed, and letting go of a half-open drag no longer restarts the slide from the edge.

## 1.31.1 — 2026-10-10

- On a phone the right-hand project drawer is as wide as the menu on the left (it covered almost the whole screen).

## 1.31.0 — 2026-10-10

- On a phone the project panel (changes, commits, feature groups, files, gallery) is a drawer on the right, mirroring the menu on the left: it follows a swipe from the right edge, closes with a swipe back or a tap beside it, and the sidebar button at the top right toggles it. The session bar keeps only search, **⋯** and that button; the separate files and history icons are gone.

## 1.30.0 — 2026-10-10

- Gallery: a fifth tab in the project panel shows every picture the session's agents showed on screen, newest first, three per row, with the full-screen viewer to swipe through them. The panel keeps a private copy of each picture as it appears, so screenshots no longer vanish when the path scrolls away, the screen is redrawn, or the agent overwrites or deletes the file; the thumbnails under the output use that copy too. Up to 200 pictures and 300 MB per session, kept 30 days. Connected computers need this version for their gallery.

## 1.29.1 — 2026-10-10

- A session no longer disappears when the computer runs out of memory (Linux). systemd stopped the whole tmux session, shell included, when the kernel killed one of its processes, so a heavy agent with subagents and test stands could take its tab with it. The panel now tells systemd to end only the killed process (`OOMPolicy=continue` for tmux sessions and `cc-tmux.service`); the session stays and the agent can be started again with its conversation.
- Feature groups ask Claude Haiku from one fixed empty folder (`~/.cache/agent-deck/feature-groups/model`) instead of a new temporary folder each time, which Claude Code kept as a new empty project.

## 1.29.0 — 2026-10-09

- Any file can be downloaded: a file path an agent prints on the Screen (`/home/me/trip/plan.pdf`, `src/app.py`) is a link that downloads the file, and Project files offers **Download** for text files and for files it cannot show (archives, spreadsheets). Inside the home folder only, never the panel's settings, up to 40 MB; also for sessions on connected computers (they need this version too).

## 1.28.1 — 2026-10-08

- Feature groups are written in the panel's language: a repository nobody opened yet uses the language last seen in the panel instead of English, and groups written in another language are sorted again in the current one.

## 1.28.0 — 2026-10-08

- Feature groups are a tab of their own in the project panel and are always ready: the panel sorts new commits into features in the background, a few at a time, instead of regrouping 80 commits on a button press and dropping the result at the next commit. **Now** on top shows who works on what (each author active in the last 7 days and the feature of their latest commit); commits not sorted yet are listed as plain commits; groups show their authors, commit count and last change. A pass waits until the newest commit is 10 minutes old (or 20 wait); **Sort now** skips the wait.
- The repositories of this computer's sessions are fetched quietly every 15 minutes, so a collaborator's pushed branches appear without "Fetch from GitHub".
- Grouping models are tried in a fixed order: Claude Haiku (`claude -p`, no tools) and Codex's light model (`codex exec`, read-only sandbox without network), both on the subscription in an empty folder, then Kimi, then the first LM Studio model. The model picker is gone. Only subjects, authors and file names are sent, never code.
- BREAKING for connected computers on different versions: `GET /api/git/models` is gone, `/api/git/groups` answers with `now`, `pending`, `groups` and `commits` instead of `phase` and `head`, and the `git_group` action ignores `model` and `ref`. Feature groups of a connected computer need this version on both sides; an older one shows a note asking to update it.

## 1.27.0 — 2026-10-08

- Switching computers no longer waits for a message to be sent: it keeps going to the computer it was typed on, and once it arrives its text and attachments leave that computer's draft, so nothing comes back on return. If it fails, the draft stays and a notice says so.
- Security: a terminal link may only name one session. ttyd runs with `-a`, which appends every `arg` of the URL to `tmux attach -t`, and a bare `;` there chains any tmux command such as `run-shell`; a crafted link opened while logged in would have run a command on the machine. The panel and the gateway now refuse terminal URLs with anything but a single `arg=cc-<name>`. Update every computer: the check runs on the deck that owns the terminal.
- Security: the panel, its login page and the terminal can no longer be framed by another page (`X-Frame-Options: SAMEORIGIN`, `frame-ancestors 'self'`); another service on the same host could otherwise hide a terminal in an invisible frame and catch keystrokes.
- Security: text sent to an agent cannot end its paste early with a paste marker nested in another one; markers are removed until none is left.
- Security: the installers run Python as root in isolated mode (`-I`), so a module planted in the current folder is never imported; the static ttyd build is checked against a pinned SHA-256 before it is installed.
- Security: a connected computer can no longer exhaust the gateway's memory or stall question delivery for all computers: background polls accept at most 8 MB, other answers 48 MB, and every answer has a total deadline, not only a per-read timeout.
- A malformed login cookie (non-ASCII bytes) is a refusal instead of a server error; the login page escapes the user name and the error text.

## 1.26.4 — 2026-10-08

- Quieter logs and browser console: idle connections that the browser or proxy leave open no longer log "Request timed out" (hundreds of lines a day), a connection that times out before its first request no longer prints a traceback, and a picture an agent mentions that is not on disk answers the thumbnail with an empty 204 instead of a red 404 (opening it still says it is missing).

## 1.26.3 — 2026-10-08

- Text screen: the physical keyboard drives an agent's menu again — digits 1–9, Enter, Esc, arrows, Tab and Shift+Tab go to the session (as the on-screen keys do) whenever no field, menu or dialog has the focus, also for prompts the panel does not recognise as a question.

## 1.26.2 — 2026-10-08

- How it works is now a network topology with icons: you and your domain outside, then a private Tailscale network with three computers in different countries (the gateway with two agents, a laptop with its own Agent Deck and three agents, a workstation with LM Studio), links named by protocol and the internet services they call; three lines below explain Tailscale, the domain and several instances. The README shows the same topology. Phones scroll the diagram sideways.

## 1.26.1 — 2026-10-08

- How it works (the **?** next to search) is now an architecture diagram: your Tailscale network, your computer with the panel, ttyd, tmux, agents, projects and the private settings folder, and the internet services, with the protocol on each link. The README diagram shows the same zones.

## 1.26.0 — 2026-10-08

- A **?** next to the search field (in the sidebar on a phone) explains how Agent Deck works with a small diagram and how to check results remotely; the README has the same diagram. The search field no longer widens on focus.
- Sidebar: every computer heading and project heading has a **+** (on hover; always shown on touch screens). It opens the new session form on that computer, and for a project with its folder already chosen.

## 1.25.1 — 2026-10-08

- Desktop: the **⋯** menu opens under its button again instead of at the window's right edge over the project sidebar.

## 1.25.0 — 2026-10-08

- Session bar, tidied: the Link button is gone (links in the output open on a tap); on desktop the Files and History icons give way to the project sidebar, whose tabs are now icons. Output search is a field in the bar on desktop (the search icon opens it on a phone) with results in a card under it instead of a dimmed full-screen dialog.
- The **⋯** menu keeps what is used: restart with a new conversation, restart continuing it, duplicate the session with a new conversation (same folder, agent, permissions and model), rename and close; an update or closed-session drafts appear there only when they exist. Terminal in a new tab and New terminal in this folder are removed; the live terminal mode is a **Terminal** toggle among the keys.
- The sidebar keeps the place of limits and local models while they load (a skeleton the size it had last time), so the session list no longer jumps.
- Changes checks again every 15 seconds while it is on screen, so the agent moving to another worktree or a new edit appears without a tap; it never redraws under a comment being typed.
- Diffs open by themselves only for source code (up to 8 files, none over 600 changed lines); tests, translations, docs, configs, generated and vendored files stay folded until tapped. The same rule applies to Changes, a commit and a feature group.
- Telegram: when the same bot is still on on a connected computer, the warning offers **Turn off on <computer>**; the Telegram card's **⋯** menu disconnects the bot here.

## 1.24.0 — 2026-10-08

- Changes and Commits follow the worktree the agent works in: the panel looks for the last worktree the agent named in its output (its path or its branch) and shows that tree, marked "auto"; with several worktrees a quiet picker in the Changes header lets you choose one by hand. The output itself never leaves the server.
- A dialog no longer gets a blue outline around the whole window after a button inside it disappears (Update all in Settings → Computers).

## 1.23.3 — 2026-10-08

- Changes is more compact: repository and branch on one line with an icon refresh button; a clean tree shows one short note and the last commit's subject, author and time (the full message stays in Commits).

## 1.23.2 — 2026-10-08

- Commit rows are calm again: no coloured background or stripe, a neutral highlight on hover; only the author's name keeps its colour.

## 1.23.1 — 2026-10-08

- Desktop: a sidebar button at the right end of the session bar, mirroring the one on the left, shows and hides the project panel on its last tab.

## 1.23.0 — 2026-10-08

- Changes, Commits and Files are one project panel with three tabs. On desktop it is a right sidebar that the folder and git icons show and hide; it stays open across session switches and is remembered in this browser. On a phone the same icons open it full screen. Changes shows the last commit when nothing is uncommitted; Feature groups moved to a button in Commits.
- On desktop both sidebars (sessions on the left, project on the right) can be resized by dragging their inner edge or with the arrow keys on it; a double click restores the default width. Widths are remembered in this browser.

## 1.22.10 — 2026-10-08

Fixes from a four-way review (backend and installers, settings, the rest of the interface, security) of everything released on 2026-10-07.

- **Security:** Changes in history never shows the panel's own folder (`~/.config/cc-panel`) when the home folder is a git repository. A diff line quoted into a comment loses hidden control characters, and paste markers inside sent text are removed, so repository content cannot end a paste early and act as keys (Esc, Shift+Tab) in an agent. Git reads take no optional locks (an agent's `git add` no longer fails on `index.lock`) and never start a repository's `core.fsmonitor`.
- Images named without a folder are searched only inside a project folder under home, never in the home folder itself, hidden or personal folders (`Documents`, `Library`, …), reading folders lazily.
- Output search cuts multi-megabyte lines around the match; a stuck tmux is a clear error. The working-tree diff has a time limit; repositories using SHA-256 without commits work.
- macOS installer: Intel Macs (Homebrew in `/usr/local`) install again; the fix-up hint names only Homebrew's own folders. Windows installer: a host that refuses UTF-8 output (PowerShell ISE) no longer aborts the installation.
- Settings: a background refresh no longer steals focus or the phone keyboard from an editor being typed in, and never overwrites fields being edited; opening the Kimi or Telegram editor no longer reloads the dialog. Unsaved changes are judged per editor (no false "unsaved" prompts, no silently dropped edits), and Escape closes the editor of the section on screen. Backups, a recovery code and an update entry no longer carry over to another computer; backup errors toast only in Backups. Getting started ignores steps that cannot be done here (no HTTPS). The Telegram switch is not undone by polling; notification events can be set from any device; the "encryption components" state refreshes by itself.
- Desktop and iPad with a keyboard keep the typing focus when switching tabs (the iOS keyboard fix now applies to touch devices only). Option+K types "˚" on a Mac again (Cmd+K opens the switcher). New session on another computer never opens on the current one when the switch is refused. A diff comment always goes to the session whose history is open. Output search drops a late answer from the previous session. Large Markdown headings with long runs of spaces render at once; a 10 MB preview decodes without freezing; preview memory is freed when Files closes. The drop frame no longer blinks during a held drag and ignores pictures dragged from the page. A failed thumbnail is retried after a minute, per computer, and not after an offline moment. The message field stays correct when it is off screen or loses lines.

## 1.22.9 — 2026-10-07

- The message field no longer creeps while typing (seen in desktop Safari): its height now includes the border, so it never ends up 2 px short and scrolled, and it is re-measured only when a line is added or text is removed instead of collapsing on every key.

## 1.22.8 — 2026-10-07

- Computers: a machine found on Tailscale that is already connected shows "Connected" (or "Connected as …" when it was added under another name) with an Open button, instead of offering to connect it again. Machines are matched by address, not name.

## 1.22.7 — 2026-10-07

- Windows: the panel opens on the PC itself. Mirrored WSL networking does not let Windows reach a WSL server on the PC's own (Tailscale) address unless `[experimental] hostAddressLoopback=true` is set; the installer now adds it to `.wslconfig` (other settings kept, a backup saved) and restarts WSL once. A `localhostForwarding` line, which mirrored mode ignores and warns about, is commented out.
- Windows: WSL and Ubuntu output is shown in UTF-8 instead of garbled characters.
- Codex CLI installs without asking "Start Codex now?" (Linux, Windows/WSL, Docker and the in-panel installer), which stopped the Windows installation until a key was pressed.
- The installer no longer prints a connection error while the panel is still starting; it reports only if the panel never answers.

## 1.22.6 — 2026-10-07

- A connected computer without sessions shows a "New session" button in its sidebar section: it switches to that computer and opens the new-session dialog.

## 1.22.5 — 2026-10-07

- macOS installer installs only what is missing and never upgrades tools that are already there (tmux, gh, Python, Claude Code, Codex). On a Mac where Homebrew belongs to another account it no longer fails halfway with Homebrew's permission list: if nothing is missing it just continues, otherwise it names the owner, lists what to install and shows the two ways to fix it. Python 3.10+ is checked before use.

## 1.22.4 — 2026-10-07

- iPhone: switching to another app with the keyboard open no longer leaves an empty band where the keyboard was. The page drops focus when it goes to the background, measures the screen again a few times on return, and ignores a keyboard height iOS keeps reporting while nothing is focused.
- Images an agent names without a folder (Codex: "Viewed image shot.png") now show: a bare name is looked up in the session folder, a few levels deep, skipping links and dependency folders, newest match first. A picture that cannot be loaded is not retried on every screen refresh for five minutes, so its empty thumbnail no longer blinks.

## 1.22.3 — 2026-10-07

- Quota plan counts days of the limit window, not calendar days: a weekly limit is split into 7 equal days from its reset, so the plan steps by sevenths (86%, 71%, …). It used to aim at the browser's midnight, which gave values like 90% on the first day of a week that started in the morning. The explanation under the quotas says so.

## 1.22.2 — 2026-10-07

- Switching computers no longer moves the sidebar: each computer's last known address is cached in the browser and shown at once (a skeleton only the very first time), then refreshed in place.
- "Waiting for you" is an icon with a number at the right of the address line, in a row of fixed height.
- Sessions of other computers in the sidebar are grouped under their project headings, as on the selected one.

## 1.22.1 — 2026-10-07

- Sidebar stays still when switching computers: the address line keeps its place (dimmed until the new computer answers) instead of collapsing and reappearing.
- "Waiting for you" is a fixed icon with a count in the search row instead of a bar that appeared above the session list and pushed it down.
- Change history colours each commit row by its author (blue, orange, purple first, so the first few people never look alike); a person keeps their colour in this browser, also on the commit page.

## 1.22.0 — 2026-10-07

Settings redesigned after a five-way review (structure, copy, visual design, phone and accessibility).

- **Sections say what they hold:** Agents (Claude, Codex, Kimi with its key, Pi, GitHub), Notifications (devices and Telegram), Local models (LM Studio only), Computers (other Agent Decks first, then this computer's address), Backups, General (this browser, new sessions, version and updates). "Computer" now always means another Agent Deck; LM Studio is a "server". With other computers connected, the title names the one being configured.
- **One card pattern:** icon, title, a coloured status (works / needs a step / broken / off), address or version, one main action and a ⋯ menu for the rest. Editors open in place of the card they edit; removing something is always red, on the left, and asks first (LM Studio servers, connected computers, other devices' notifications).
- **Getting started:** a card with three steps (sign in to an agent, notifications on this device, backups) until they are done or hidden, and a dot on every section that needs attention.
- Signing in or installing an agent closes Settings so its session is visible. Escape first closes an open editor and asks before dropping a typed key or password.
- Clearer states and fixes: "Not signed in" instead of a second "Log in", "first token" instead of TTFT, no "No limits" label, an unreachable LM Studio says how to start its server, notifications that need HTTPS point to the public address, Telegram's update hint names the real place. Restore folds into one link while there is nothing to restore.
- Phone and iPad: buttons never break inside a word, the active section stays visible in the tab row (fades on both sides), a section opens at its top, the ports field takes commas, logins are not capitalised, keys and tokens are no longer offered as new passwords, touch iPads get 16 px fields and finger-sized controls; tab list semantics, labelled list buttons and status announcements for screen readers.
- About 135 strings per language that were still English in 14 locales are translated; the Spanish "complete installation" label no longer says "installation complete".
- **Sidebar:** computers keep one order whichever is selected; switching only moves the highlight instead of reshuffling the list.
- **Drop files onto the window** (desktop, iPad Split View) to attach them to the open session, including over the terminal; a frame shows where they will go or why they cannot.

## 1.21.0 — 2026-10-07

- **Uncommitted changes with comments for the agent:** Change history opens on a new Changes tab — what the agent changed since the last commit (staged, unstaged and new files git does not ignore), read-only. Tap a line, write a comment, and it is added to the session's message as `file:line`, the quoted line and your note; send it when ready.
- **Search in session output:** a search button in the session bar finds text in the whole terminal output including scrollback, newest first, with two lines of context and a copy button.
- **Quick switcher:** Alt+K (anywhere, also inside the terminal), Ctrl+K or ⌘K opens one field for the sessions of this and every connected computer and for common actions.
- **Project files:** Markdown opens rendered (switch to text to read or edit the source); PNG, JPEG, WebP, GIF and PDF up to 10 MB open as previews, checked by content, with Download and, for PDF, Open in a new tab.

## 1.20.0 — 2026-10-07

- **Feature groups on any model:** Change history lets you pick who groups the commits — a model from your LM Studio profiles (marked "local, free"; runs with reasoning off, so 80 commits take about a minute and a half on a 27B model), Kimi (with a saved key) or Claude Haiku. The choice is remembered per computer, and each result says which model made it. Codex is not offered because it can run commands.
- A feature group's combined diff is read in one git call instead of one per commit (40 commits: from seconds to a quarter of a second).
- Security: logging out ends every isolated terminal link issued before, not only the session cookie.
- "Update all" in Network checks GitHub for a newer release when you open it instead of using an answer up to an hour old.
- Agent cards: a signed-in agent shows one quiet "Update" button instead of a blue one plus a duplicate; Kimi without a key says "Add key".
- The quota line under the input labels the plan value ("plan 40%") so the two percentages are not confused.
- Project files: the path is clickable — each folder on the way from home is one tap.
- Empty states: Waiting for you explains what will appear there; an empty session list has a "New session" button.

## 1.19.0 — 2026-10-07

Design polish from a review on iPhone, iPhone Duo (folded and unfolded), iPad (portrait, landscape, Split View) and desktop.

- **Touch follows the screen, not the width:** iPad and an unfolded iPhone Duo keep the wide layout but now get finger-sized controls, iOS keyboard handling, the Screen view by default, a key row that never wraps, and no sticky hover highlights or ⌥ hints without a keyboard. Dialogs and the menu no longer open with a focus ring after a tap.
- **Short screens** (a folded iPhone Duo): with a question pending the 1/2/3 keys hide (the card answers), the quota line steps aside for the terminal, and the Waiting for you tab is just its icon and count on narrow phones.
- **600–760 px** (an unfolded iPhone Duo upright, half an iPad): dialogs and the ⋯ menu are centred cards instead of stretched edge to edge.
- **Large screens:** question options no longer stretch across the whole screen, Change history is wider with a fixed height, Project files keeps its height between folders, settings cards have a readable width, and the session list can be hidden with the new sidebar button (remembered).
- **Sessions waiting for an answer** are marked "waiting for an answer" in the sidebar, also for other computers; on desktop the digits 1–9 answer the visible question card unless you are typing.
- Dialogs: New session has the same header with ✕ as the others; going back in Change history points left; A− / A+ look like buttons; dialogs open with a subtle fade (off with reduced motion).
- ⋯ menu: everything about the terminal (show it, open in a new tab, new terminal here) is in one group.
- Copy and small fixes: one word "computer" in Network ("Name of this computer", "Other computers"); "Project folder" in New session; the skip-permissions flag no longer breaks mid-word; "Connect GitHub" is secondary to "Create"; quick keys have labels for screen readers; shortcuts show Alt+ outside Apple devices; commit messages read in the regular font; Project files creates a file from a small "+ File" button.

## 1.18.1 — 2026-10-06

Fixes from a review of today's changes.

- Security: Project files kept the panel's settings folder closed only by its literal path; with a symlinked `~/.config` (stow-style dotfiles) the panel password and keys were readable. Both the literal and the real location are now closed.
- Security: isolated terminal paths (the credential for that terminal) are masked in the panel log, and they now expire after 2 hours instead of 12 (each opening issues a new one).
- Security (installer as root): the update lock is opened read-only and never through a symlink, and the rollback snapshot is taken and restored as the panel user, so root never creates or writes files in the user's folders.
- Installer: the health check probes the address and port the panel really uses (its env); any failure after the code was copied, not only a failed health check, puts the previous panel files back; only a Tailscale address is looked up again when it left the machine (others stop with a clear message); the architecture check uses the system's packages, so a 32-bit Raspberry Pi OS on a 64-bit kernel is refused up front.
- Automatic updates: a download error no longer marks a release as failed on this computer; only a failed install does.
- Docker / SteamOS: forwarded client addresses are no longer trusted inside a container (all clients come from the gateway; set `AGENT_DECK_TRUSTED_PROXIES` for a real proxy), the generated password is no longer printed to the container log, and the container stops gracefully. macOS: a failed install unloads the new version before loading the restored one.
- Git: `Fetch from GitHub` keeps your own SSH setup (`core.sshCommand`); Haiku grouping runs without your hooks and settings and can no longer stay "running" after an unexpected answer; very large commits are read up to a size limit.
- Interface: Change history and Project files ignore answers that arrive for a branch, session or folder that is no longer shown, load "Show more" once, and show errors with **Retry** instead of "Loading…" forever; a saved new file appears in its folder; slow reads (GitHub repositories, git, files, other computers) get longer time limits and a clear "did not answer within N s" message; the terminal finishing loading no longer scrolls the Screen view; inputs are 16 px on every touch screen (iPad included); tabs are announced to screen readers.
- An upload that ends early is no longer forwarded to another computer as complete; file names that are too long give a clear error.

## 1.18.0 — 2026-10-06

- The session bar has icon buttons for Project files and Change history; switching between Screen and Terminal moved to the first item of the ⋯ menu ("Open the terminal" / "Show the screen").

## 1.17.0 — 2026-10-06

- Change history shows which branch it lists and lets you pick it: the checked-out one (a worktree usually has its own), the local default branch, or the remote one such as `origin/main`. A note says how many commits the branch is behind the remote, with a button to show the remote. **Fetch from GitHub** runs `git fetch --prune` (remote branches only, the working tree is untouched, never waits for a password). Feature groups follow the chosen branch.

## 1.16.3 — 2026-10-06

- Switching sessions no longer leaves the previous agent's screen up: a screen already seen appears at once, otherwise a skeleton with "Loading the session screen…" stays until the new one arrives. In Term mode a new terminal shows "Connecting to the terminal…" until it has loaded.

## 1.16.2 — 2026-10-06

- Project files: a file opens for reading — wrapped lines with numbers, selectable with a long press without the keyboard popping up or the layout jumping; Copy takes the selection or the whole file. Edit switches to the editor, which also wraps lines; a new file starts in it. A− / A+ share the remembered code size with Change history (the editor never goes below 16 px on phones, so iOS does not zoom).

## 1.16.1 — 2026-10-06

- Change history: diffs wrap long lines instead of running off the screen, all text files of a commit open expanded (binary files are marked "binary" instead of +0 −0), and A− / A+ change the code size, remembered in this browser.
- Fix: iOS enlarged some long lines on its own (text autosizing), so code rows came out in different sizes; the panel now keeps its font sizes as set.

## 1.16.0 — 2026-10-06

- **Change history** (⋯ menu): the commits of the session's repository with author, time and line counts; each commit opens with its full message and a per-file diff with line numbers (large files render when opened). Read-only git, no shell, size-limited patches; works for connected computers.
- **Feature groups:** Claude Haiku, run through the signed-in Claude Code CLI with no tools in an empty folder, groups the last 80 commits by feature from their subjects and file names only. Each group has a summary, its commits and a combined diff per file. The answer is checked against the real commits and cached until the next commit. New `GET /api/git/log|commit|groups|group_diff`, action `git_group`.

## 1.15.1 — 2026-10-06

- Fix: Project files did not scroll on phones; long folders were cut off. Dialog bodies can now always scroll.
- Notifications, Telegram messages and Waiting for you name a session by the title you gave it instead of its original name. Renaming does not re-send questions that were already announced.

## 1.15.0 — 2026-10-06

- **Project files** (⋯ menu): browse the session's folder and the rest of the home folder, open text files up to 1 MB such as `.env`, copy from them, paste a secret in and save, or create a new file. New files are `0600`, existing ones keep their mode, saves are atomic and refuse to overwrite a file that changed on disk after it was opened. The panel's settings folder (`~/.config/cc-panel`) and anything outside the home folder (including through symlinks) are not reachable. Works for connected computers through the gateway. New `GET /api/files`, `GET /api/file`, action `file_save`.

## 1.14.0 — 2026-10-06

- SteamOS (Steam Machine, Steam Deck): `install-steamos.sh` runs Agent Deck as a rootless Podman container built from the Docker image, started by a systemd user service; everything stays in the home folder and survives SteamOS updates, no sudo needed. Re-running the script updates it.
- In a container the update hint shows the command for that install (`docker compose up -d --build` or `install-steamos.sh`).

## 1.13.0 — 2026-10-06

- Debian 12+ and the 64-bit Raspberry Pi OS: the Linux installer no longer needs Ubuntu's `universe`, installs the static ttyd when the distribution has none, takes `gh` from GitHub's signed repository when missing, and stops with a clear message on Python older than 3.10 or 32-bit ARM.
- Docker: `docker compose up -d --build` runs Agent Deck in one container (tmux, ttyd and the panel as an unprivileged user, settings and agents in a volume, health check, log limits), for NAS boxes and distributions without the installer. The port is bound to localhost by default; the in-panel update button explains that a container is updated by rebuilding the image.
- Fix: the static ttyd build (used on Ubuntu 22.04 and now Debian) read the trailing `-t` of `tmux attach -t` as its own option and crashed; ttyd's options now end with `--` in the systemd unit, the macOS launch agent and the container.

## 1.12.0 — 2026-10-06

No breaking changes; the new isolation setting is off by default.

- Settings → Network → "Isolate terminals of other computers" (opt-in): a connected computer's terminal page is served under a signed path (bound to that computer, valid 12 h) with `Content-Security-Policy: sandbox`, so its scripts run in an opaque origin and cannot reach this panel, its cookies or other computers. Alt+1…9, copying the selection and the menu swipe do not work inside such terminals.
- Uploads to a connected computer stream through the gateway in 64 KB blocks instead of being held in memory; the remote login is refreshed first, and a rejected streamed upload is reported, never resent.
- `install.sh` and `deploy.sh` take the same lock as the in-panel updater and wait for a running update instead of copying files over it; installers no longer remove the previous `cryptography` copy while the old panel still runs (the new panel prunes it on start).
- Automatic updates check for releases without holding their lock, so Settings never waits on GitHub.
- macOS: if the new panel does not start, the installer restores the previous version and restarts it; when a Homebrew Python upgrade breaks the venv, the panel starts with Homebrew's current `python3` instead of restarting forever, and the next install rebuilds the venv.

## 1.11.3 — 2026-10-06

- `sudo ./update.sh` / `install.sh`: the running panel code is snapshotted before the update; if the new version does not answer `/login` within 20 s, the previous version is restored and restarted, and the installer exits with the logs command. Previously the new files stayed and the panel restarted forever.
- A changed Tailscale address (after a re-login) no longer locks you out: the panel re-resolves a stale 100.x `BIND_HOST` through `tailscale ip -4` when it starts, and the installer replaces a remembered address that is no longer on this machine in `install.conf` and the panel `env`. Only Tailscale addresses are re-resolved; an explicit `BIND_HOST` that is not local stops the installer with a clear message.

## 1.11.2 — 2026-10-06

- Fix: Codex limits showed "name 'json' is not defined" since 1.11.0; the moved limit parser now has unit tests for Claude, Codex and Kimi.
- Limits and other cached lookups are fetched once per key even when several tabs ask at the same moment, so the rate-limited Claude usage endpoint is not hit in parallel.
- An unexpected reset-time format loses only the reset time instead of the whole quota card.
- A thumbnail pruned by a concurrent request is rebuilt instead of failing; restoring a backup from a computer that sends no file reports that clearly.
- Streamed uploads keep the connection open for the next file; the gateway accepts `Content-Type` in any letter case like the local panel.
- Phones: a request that iOS parks while the app is in the background no longer blocks every later refresh (session list, questions, inbox and the connection status stayed stuck on "Connecting…"); reads now give up after 25 s and retry. Mutations keep waiting for a definite answer.
- Automatic updates no longer retry a release that already failed on this computer (each attempt restarted the panel every 15 minutes); a newer release or a manual update still installs.
- A second finger during the menu swipe no longer leaves the menu half open; Waiting for you cards start clean for a new question in the same session; keyboard focus stays on a computer header after expanding it; error messages are announced immediately by screen readers.

## 1.11.1 — 2026-10-05

- Phones: a swipe from the left edge opens the session menu and follows the finger, also over the terminal in Term mode; a swipe left closes it. Short pulls snap back; vertical scrolling is unaffected.

## 1.11.0 — 2026-10-05

No breaking changes: configuration, API and installers are unchanged.

- Notifications that cannot be sent yet (encryption components still loading) wait up to 10 minutes instead of being dropped; one failing notification no longer drops the others in the same check.
- Typed custom answers are kept per question across reloads, language switches, logout and computer switches, in the question card and in Waiting for you; a question that updates while you type no longer clears the text.
- Accessibility: the ⋯ menu moves keyboard focus into its items and back to its button; the image viewer keeps focus inside until closed and returns it; the sidebar list is replaced only when it changes, so focus, tooltips and the screen-reader position survive refreshes; the message field has a label.
- Sidebar: agents without quota data no longer show a row of dashes (the reason stays in the explanation); healthy quotas are no longer green, only ones that need attention are coloured; with computers connected the host name is not repeated under the selector.
- Translations: all 16 languages use their word for "computer" for connected machines.
- Code structure: connected-computer polling moved to `integrations/gateway.py` (one `get_json` for remote answers, removed computers are forgotten at once), limit parsing to `integrations/usage.py`, the Screen view renderer to `frontend/screen.js`; inline CSS colours became tokens with identical values.
- README screenshots refreshed.

## 1.10.0 — 2026-10-05

No breaking changes: configuration, API and installers are unchanged.

- Backups: a stored copy must decrypt with the group's key and carry a plausible time, so a copy from outside the group or a corrupted one never takes a place in the store. A connected computer may fill only its own folder (the first connection that sent a computer's backups owns it; a removed and re-added connection keeps working). Old copies are pruned by time as a number, and one failing copy no longer stops the replication cycle. The backup list reads only file headers.
- Screenshot thumbnails: the file content is checked before ImageMagick or `sips` sees it, and ImageMagick gets an explicit format, so a file named `.png` that is really SVG/PostScript is never converted. Thumbnails unused for 7 days are deleted.
- Telegram: answering a question on a connected computer no longer blocks the integration settings and status while the answer is delivered (the database claim still prevents a second answer).
- Encryption components: after an update that pins a new `cryptography` and before it downloads (or while offline), the previously installed copy keeps backups and notifications working.
- Updates: every `integrations/*.py` module of a release must import before the running panel is stopped; a broken release is rejected and the current version keeps running.
- Notifications: connected computers' session lists are fetched in parallel; a malformed or unreachable computer no longer stops notifications for the others, and its sessions do not look finished after a blip.
- Partial uploads left by a restart are removed after an hour; a missing session transcript is searched for at most every 30 s instead of on every scan.
- Interface: one word for every connected machine — "computer"; a route an older Agent Deck lacks shows "This feature is unavailable: update Agent Deck on this computer" instead of "Not Found"; on phones, messages over full-screen dialogs appear at the bottom; "Check for updates" (or the update itself) is the primary button in Settings → App; count badges have higher contrast; reduced motion stops all animations; inputs show a focus ring; the custom-answer option uses the pencil icon; the connect-computer button no longer looks like "New session"; the login prompt after an expired session is no longer replaced by another message; logout while offline reports it; all restore warnings are shown together.

## 1.9.2 — 2026-10-05

- Fix: a message with attached images could stay in the agent's input without being sent. Enter is now sent once the agent has finished attaching the files (the screen stops changing, up to 4 s; 1 s for plain text) instead of after a fixed 0.2 s.
- Fix: uploading files to a connected computer through the gateway failed with 403 since 1.9.0; the gateway now relays `POST /api/upload_raw`.
- Fix: switching computers while a request was in flight could show other computers as unavailable, let "Update all" report success too early and re-enable an inbox answer that had already been sent. Gateway requests are no longer discarded on a switch.
- A connected computer that is briefly unreachable keeps its last questions for up to 5 minutes, so Telegram no longer retires and re-sends them and notifications do not fire twice. Connected computers are asked in parallel, and readers no longer wait for a slow one.
- Phones: the custom-answer field no longer grabs focus (and the keyboard) on every refresh, opens the keyboard on tap and no longer zooms the page.
- Selecting text in the Screen view is no longer cleared by refreshes; the image viewer closes on a computer switch; status dots of other computers' quick tabs update; LM Studio is polled only when a profile is configured.

## 1.9.1 — 2026-10-05

- Fix: "undefined is not an object (evaluating 's of list')" after returning to the app. A response that is not the expected JSON (proxy page, restart) is treated as a connection problem instead of breaking the session list.
- Connection status: returning to the app shows "Connecting…" when it takes a moment, "No connection to the panel · retrying" while offline and "Connection restored" afterwards; network failures no longer appear as red error toasts.

## 1.9.0 — 2026-10-05

- **Waiting for you:** one list (sidebar button, first quick tab on phones) with every agent question and finished session on all connected computers; questions are answered in place. New `GET /api/inbox`.
- **Custom text answers:** *Other* / *Type something* options open a text field in the question card and the inbox; the panel moves to that option and types the answer exactly (bracketed paste). `POST /api/answer` accepts `text`; connected computers receive it through the gateway. Telegram: reply to a question message to send a custom answer (owner and chat checked, answered once, never replayed).
- **Update all computers:** Settings → Network shows every computer's version and updates all connected computers through the gateway, then the gateway; the sidebar marks outdated computers with an arrow.
- One shared question scan every 2 s now serves Telegram, notifications and the inbox (previously each scanned tmux on its own).
- Quick tabs on phones include sessions of connected computers.
- Large uploads stream as raw bodies (`POST /api/upload_raw`) with progress instead of base64 JSON; older connected computers fall back automatically.
- Screenshot thumbnails are scaled to 480 px with `sips` (macOS) or ImageMagick when available and cached until the file changes.
- Backups on macOS read the Claude login from the Keychain and restore it there (through `security -i`, never in process arguments); restore shows a warning when that fails.

## 1.8.2 — 2026-10-05

- Fix: tapping a notification opens its session reliably on iPhone. The page checks for the tapped target several times during 3 seconds after it becomes visible (the worker may store it later than iOS shows the app); if the page still has not taken it after 1.5 seconds, the service worker navigates the window to the session's address, and the panel now follows `#session` changes in the address.

## 1.8.1 — 2026-10-05

- Documentation: fresh screenshots for the README, including one-tap answers, screenshots from agents, notifications, sessions of connected computers and backups.

## 1.8.0 — 2026-10-05

- Windows 11 support through WSL2: `install-windows.ps1` (PowerShell as administrator, `irm … | iex`) installs WSL, Tailscale and Ubuntu 24.04, enables mirrored networking (keeping other `.wslconfig` settings, with a backup), runs the regular Linux installer bound to the Windows Tailscale address, opens the panel port for the Tailscale range only, adds a Start menu shortcut and keeps WSL running while signed in. Rerunning updates.
- Notifications: the title is the session name; the agent, its status and the computer move to the body with the question, so nothing is cut off.
- Fix: tapping a notification now opens its session, including on iPhone where a resumed Home Screen app missed the worker message. The tapped target is kept in Cache Storage and opened on start, resume or focus (ignored after 2 minutes); sessions on other computers switch to that computer.

## 1.7.0 — 2026-10-05

- Screenshots in agent output: image paths (absolute, `~/`, relative to the session, including paths the agent wrapped across lines) become links with thumbnails in the Screen view and open in a full-screen viewer with swipe/arrow navigation and "Open original". Works for sessions on connected Agent Decks.
- New `GET /api/image?name=&path=`: serves only paths visible in the session's recent output, only PNG/JPEG/WebP/GIF verified by content, up to 25 MB, with `nosniff` and a sandbox CSP. The gateway relays images only from this endpoint.

## 1.6.0 — 2026-10-05

- **New runtime dependency:** `cryptography`, pinned per platform and Python version (URL + SHA-256 in `integrations/dependency_lock.py`). The installer or the running panel downloads the wheels into `~/.local/share/agent-deck/python/` without pip, virtualenv or root; offline panels keep working and retry every 10 minutes. Intel Macs use cryptography 48.0.1, the last release with Intel macOS wheels.
- Notifications (Web Push) on iPhone (Home Screen app, iOS 16.4+), Android and desktop browsers: an agent asked a question or finished work, on any connected Agent Deck; tapping opens that session on the right computer. Requires the panel over HTTPS. Settings → Connections → Notifications; test message, per-event switches, per-device removal. New API: `GET /api/push`, `POST /api/push_subscribe|push_unsubscribe|push_test|push_events`, public `/sw.js`.
- Backups are now encrypted with AES-256-GCM; backups made by 1.5.0 remain restorable.
- Sessions on other computers show the "done" dot; the menu badge, tab title and the Home Screen icon badge count them.
- Telegram warns when a connected Agent Deck polls the same bot (questions would arrive twice).
- Help: install, update and stop commands are split per platform, one command per block.

## 1.5.0 — 2026-10-05

- Backups of Agent Deck settings, integration keys and agent logins (Codex, Claude on Linux, GitHub CLI) under Settings → Backups: a one-time recovery code, daily and on-demand backups, the last 14 copies per computer.
- The gateway shares the key with connected Agent Decks, collects their backups and stores every copy on every other computer; computers with another key or an older release are reported, never overwritten.
- Restore from this computer, a connected Agent Deck or a downloaded `.adbk` file, onto this computer or (from the gateway) a connected one; the replaced state is backed up first and the panel restarts.
- New files in `~/.config/cc-panel/`: `backup-key`, `instance-id` and `backups/` (all private). New API: `GET /api/backups`, `GET /api/backup_blob`, `POST /api/backup_setup|backup_now|backup_run|backup_store|backup_restore|backup_restore_remote`.

## 1.4.1 — 2026-10-05

- Switching to another Agent Deck happens in place without a page reload: the sidebar and title show the target's known sessions immediately, drafts and attachments stay with their computer, and responses still in flight for the previous computer are discarded.
- A computer without its own saved view keeps the current Screen/Term choice after a switch.

## 1.4.0 — 2026-10-05

- One Telegram bot for several computers: the gateway delivers questions from connected Agent Deck instances (new `GET /api/questions`), labels them with the computer name and relays answers through the authenticated gateway. Unconfirmed remote answers are marked uncertain and never resent. The "already used by another receiver" error now explains this setup.
- Question scans no longer hold the Telegram lock, so a slow computer does not delay button taps.
- The sidebar lists sessions of every connected Agent Deck in collapsible sections (unavailable computers are marked); tapping one switches to that computer and opens the session.
- Wider quota columns so "Remaining" and "Plan" no longer overlap on phones.

## 1.3.0 — 2026-10-05

- Answer agent questions with one tap: the question and its options appear above the message field (`GET /api/question`, `POST /api/answer`); free-text options stay on the key row.
- Phone landscape keeps the phone layout and safe-area insets; the keyboard hides quick tabs and the status line, the header compacts, and controls are at least 44 px.
- Quick tabs end with "+ New session"; long-press a tab for its actions. "Jump to latest" appears when the output is scrolled up. File uploads show progress.
- Desktop header: title, Screen/Term switch, link and one "⋯" menu; the mobile action sheet is grouped with "Close session" last.
- Styled confirmation dialog replaces browser `confirm()`; toasts appear at the top, are announced to screen readers and can be dismissed.
- New session: one-row agent picker, Git URL/worktree under "Git and worktree", branch only with worktree.
- Settings: Kimi and Telegram editors open in place, new Network section, language applies on change, optional message autocorrect (off by default).
- Text contrast meets WCAG AA, minimum text size 11 px, SVG icons instead of emoji, session state shown as text and keyboard-focusable session rows; the sidebar monitor only re-renders on change.
- Login page uses the same iOS status-bar style as the app.

## 1.2.4 — 2026-10-05

- Fix Claude quotas showing "—" after a panel update: the last successful Claude/Codex usage is kept in `~/.config/cc-panel/usage-cache.json` (0600) and served after restarts instead of a fresh request.
- Query the Claude usage endpoint at most every 10 minutes; after HTTP 429 wait at least 30 minutes or the server's `Retry-After` (up to 6 hours).
- "Reconnect terminal" has the same height as the other terminal keys and no longer wraps.

## 1.2.3 — 2026-10-05

- Show the running agent and model, remaining quota, today's plan and reset time under the message field for Claude, Codex and Kimi sessions; the model follows `/model` switches from the conversation transcript.
- Mobile key row fills the screen width and moves keys that do not fit behind "…" instead of always hiding all secondary keys.

## 1.2.2 — 2026-10-05

- Claude Code on LM Studio and Kimi starts with a compact tool set instead of ~30k tokens of Anthropic-only tool schemas per request; questions and plan mode keep working.
- Local sessions auto-compact at the context length LM Studio loaded for the model (last profile check as fallback); Claude through Kimi uses the model's real window instead of an assumed 200k.
- Tool search stays off for third-party endpoints even when the user's Claude settings enable it.

## 1.2.1 — 2026-10-05

- Fix automatic-update switch sizing: full-width field styles exclude checkboxes and radios; toggle labels retain readable width.

## 1.2.0 — 2026-10-05

- Enable automatic stable-release updates for installed Linux/macOS panels with a settings toggle, 30-minute checks, single-flight installation and rollback.
- Add an explicit update check that bypasses the release cache; show check failures instead of silently hiding available updates.
- Wait for active local model requests before update installation.
- Restart agents in an interactive shell so tmux reports the foreground Claude/Pi process correctly and local sessions accept screen messages after restart.

## 1.1.4 — 2026-10-05

- Open links to the current panel through the browser origin instead of its internal address; panel login links reuse the existing authenticated interface.

- Show the shared message composer and attachments in live terminal mode without losing drafts while switching views.
- Add a mobile-friendly terminal reconnect button that reconnects ttyd without restarting the session.
- Fix closed-session draft action layout and clipboard fallback inside modal dialogs; show an empty-list state.

## 1.1.3 — 2026-10-05

- Security: proxied connected-deck `/api/*` responses must be JSON; all responses send `X-Content-Type-Options: nosniff`; requests with `Transfer-Encoding`, invalid `Content-Length` or unread bodies close the connection instead of being parsed as a second request.
- Connected decks: http:// URLs only (Tailscale already encrypts; https never worked), one login per deck under parallel requests, no HTTP error written into an upgraded WebSocket. A broken `decks.json` disables connections instead of stopping the panel.
- Session titles set by rename are shown again; a malformed foreign cookie no longer causes a login loop; symlinked upload folders are rejected.
- Telegram: a failing update no longer blocks polling; an identical question that returns after being answered is sent again; a corrupt `telegram.json` can be reset from the UI.
- Corrupt project/network settings fall back to defaults instead of crash-looping the panel; the model relay picks a new port if the saved one is busy; hook registration keeps symlinked `settings.json` and its mode.
- Updater: rollback always restores files and restarts the panel, `VERSION` is replaced last, leftover `.update-*` folders are removed.
- Installer: Tailscale auth key is no longer passed on the command line; `get.sh` cannot run a partial download; options are saved before installation starts; a foreign group owning the default GID is not adopted; re-running the installer refuses to downgrade a newer self-updated panel unless `FORCE_DOWNGRADE=1`; `deploy.sh` backs up `~/.tmux.conf`.
- UI: drafts survive logout and browser reloads; ⌥+digit keeps typing brackets on non-US Mac layouts; hidden tabs stop polling; open model details and running benchmarks are no longer reset by refreshes; a new session is selected reliably; malformed URL hashes or blocked storage no longer break the app.

## 1.1.2 — 2026-10-05

- Show the shared session key toolbar in live terminal mode, preserve terminal focus on button presses, and retain mobile expanded-key controls.

## 1.1.1 — 2026-10-05

- Preserve project groups for existing sessions in ~/projects while using ~/dev as the new default, including worktrees.

- Fetch current LM Studio model catalogs when opening settings or creating sessions, refresh visible model settings every 30 seconds, and provide a manual refresh button.

- Group remote connection actions into styled buttons with mobile spacing.
- Separate discovery names, addresses and connect buttons; match the port field to the dark settings theme.

## 1.1.0 — 2026-10-05

- Connect other Agent Deck instances by Tailscale URL and their own login/password;
  discover online instances on known tailnet peers and switch from the sidebar.
- Proxy remote API operations, file uploads and live terminal WebSockets through
  the gateway, without requiring browser access to the remote tailnet address.
- Keep per-instance sessions, drafts, attachments and display preferences separate;
  retain remote credentials only in private server-side storage.
- Add gateway name, public address and effective listening-address settings.
- Default new installs to `~/dev`; detect an existing `~/dev` for older default
  `~/projects` settings while retaining explicitly saved custom directories.
- Add Python/Jest unit coverage for gateway authorization, remote authentication,
  terminal routing, tailnet-only discovery and cross-instance draft isolation.

## 1.0.7 — 2026-10-05

- Automatically bind the macOS panel to its own connected Tailscale IPv4 address,
  including when reinstalling an older localhost-only installation.
- Detect both command-line and application-bundled Tailscale clients, fall back to
  localhost when unavailable, and preserve explicit bind addresses and credentials.
- Add a saved `--projects-dir` installation option, forwarded by the bootstrap,
  so directories such as `~/dev` can be selected without editing configuration.
- Change the project directory from Application settings, with immediate use for new
  sessions and persistence across panel restarts and macOS reinstalls.
- Keep mobile connection-name fields at a readable size and constrain settings
  to the visible keyboard viewport. Add numeric suffixes to duplicate connection
  and session names, and rename session labels without interrupting conversations.
- Replace browser end-to-end and installation smoke jobs with Python unit tests
  and Jest frontend unit tests.
- Rerun the macOS installer to apply this network setting; panel-only updates do
  not rewrite launchd configuration.

## 1.0.6 — 2026-10-04

- Restart agents in a fresh tmux pane so terminal mouse reports and queued input
  cannot corrupt the launch command, including Codex's `--no-alt-screen` flag.
- Unify interface icon sizes and use SVG marks for session and settings controls.
- Separate panel HTML, CSS and JavaScript sources and build the compatible single-file
  release bundle; verify generated output in CI.

## 1.0.5 — 2026-10-04

- Add Pi coding harness with local LM Studio models, isolated configuration and exact conversation restoration.
- Show compact quota remaining and end-of-day plan, with monthly Kimi calculation and pacing colours.
- Show local generation activity and speed beside the composer; shorten model names and improve provider icons.
- Prevent input into a stopped local agent and preserve drafts when refreshing the interface.
- Fix application settings layout, update status and refresh controls; use a readable 22 px settings icon.

## 1.0.4 — 2026-10-04

- Show live local-model request activity: first-token waiting time, reasoning,
  tool-call generation, streamed fragment counts and available token statistics.
  Retain measurements of the last completed response while a new request runs.
- Read relay measurements across panel processes and expire stale activity without
  storing conversation text or treating stream fragments as tokens.
- Label local sessions with their model and computer instead of Claude, use a
  monitor icon, and enlarge session and quota-chip provider marks.
- Add regressions for stream phases, cross-process metrics and local session identity.

## 1.0.3 — 2026-10-03

- Identify Claude sessions backed by local models in the sidebar, header and
  message status, including the connection name in the sidebar. Translate the
  local-model label into all supported locales.
- Allow up to ten minutes between upstream events for local inference rather
  than truncating streams after two minutes. Report interrupted SSE streams
  explicitly instead of silently closing them.
- Add mobile identity and stalled-stream regression coverage.

## 1.0.2 — 2026-10-03

- Fix LM Studio 500 errors with strict model templates when Claude Code sends
  mid-conversation system messages. Preserve their instructions in the initial
  system prompt while keeping ordinary messages and tool calls unchanged.
- Add regression coverage and verify the failing request against a real local model.

## 1.0.1 — 2026-10-03

- Redesign the drawer usage monitor with aligned headings, compact metrics and
  expandable long model names instead of multi-line blocks.
- Unify modal spacing, controls and card actions; use a sidebar for desktop settings
  and a compact navigation strip on phones.
- Keep mobile modal headers fixed while content scrolls, and correct inherited
  dialog dimensions on inline integration forms.
- Refresh public demo screenshots and verify narrow-phone layouts across locales.

## 1.0.0 — 2026-10-03

- Unify desktop and mobile settings into Agents, Models, Connections and Application.
  Move setup/key forms out of the sidebar; keep subscription quota monitoring there.
- Select the coding runtime and model source separately. Keep existing Claude/Kimi
  sessions compatible and pin each new source/model across restarts and recovery.
- Add LM Studio profiles, manual URL/key configuration, custom ports and cancellable
  discovery restricted to known Tailscale peers. Check models and tool support explicitly.
- Measure real local-session speed and TTFT through an authenticated loopback relay;
  store native synthetic benchmarks separately. Do not store relay conversation text
  or invent subscription quotas/hardware metrics for local models.
- Keep model keys out of browser responses and launch commands; protect private files,
  verify the relay before sending its token and prevent accidental provider fallback.
- Translate new controls in all 16 locales and update public demo screenshots/docs.

## 0.9.2 — 2026-10-03

- Start and resume Codex with `--no-alt-screen` so new terminal output enters tmux
  scrollback instead of being lost when the alternate screen redraws. Running agents
  are not restarted; the change takes effect on their next normal start/resume.
- Expand screen capture from 200 to 2000 lines. This does not recover terminal text
  already discarded; older conversations remain in agent transcripts.

## 0.9.1 — 2026-10-03

- Move sign out from the sidebar footer into a separate account section in Settings
  to avoid accidental taps beside the settings button on phones.

## 0.9.0 — 2026-10-03

- Add complete interface catalogs for Spanish, Brazilian Portuguese, German, French,
  Simplified Chinese, Japanese, Korean, Indonesian, Turkish, Italian, Polish,
  Ukrainian, Hindi and Traditional Chinese — 16 languages including English/Russian.
- Translate interface controls, login, errors, usage hints, Telegram confirmations
  and attachment notices; preserve terminal output and user messages.
- Discover every language automatically in Settings and support `PANEL_LANGUAGE`
  during installation. Keep existing browser/server preferences.
- Validate complete catalogs, placeholders, CLI flags and concatenation whitespace;
  exercise all new languages at 320 px in Chromium and mobile WebKit.

## 0.8.0 — 2026-10-03

- Add English and Russian interface catalogs, browser-specific language selection in Settings,
  localized login/errors/usage/Telegram acknowledgments and language-aware dates.
- Default fresh installations to English; allow `PANEL_LANGUAGE=ru` at installation.
  Support additional JSON catalogs with English fallback and validated placeholders.
- Preserve unsent drafts, attachments, active session and view when switching languages.
  Package locales for Linux, macOS and safe in-panel updates.
- Recognize Codex's queued follow-up input form and its `enter submit` footer,
  fixing Telegram answers that previously failed to open the question in Codex CLI 0.160.
- Preserve Telegram answer buttons when opening a pending question temporarily fails;
  never navigate blindly between unrelated forms or retry uncertain terminal input.
- Polish Telegram setup with a compact card, connection indicator, delivery switch,
  collapsed token controls and a compact mobile dialog.
- Document one-time administrator pairing, private JSON/SQLite storage and the verified
  Telegram-to-Codex reply flow. Add native-form and retry regression coverage.
- Refresh desktop/mobile screenshots and repository documentation for macOS, Kimi,
  Telegram replies, file attachments and host resource indicators.

## 0.7.0 — 2026-10-03

- Add an Integrations section with Telegram bot configuration, expiring private-chat
  pairing, delivery pause and token removal. Keep tokens private on the server.
- Forward pending structured Codex and Claude questions, plus recognized active
  terminal questions, with answer buttons. Validate the owner, message, session,
  pane, conversation and current question before selecting and confirming an answer.
- Persist delivery and answer claims in a private SQLite outbox; prevent repeated
  terminal input and remove stale buttons. Do not replay uncertain answers after crashes.
- Separate agent adapters, durable state and Telegram transport from panel HTTP/UI.
  Install the integration package on Linux and Mac and support package repair after
  updates made by legacy core-only updaters.
- Verify real tmux answer delivery, authorization, stale/repeated callbacks,
  restart recovery and mobile Chromium/WebKit setup.

## 0.6.0 — 2026-10-03

- Keep Codex question navigation, arrow keys and answer confirmation visible on phones;
  put secondary keys in an expandable row and make the hide-keyboard button compact.
- Install on macOS with one Terminal command, without sudo: Homebrew dependencies,
  Claude/Codex, private local panel, browser launch and LaunchAgent autostart.
- Keep a separate Agent Deck tmux server on Mac; preserve user tmux configuration,
  existing hooks, credentials, panel settings and sessions across reinstalls.
- Support macOS CPU/RAM metrics, process ancestry hooks, Homebrew agent discovery,
  Claude Keychain credentials and launchd-based panel updates.
- Fix Kimi five-hour quota reporting when legacy usage says zero but authoritative
  counters report exhaustion; show the actual used/limit and reset time.
- Handle tmux 3.7 control-byte sanitization while retaining older tmux compatibility.
- Add macOS integration coverage for installation, login, terminal WebSockets,
  shell input, metrics, detached updates and repeated installation.

## 0.5.1 — 2026-10-03

- Keep the composer hint and server metrics on one line on screens as narrow as 320 px.
- Shorten keyboard hints and show CPU/RAM icons with percentages; retain used/total RAM
  in the tooltip and accessible description.
- Verify compact layouts and keyboard hints in Chromium and mobile WebKit.

## 0.5.0 — 2026-10-03

- Show server CPU utilization and used/total RAM on the right of the composer status bar,
  refreshing every five seconds and wrapping cleanly on narrow screens.
- Fix live terminal connections through Traefik: recognize `X-Forwarded-Proto: wss` as
  secure when checking the HTTPS Origin, preventing erroneous WebSocket 403 responses.
  Forwarded headers remain restricted to trusted proxies and foreign origins are rejected.
- Add CPU/RAM calculation, unavailable-metrics, mobile/desktop layout, and secure
  WebSocket proxy regression coverage.

## 0.4.1 — 2026-10-03

- Fix the live terminal for browsers that omit the Origin header on same-origin WebSocket
  handshakes (Safari): the panel rejected them with 403, showing ttyd's "press Enter to
  reconnect". Foreign origins are still rejected, and ttyd's own -O re-checks origins.
- Clarify the desktop toolbar: the view toggle is now "Живой терминал / Экран", and the
  shell-session button reads "Новый терминал" instead of two near-identical "Терминал" labels.

## 0.4.0 — 2026-10-03

- Configure a shared Kimi Code API key and model in the sidebar; detect existing cc-kimi keys.
- Launch Claude Code through Kimi or the native Kimi Code CLI, install/update Kimi from the UI.
- Restore the exact native Kimi conversation with SessionStart hooks and keep credentials
  out of API responses, browser storage and tmux command history.
- Show actual Kimi monthly total/coding quotas, five-hour windows and reset times; only
  show legacy weekly limits when the account returns them.
- Compact quota cards with icon controls and expandable details; show Kimi CLI version
  and saved key status. Keep composer progress/success neutral and real errors red.
- Add backend credential/launch and mobile Chromium/WebKit regression coverage.

## 0.3.0 — 2026-10-03

- Attach arbitrary files, including ZIP archives, documents and text, up to 200 MB each.
  Keep native image attachments and pass other files to Claude/Codex as local paths.
- Run seven-day upload cleanup every minute and remind agents to save needed files in the project.
- Regression coverage for binary/empty files, safe filenames, limits, mixed attachments and refresh.

## 0.2.0 — 2026-10-02

- One-click panel updates from the latest stable GitHub release, without root, with progress,
  retry and rollback on failed startup. Running tmux sessions and ttyd stay running.
- Backend and Chromium/WebKit regression tests with GitHub Actions.
- Review fixes: protected root installer checkout and unprivileged user file writes; same-origin
  JSON mutations and WebSocket checks; bounded, synchronized login throttling and JSON errors.
- Literal tmux input through buffers, exact terminal targets and conversation-specific Claude/Codex
  resume IDs. Nested agent hooks no longer replace the primary conversation ID.
- Safe session fallback, recovery of closed-session drafts, and preservation of text and attachments
  across login expiry. Polling captures only the active session and pauses in hidden tabs.
- Upload cleanup, complete colored wrapped links, correct keyboard hints and stable pinch zoom.

## 0.1.0 — 2026-10-02

First public release.

- iTerm2-style web UI for tmux sessions: vertical tabs grouped by project, live terminals (ttyd),
  status and "finished" indicators, hotkeys.
- Session types: Claude Code, Codex CLI, plain terminal; "terminal here"; restart keeping the
  conversation or fresh; git worktree per session; GitHub repo picker (device login via `gh`).
- One-click install / update / login for Claude Code and Codex (official installers).
- Weekly subscription limits for Claude and Codex with pace (norm marker, surplus/overspend, forecast).
- Sessions persisted and restored after a reboot or tmux crash.
- Phone: home-screen app, session screen with ANSI colors, message box, quick keys, image attachments.
- Login form with signed cookie; rootless Docker and resource limits for the panel user.
- `install.sh` for a clean Ubuntu 22.04/24.04 (Tailscale, Docker, agents); `deploy.sh` without root;
  optional public HTTPS via Dokploy's Traefik or Caddy with automatic Let's Encrypt.
- Versioning: `panel/VERSION`, update notice in the panel, `update.sh`, `release.sh`.
