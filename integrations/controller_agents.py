"""The agents behind a controller: who gets a stage by fitness and limits, the headless command, and its answer.

Only the vendors' own programs under the owner's own sign-in are run. A stage's preference list says who is fit;
the limits decide among them (`limits_plan`), and a reviewer is another vendor than the author when there is one.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from . import controller_windows as native_windows
from .limits_plan import pace, verdict

FOLDERS = ('~/.local/bin', '/opt/homebrew/bin', '/usr/local/bin', '/usr/bin', '/bin')
PROGRAMS = {'claude': 'claude', 'codex': 'codex', 'antigravity': 'agy'}
TITLES = {'claude': 'Claude', 'codex': 'Codex', 'antigravity': 'Antigravity'}
SPEAKS = {'local': 'claude'}  # A local model works through Claude Code: the same command and the same events.
# Antigravity only reads: without a window it cannot ask for a command's permission and gives up at the first one.
FIT = {
    'rollout': ('claude', 'codex', 'antigravity'),
    'journey': ('claude', 'antigravity', 'codex'),
    'architecture': ('claude', 'codex', 'antigravity'),
    'arch_review': ('codex', 'claude', 'antigravity'),
    'samples': ('claude', 'codex'),
    'mockup': ('claude', 'codex'),
    'build': ('codex', 'claude'),
    'code_review': ('claude', 'codex', 'antigravity'),
    'design_review': ('antigravity', 'claude', 'codex'),
    'journey_review': ('antigravity', 'claude', 'codex'),
    'talk': ('claude', 'codex', 'antigravity'),
    'place': ('claude', 'codex', 'antigravity'),
}
COST = {'plenty': 0, 'on_pace': 0.5, 'over_pace': 1.5, 'unknown': 2.5, 'tight': 4}
STRONG = ('architecture', 'mockup', 'build', 'rollout')  # One line of `rollout` is then run in production again and again.
WRITES = ('samples', 'mockup', 'build')
CLAUDE_MODELS = {'strong': 'opus', 'light': 'sonnet', 'talk': 'haiku'}
AGY_MODELS = {'strong': 'gemini-4-neon-high', 'light': 'gemini-4-neon-medium', 'talk': 'gemini-helium-low'}
SANDBOX = json.dumps({'sandbox': {'enabled': True, 'autoAllowBashIfSandboxed': True, 'allowUnsandboxedCommands': False}})
# An agent never sends anything out: Git itself refuses every push it may try, whoever the vendor is and whatever
# the project's own permissions allow. Only the program runs the rollout.
NO_PUSH = {'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'url./nonexistent/deckaway-stages-do-not-push/.pushInsteadOf', 'GIT_CONFIG_VALUE_0': ''}
REFUSED = ('Bash(git push:*)', 'Bash(git commit:*)', 'Bash(just push:*)', 'Bash(just redeploy:*)', 'Bash(just stand-land:*)')
LIMIT = re.compile(r"(?:hit|reached) your [^.\n]*limit|usage limit|quota (?:exceeded|exhausted)|rate.?limit", re.I)


def program(agent):
    if native_windows.native():
        return native_windows.program(agent)
    path = os.pathsep.join([*(os.path.expanduser(folder) for folder in FOLDERS), os.environ.get('PATH', '')])
    return shutil.which(PROGRAMS[agent], path=path)


_sandbox = {}


def sandboxed():
    """Can Codex start its sandbox here? Some Linux systems forbid it (AppArmor, no bubblewrap), and then Codex can
    neither read nor write a work tree. It is never run without one: it is left out until this works."""
    if _sandbox.get('at', 0) < time.time() - 600:
        path = program('codex')
        try:
            result = path and subprocess.run(native_windows.probe(path) if native_windows.native() else [path, 'sandbox', '--', 'true'], input='', capture_output=True, text=True, timeout=20, **native_windows.options())
            _sandbox.update(ok=bool(result) and result.returncode == 0)
        except (OSError, subprocess.SubprocessError):
            _sandbox.update(ok=False)
        _sandbox['at'] = time.time()
    return _sandbox['ok']


def workers():
    """Agents that can take a stage in a work tree on this computer."""
    return [agent for agent in PROGRAMS if program(agent) and (agent != 'codex' or sandboxed())]


def windows(usage, agent, now):
    """The agent's limits with their pace. Antigravity's Gemini and "Claude and GPT" groups are separate accounts of use;
    only the Gemini one counts here. A window whose reset has passed says nothing any more: it was read before that."""
    known = (usage or {}).get(agent) or {}
    found = [*(known.get('windows') or []), *(known.get('short') or [])]
    if agent == 'antigravity':
        found = [w for w in found if 'Gemini' in str(w.get('label'))]
    paced = [w for w in (pace(window, now) for window in found) if w]
    return [w for w in paced if w['resets_at'] is None or w['resets_at'] > now]


def standing(usage, now):
    """{agent: state} from the panel's limits."""
    paced = {agent: windows(usage, agent, now) for agent in PROGRAMS}
    return {agent: verdict(known) if known else 'unknown' for agent, known in paced.items()}


