# Managed local models

On Windows 11 x64, install DeckAway from Windows PowerShell and open
**Settings → Local models**. DeckAway, the inference server, Claude Code and
Pi run on Windows. Managed inference needs PowerShell 5.1, an NVIDIA driver
compatible with the bundled CUDA 13.5 runtime, and an RTX 3090, 4090 or 5090
with at least 24 GB VRAM. Check VRAM fit on your hardware, especially when
another program uses GPU memory.

On a Windows 11 RTX 3090, DeckAway installed both Qwen3.8 27B recipes,
official and Heretic, at a 131,072-token context setting. Both passed text and
structured tool calls through the authenticated relay. The test also switched
from Heretic to official, rolled back to Heretic and stopped the managed
server. Claude Code completed a local request against Heretic. Live Pi tests
and physical verification on RTX 4090 and 5090 remain pending.

1. Let DeckAway scan for GPUs, model caches and existing local model
   servers. To look in another Windows directory, enter an absolute path
   such as `D:\models` and choose **Scan GPUs and caches**.
2. Select the Qwen3.8 27B recipe and GPU. A cached file of the right size is
   offered when one is found. DeckAway checks its full SHA-256 before
   using it. You can choose the download instead. Allow disk space for a
   private copy of the model (about 16 GiB), the runtime, and the previous
   installation if you keep one for rollback.
3. Start the installation. DeckAway checks the pinned model and runtime
   artifacts, then verifies a live message and tool call. Leave **Install
   Claude Code and Pi if missing** checked to launch their Windows
   installers. Pi requires Node.js with npm. Open the installer terminals
   from this settings card to see progress.
4. Once the model is running, open **New session**, pick Claude or Pi, and
   select the installed model in **Model source**. These sessions use
   the local model without a Claude subscription sign-in.

To reuse a server already running on the computer, choose **Use server** in
the scan results and save its connection. Supply its API key if required,
then run the tool test on the saved profile. DeckAway leaves that server
under its existing management.

Each session keeps its original profile, model and conversation. Close
sessions using the managed model before stopping it or switching releases.
**Roll back model** returns to the previous verified release when one is
available. Start and stop persist across panel restarts. Windows weights and
runtime files live under `%LOCALAPPDATA%\DeckAway\inference`. The inference
server and DeckAway's authenticated relay listen on loopback.

The installed-model list shows which copy is active and which is available
for rollback. To free disk space, select **Remove** on an inactive copy.
Removing the rollback copy requires confirming that rollback to that
installation will be lost. Close sessions using the copy before removing it.
The action removes the private installed copy and its associated profile.

To remove a saved LM Studio connection, choose **Remove** on its profile.
To remove a paired model source, choose **Disconnect model**. These actions
remove the saved connection from the available sources.

## Use a model from another computer

For example, to run Claude Code or Pi on a Mac with inference on RED:

1. Update DeckAway on both computers. Start a managed model on RED, then add
   RED under **Settings → Computers** on the Mac.
2. With the Mac selected, open **Settings → Local models**. Under **Models
   on connected computers**, choose **Use model** beside RED's running model.
3. Open a new Claude Code or Pi session on the Mac and select the source
   labelled with the model and RED's name.

DeckAway sends model requests through the paired panel connection. The model
server remains on RED's loopback interface. A saved LM Studio profile remains
a separate source, and sessions already using it keep their original binding.

## Hand off work from an existing agent session

In a Claude Code, Codex or Antigravity session, start your message with
`$deck-local` and describe the work you want to hand to a local model. For
example, send `$deck-local Find which test covers decoding the installer archive.`
The current agent reads the bundled skill, chooses a ready managed model
from this computer or a paired DeckAway, and checks the worker's result.

The worker uses the available Pi or Claude Code harness on the session's
computer. It runs in the current project with a bounded lease and returns
its result to the same conversation. On Windows the skill uses Windows
PowerShell. Paired models can be selected directly by the worker.

## Web search

The web-search card can connect to an existing local SearXNG service that supports
JSON search or install a managed SearXNG container on a local Docker Engine.
On Windows, DeckAway offers Docker Desktop with the Hyper-V backend when
the computer supports it. This setup uses Linux containers through Docker Desktop.
SearXNG sends queries to its configured search engines. Claude Code and Pi
load DeckAway's search tool the next time their local session starts.

## Other platforms

Linux x86-64 has a separate managed runtime for the same supported NVIDIA cards.
It uses CUDA 12.8 and Ubuntu 24.04 runtime libraries, including GNU OpenMP
(`libgomp1` on Debian and Ubuntu). Legacy WSL panel installations use native
Windows inference and agents. Mirrored localhost access is required between
the panel and these Windows processes. Connected LM Studio profiles are
available independently of managed installation.

## Catalog maintenance

Recipes in `integrations/local_recipes.py` are bundled with DeckAway releases.
Add a new versioned ID when a model artifact, runtime or configuration changes.
Pin the artifact URLs, SHA-256 digests and sizes, then verify a complete install
and tool call on target hardware. Existing sessions retain their saved bindings.