def returns(usage, names, now):
    """When the first of these agents is expected to work again, None when no reset is known."""
    times = []
    for agent in names:
        spent = [w['resets_at'] for w in windows(usage, agent, now) if verdict([w]) == 'blocked']
        if spent and None not in spent:
            times.append(max(spent))
    return min(times, default=None)


def pick(stage, states, available, avoid=(), tried=()):
    """Fitness first, limits next: a spent agent never, a tight one last. `avoid`: the author, for a review."""
    fit = [agent for agent in FIT[stage] if agent in available and agent not in tried and states.get(agent) != 'blocked']
    others = [agent for agent in fit if agent not in avoid]
    ranked = sorted(others or fit, key=lambda agent: FIT[stage].index(agent) + COST.get(states.get(agent), 2.5))
    return ranked[0] if ranked else None


def codex_model(kind, home=None):
    """The newest model of the family in Codex's own list; '' leaves the choice to Codex."""
    family = {'strong': 'astra', 'light': 'sol', 'talk': 'luna'}[kind]
    try:
        listed = json.loads((Path(home or Path.home()) / '.codex/models_cache.json').read_text(**native_windows.text_options()))['models']
        return next((item['slug'] for item in listed if re.fullmatch(rf'[a-z0-9.-]*{family}', item['slug'])), '')
    except (OSError, ValueError, KeyError, TypeError):
        return ''


def model(agent, stage):
    kind = 'talk' if stage in ('talk', 'place') else 'strong' if stage in STRONG else 'light'
    return codex_model(kind) if agent == 'codex' else {'claude': CLAUDE_MODELS, 'antigravity': AGY_MODELS}[agent][kind]


def command(agent, stage, chosen, tree, folders=(), checks='', files=(), attached=False):
    """The argument list; the brief comes on stdin (`stdin_text`). `folders`: outside the tree, it may read them.
    `checks`: the project's own command, which the program runs on this very work anyway: whoever writes may run it too, also
    where the sandbox does not start and every other command is refused.
    `files`: pictures and PDFs a conversation may look at, copies in `tree`."""
    agent, writes = SPEAKS.get(agent, agent), stage in WRITES
    extra = [] if agent == 'codex' else [part for folder in folders for part in ('--add-dir', str(folder))]
    path = program(agent) or PROGRAMS[agent]  # A missing one is reported by the launcher of a local model.
    if agent == 'claude':
        mode = ['--permission-mode', 'acceptEdits', '--settings', json.dumps({**json.loads(SANDBOX), **({'permissions': {'allow': [f'Bash({checks})']}} if checks else {})}), '--disallowedTools', ','.join(REFUSED)] if writes else ['--tools', '' if stage == 'talk' else 'Read,Grep,Glob']
        if writes and native_windows.native():
            mode = native_windows.claude_mode(checks, REFUSED)
        if stage == 'talk' and files:
            # `--restricted` keeps Read inside the folder and leaves out the owner's settings, whose permissions could open others.
            # If Claude Code lacks this option, try another reader before answering without pictures.
            mode = ['--restricted', '--tools', 'Read']
        return [path, '-p', '--output-format', 'stream-json', '--verbose', '--strict-mcp-config', '--model', chosen, *mode, *extra]
    if agent == 'codex':
        # One `--image=` for each: written apart, the option would take the closing `-` for a picture too.
        looks = ['-c', 'features.shell_tool=false', *(f'--image={file}' for file in files)] if files or attached else []
        return [path, 'exec', '--json', '--skip-git-repo-check', '-c', 'approval_policy="never"', '-s', 'workspace-write' if writes else 'read-only',
                *(['-m', chosen] if chosen else []), *looks, '-C', str(tree), '-']
    return [path, '--model', chosen, '--mode', 'accept-edits' if writes else 'plan', '--input-format', 'stream-json',
            '--output-format', 'stream-json', *extra, '--print=']


def stdin_text(agent, brief):
    if agent == 'antigravity':
        return json.dumps({'event': 'user', 'message': {'role': 'user', 'content': brief}}, ensure_ascii=False) + '\n'
    return brief


def events(output):
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def answer(agent, output):
    """The agent's last message."""
    agent, last = SPEAKS.get(agent, agent), ''
    for event in events(output):
        if agent == 'claude' and event.get('type') == 'result':
            last = event.get('result') or last
        elif agent == 'codex' and event.get('type') == 'item.completed' and (event.get('item') or {}).get('type') == 'agent_message':
            last = event['item'].get('text') or last
        elif agent == 'antigravity' and event.get('event') == 'result':
            last = (event.get('result') or {}).get('response') or last
    return last if isinstance(last, str) else ''


class Spent(RuntimeError):
    """Nobody can answer until a limit resets."""


def spent(output, errors):
    """Does a run without an answer say that its limit is used up? Only the program's own word counts: files the agent
    read, output of its commands and its prose may speak of limits too. Claude Code names its commands and the state of
    its limit in every run, also while there is plenty: such lines count only when the limit refuses."""
    def heard(line):
        event = next(events(line), {})
        kind, item, result = event.get('type'), event.get('item'), event.get('result')
        if kind == 'rate_limit_event':
            return (event.get('rate_limit_info') or {}).get('status') == 'rejected'
        if kind in ('system', 'assistant', 'user', 'stream_event') or event.get('event') == 'step_update':
            return False
        if kind == 'result':
            return event.get('is_error') is not False
        if isinstance(item, dict):
            return item.get('type') == 'error'
        return not (isinstance(result, dict) and result.get('response'))
    return bool(LIMIT.search(errors[-4000:] + '\n' + '\n'.join(line for line in output.splitlines() if heard(line))[-4000:]))


def signed_out(agent, output, errors, code=1):
    """Only a failed request's vendor errors, never tool results or a usable answer.

    Claude sometimes reports authentication as its last assistant message; accept
    only the complete known error on a nonzero exit, never arbitrary prose.
    """
    if agent not in ('claude', 'codex') or code is None:
        return ''
    if report(answer(agent, output)):
        return ''
    auth = re.compile(r'failed to authenticate: oauth session expired and could not be refreshed|please run /login|invalid api key|authentication_error|not logged in|oauth session expired and could not be refreshed', re.I)
    own, last = [errors[-4000:]], ''
    for event in events(output):
        kind = event.get('type')
        if kind == 'result' and event.get('is_error') is not False:
            own.append(json.dumps({key: event.get(key) for key in ('result', 'errors', 'error')}))
        elif kind in ('error', 'turn.failed'):
            own.append(json.dumps(event))
        elif kind == 'item.completed' and (event.get('item') or {}).get('type') == 'error':
            own.append(json.dumps(event['item']))
        elif agent == 'claude' and code != 0 and kind == 'assistant':
            parts = (event.get('message') or {}).get('content') or []
            last = '\n'.join(p.get('text', '') for p in parts if p.get('type') == 'text').strip()
    if auth.fullmatch(last):
        own.append(last)
    text = '\n'.join(own)
    # A bare 401 may come from some tool server of the owner's: only the vendor's own address counts.
    if agent == 'codex' and re.search(r'failed to refresh token: error sending request for url \(https://auth\.openai\.com/oauth/token\)', text, re.I):
        return 'unreachable'
    if auth.search(text) or (agent == 'codex' and re.search(r'failed to refresh token|refresh token.*(?:refused|revoked|expired|invalid|401)|\b401 unauthorized\b[^\n]*\b(?:chatgpt|openai)\.com', text, re.I)):
        return 'signed_out'
    return ''


def report(text):
    """The last JSON object of an answer: agents put words or a fence around it however they are asked."""
    decoder, found = json.JSONDecoder(), None
    at = text.find('{')
    while at >= 0:
        try:
            value, length = decoder.raw_decode(text[at:])
            found, at = (value if isinstance(value, dict) else found), text.find('{', at + length)
        except ValueError:
            at = text.find('{', at + 1)
    return found


def steps(agent, output, limit=60):
    """What the agent did, one short line each, for the history: its words and the names of its actions."""
    agent, lines = SPEAKS.get(agent, agent), []
    for event in events(output):
        if agent == 'claude' and event.get('type') == 'assistant':
            for part in (event.get('message') or {}).get('content') or []:
                if part.get('type') == 'text':
                    lines.append(part['text'])
                elif part.get('type') == 'tool_use':
                    given = part.get('input') or {}
                    lines.append(f"{part.get('name')}: {given.get('file_path') or given.get('command') or given.get('pattern') or ''}")
        elif agent == 'codex' and event.get('type') == 'item.completed':
            item = event.get('item') or {}
            lines.append(item.get('text') or item.get('command') or ', '.join(c.get('path', '') for c in item.get('changes') or []))
        elif agent == 'antigravity' and event.get('event') == 'step_update':
            step = event.get('step_update') or {}
            if step.get('state') == 'DONE' and step.get('step_type') not in ('user_input', 'agent_response'):
                lines.append(str(step.get('step_type')))
    return [' '.join(str(line).split())[:300] for line in lines if line and not str(line).lstrip().startswith(('{', '```'))][-limit:]


def opened_copies(agent, output, files):
    """Codex accepts inline images. For Claude match each Read to its own successful result."""
    paths = {path: int(path.stem) for path in files}
    if agent == 'codex':
        return set(paths.values()), set()
    calls, opened, errors = {}, set(), set()
    for event in events(output):
        message = event.get('message')
        if not isinstance(message, dict) or not isinstance(message.get('content'), list):
            continue
        for part in message['content']:
            if not isinstance(part, dict):
                continue
            if event.get('type') == 'assistant' and part.get('type') == 'tool_use' and part.get('name') == 'Read' and isinstance(part.get('id'), str) and part['id']:
                inputs = part.get('input')
                name = inputs.get('file_path') if isinstance(inputs, dict) else None
                if isinstance(name, str) and files:
                    path = files[0].parent / name
                    if path in paths:
                        calls[part['id']] = paths[path]
            if event.get('type') == 'user' and part.get('type') == 'tool_result' and isinstance(part.get('tool_use_id'), str) and part['tool_use_id'] in calls:
                (errors if part.get('is_error') else opened).add(calls[part['tool_use_id']])
    return opened, errors - opened
