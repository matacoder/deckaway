"""Normalize active terminal questions without treating ordinary output as a prompt."""
from dataclasses import dataclass
import hashlib
import json
import re
from pathlib import Path


@dataclass(frozen=True)
class Question:
    session: str
    agent: str
    instance: str
    title: str
    options: tuple
    selected: int
    progress: str = ""
    request_id: str = ""
    # Set for questions relayed from a connected DeckAway: its identity and display name.
    deck: str = ""
    origin: str = ""
    # The session's display name (renamed title); shown to people, never part of the fingerprint.
    label: str = ""
    # Codex finished its turn after asking: there is no form any more, the answer goes as a message.
    settled: bool = False
    # Claude Code's question of several choices: checkboxes, then a "Next"/"Submit" row (selected = its position
    # when the cursor is there). The marks change with every toggle, so they are not part of the fingerprint.
    multi: bool = False
    checked: tuple = ()
    # A question read from the conversation file, as its screen shows it: with the free-text row the file omits.
    shown: tuple = ()
    # Bind review actions to the full visible answer summary, even when the displayed title is shortened.
    screen_digest: str = ""

    @property
    def fingerprint(self):
        # Cursor movement does not create a new question; a new pane/conversation does.
        data = [self.session, self.agent, self.instance, self.title, self.options, self.progress, self.request_id]
        if self.screen_digest:
            data.append(self.screen_digest)
        if self.deck:
            data.append(self.deck)  # Local fingerprints stay identical to earlier releases.
        return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()


OPTION = re.compile(r"^\s*([›❯>●]?)\s*(\d{1,2})[.)]\s+(.+)$")
FOOTER = re.compile(r"(?:enter|return|⏎)\s+(?:to\s+)?(?:submit(?: (?:answer|all))?|select|confirm|continue|proceed)\b"
                    # Claude Code's permission dialog since 2.1 names no Enter key: "Esc to cancel · Tab to amend",
                    # later "Tab to amend · ctrl+x r to report unwanted prompt · Esc to cancel".
                    r"|(?:^|·\s*)esc to cancel\b", re.I)
SOLID = re.compile(r"^[─━═╭╰┌└][─━═╌┄╭╰┌└┐┘╮╯\s]*$")
RULE = re.compile(r"^[─━═╌┄╭╰┌└][─━═╌┄╭╰┌└┐┘╮╯\s]*$")
# The last tab of Claude Code's form of several questions names no keys under its options.
ASKS = re.compile(r"\?|would you|do you|allow|proceed|choose|выберите|разрешить", re.I)
# Claude Code counts down before it denies by itself ("... automatically deny this request in 0:22, ..."): a line
# that changes every second would make every second a new question (a Telegram message each, answers refused).
COUNTDOWN = re.compile(r"\bautomatically\b.*\bin \d+:\d\d\b", re.I)
READY = re.compile(r"^Ready to submit your answers\?$", re.I)
BOX = re.compile(r"^\[([ xX✓✔])\]\s*")
TABS = re.compile(r"^←.*→$")
# Claude Code 2.1.340's form of several questions: a tab row instead of "Question 1/2" and, on its last tab,
# instead of "Ready to submit your answers?".
ASK_TABS = re.compile(r"^Ask\s{2,}\S.*\sSubmit$")
ACTION = re.compile(r"^[›❯>]?\s*(?:Next|Submit)$")
REVIEW_TAB = re.compile(r"^←.*[✓✔]\s+Submit\s+→$")
REVIEW_RULE = re.compile(r"^[─━═]{4,}(?:\s+[^\s─━═]+(?:\s+[─━═]+)?)?$")


class QuestionNotReady(ValueError):
    retryable = True


def submit_end(lines):
    """Where the options under "Ready to submit your answers?" end, or None without that question."""
    ready = [i for i, line in enumerate(lines) if READY.match(line)]
    if not ready:
        return None
    first = end = next((i for i in range(ready[-1] + 1, len(lines)) if lines[i]), len(lines))
    while end < len(lines) and OPTION.match(lines[end]):
        end += 1
    return end if end > first else None


def review_question(session, agent, instance, lines):
    """Claude's current review tab ends with a menu and no key hint."""
    visible = [line for line in lines if line]
    if visible and REVIEW_RULE.fullmatch(visible[-1]):
        visible.pop()
    if len(visible) < 4:
        return None
    accept, cancel = (OPTION.fullmatch(line) for line in visible[-2:])
    if (not accept or not cancel or (accept[2], accept[3], cancel[2], cancel[3])
            != ("1", "Submit answers", "2", "Cancel") or bool(accept[1]) == bool(cancel[1])):
        return None
    headings = [i for i in range(1, len(visible) - 2) if visible[i] == "Review your answers"]
    if not headings or not REVIEW_TAB.fullmatch(visible[headings[-1] - 1]):
        return None
    title = "\n".join(visible[headings[-1]:-2])
    digest = hashlib.sha256(title.encode()).hexdigest()
    return Question(session, agent, instance, title[:1600], (accept[3], cancel[3]), int(bool(cancel[1])),
                    screen_digest=digest)


def parse_question(session, agent, instance, screen):
    if agent not in ("codex", "claude", "claude-kimi", "claude-provider", "kimi", "antigravity"):
        return None
    screen = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", screen)
    lines = [line.strip().strip("│┃").strip() for line in screen.splitlines()[-120:]]
    if agent in ("claude", "claude-kimi", "claude-provider"):
        review = review_question(session, agent, instance, lines)
        if review:
            return review
    footers = [i for i, line in enumerate(lines) if FOOTER.search(line)]
    end = footers[-1] if footers else submit_end(lines)
    if end is None:
        return None
    # A historical picker above a new composer must never receive an answer.
    if any(re.match(r"^[›❯>]\s+\S", line) and not OPTION.match(line) for line in lines[end + 1:]):
        return None
    if any("to clear notes" in line.lower() for line in lines[max(0, end - 2):end + 2]):
        return None  # Notes focus requires a different adapter, never send selection keys there.
    start = max(0, end - 60)
    headers = [i for i in range(start, end) if re.match(r"^Question \d+/\d+", lines[i]) or ASK_TABS.match(lines[i])]
    queued = [i for i in range(start, end) if 'Queued follow-up inputs' in lines[i]]
    async_form = bool(queued and end < len(lines) and re.search(r'shift\+\s*→\s+main prompt', lines[end], re.I))
    progress = ""
    if headers:
        start = headers[-1] + 1
        counted = re.match(r"Question \d+/\d+", lines[headers[-1]])
        progress = counted[0] if counted else ""
    elif async_form:
        start = queued[-1] + 1
    rows = [(i, OPTION.match(lines[i])) for i in range(start, end) if OPTION.match(lines[i])]
    # The cursor is on a numbered row, or on the "Next"/"Submit" row of checkboxes (checked below).
    if not rows:
        return None
    # Keep only the final contiguous numbered menu (not a numbered list in the question).
    restart = max((j for j, (_, match) in enumerate(rows) if match[2] == "1"), default=-1)
    if restart < 0:
        return None
    rows = rows[restart:]
    if [int(match[2]) for _, match in rows] != list(range(1, len(rows) + 1)) or len(rows) > 9:
        return None
    boxes = [j for j, (_, match) in enumerate(rows) if BOX.match(match[3])]
    multi = bool(boxes)
    if multi:
        rows, selected = checkbox_rows(lines, rows, boxes, end)
        if selected is None:
            return None
    else:
        marked = [j for j, (_, match) in enumerate(rows) if match[1]]
        if len(marked) != 1:
            return None
        selected = marked[0]
    first = rows[0][0]
    if not headers and not async_form:
        # A solid rule bounds the dialog and keeps the conversation out of notifications; dashed rules inside
        # it frame the command a permission dialog asks about, which the answer must not be given without.
        solid = [i for i in range(start, first) if SOLID.match(lines[i])]
        dashed = [i for i in range(start, first) if RULE.match(lines[i])]
        near = max(start, first - 6)
        # Codex asks above the command it wants to run, which can be longer than the usual few lines.
        asked = [i for i in range(start, near) if ASKS.search(lines[i])]
        far = asked[-1] if asked and not any(ASKS.search(line) for line in lines[near:first]) else near
        start = solid[-1] + 1 if solid else dashed[-1] + 1 if dashed else far
    title = "\n".join(line for line in lines[start:first] if line and not RULE.match(line)
                      and not line.startswith("Tip: ") and not COUNTDOWN.search(line)).strip()
    if not title:
        return None
    if not headers and not async_form and not ASKS.search(title):
        return None
    if multi:
        marks = tuple(BOX.match(match[3])[1] != ' ' for _, match in rows)
        options = tuple(BOX.sub('', match[3]).strip() for _, match in rows)
        # The tab line marks a question answered (☐ → ☒) as soon as one box is checked: not another question.
        title = '\n'.join(line for line in title.splitlines() if not TABS.match(line)).strip() or title
        return Question(session, agent, instance, title[:1600], options, selected, progress, multi=True, checked=marks)
    options = tuple(match[3].strip() for _, match in rows)
    if any('space to toggle' in line.lower() for line in lines[start:end + 2]):
        return None
    return Question(session, agent, instance, title[:1600], options, selected, progress)


def checkbox_rows(lines, rows, boxes, end):
    """The checkbox rows of Claude Code's question of several choices, and where its cursor is: on a row, on the
    "Next"/"Submit" row under them (len(rows)) or on "Chat about this" past it (len(rows) + 1)."""
    if boxes != list(range(len(boxes))):
        return rows, None
    after = rows[len(boxes)][0] if len(boxes) < len(rows) else end
    action = [i for i in range(rows[boxes[-1]][0] + 1, after) if ACTION.match(lines[i])]
    if len(action) != 1:
        return rows, None
    count = len(boxes)
    marked = [j if j < count else j + 1 for j, (_, match) in enumerate(rows) if match[1]]
    marked += [count] if lines[action[0]][0] in '›❯>' else []
    return rows[:count], marked[0] if len(marked) == 1 else None


def transcript_model(path, agent):
    """Model of the latest turn, so a /model switch shows up without asking the agent."""
    model = None
    with Path(path).open('rb') as stream:
        if Path(path).stat().st_size > 256 * 1024:
            stream.seek(-256 * 1024, 2)
            stream.readline()
        for line in stream:
            try:
                record = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if not isinstance(record, dict):
                continue
            kind, body = ('turn_context', record.get('payload')) if agent == 'codex' else ('assistant', record.get('message'))
            value = body.get('model') if record.get('type') == kind and isinstance(body, dict) else None
            # Claude marks locally generated error turns as <synthetic>.
            if isinstance(value, str) and 0 < len(value) <= 120 and value.isprintable() and not value.startswith('<'):
                model = value
    return model


def transcript_questions(path, session, agent, instance):
    """Read only pending question tools from the agent's own conversation, not its output."""
    pending, settled = {}, set()
    with Path(path).open('rb') as stream:
        if Path(path).stat().st_size > 2 * 1024 * 1024:
            stream.seek(-2 * 1024 * 1024, 2)
            stream.readline()
        for line in stream:
            try:
                record = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if agent == 'codex':
                item = record.get('payload')
                if not isinstance(item, dict):
                    continue
                if record.get('type') == 'event_msg' and item.get('type') == 'task_complete':
                    settled.update(pending)
                    continue
                if record.get('type') != 'response_item':
                    continue
                if item.get('type') == 'message' and item.get('role') == 'user':
                    pending.clear()  # A direct answer/new instruction supersedes previous async questions.
                if item.get('type') == 'function_call' and item.get('name', '').split('.')[-1] in ('request_user_input', 'request_user_input_async'):
                    try:
                        args = json.loads(item.get('arguments', '{}'))
                    except ValueError:
                        continue
                    pending[item['call_id']] = args.get('questions', [])
                elif item.get('type') == 'function_call_output':
                    try:
                        output = json.loads(item.get('output', '{}'))
                    except (ValueError, TypeError):
                        output = {}
                    if not isinstance(output, dict) or not output.get('accepted'):
                        pending.pop(item.get('call_id'), None)
            else:
                message = record.get('message', {})
                content = message.get('content', [])
                if not isinstance(content, list):
                    if record.get('type') == 'user':
                        pending.clear()
                    continue
                if record.get('type') == 'user' and any(part.get('type') == 'text' for part in content):
                    pending.clear()
                for part in content:
                    if part.get('type') == 'tool_use' and part.get('name') == 'AskUserQuestion':
                        pending[part['id']] = part.get('input', {}).get('questions', [])
                    elif part.get('type') == 'tool_result':
                        pending.pop(part.get('tool_use_id'), None)
    result = []
    for identity, questions in pending.items():
        for index, data in enumerate(questions):
            title = data.get('question') or data.get('title')
            options = data.get('options')
            if not isinstance(title, str) or not isinstance(options, list) or not 1 <= len(options) <= 9:
                continue
            if data.get('is_secret') or data.get('isSecret') or data.get('multiSelect'):
                continue
            labels = tuple(option if isinstance(option, str) else option.get('label', '') for option in options)
            if not all(isinstance(label, str) and label for label in labels):
                continue
            result.append(Question(session, agent, instance, title[:1600], labels, 0,
                                   f'Question {index + 1}/{len(questions)}', f'{identity}:{index}', settled=identity in settled))
    return result


def screen_form(pending, current):
    """Claude Code writes a form of several questions to its conversation only at Submit, so until then the file
    lists every question of it, minus those the panel cannot answer (several choices, secrets). The screen
    decides: the listed questions while one of them is on it, else what it shows (the Submit tab), else the
    listed ones only if the form has nothing else (an answer must not wait for a tab it can never reach)."""
    if current and current.screen_digest:
        return [current]
    if not on_screen(pending) or any(matches_screen(q, current) for q in pending):
        return pending
    if current:
        return [current]
    return pending if len(pending) >= max(form_size(q) for q in pending) else []


def form_size(question):
    return int(question.progress.rsplit('/', 1)[1]) if re.fullmatch(r'Question \d+/\d+', question.progress) else 1


def on_screen(pending):
    """Whether the screen decides which of these pending questions is offered (see screen_form)."""
    return bool(pending) and pending[0].agent != 'codex' and (len(pending) > 1 or form_size(pending[0]) > 1)


def matches_screen(structured, visible):
    """Transcript labels omit terminal descriptions and the UI's implicit Other option."""
    if not visible or structured.instance != visible.instance or structured.session != visible.session:
        return False
    if structured.progress and visible.progress and structured.progress != visible.progress:
        return False
    normalize = lambda value: ' '.join(value.split()).casefold()
    title, shown = normalize(structured.title), normalize(visible.title)
    # A phone-sized window scrolls the top of a long question off the screen: its end is what is left.
    if title not in shown and not (len(shown) >= 40 and title.endswith(shown)):
        return False
    return len(visible.options) >= len(structured.options) and all(
        normalize(actual).startswith(normalize(expected)) for expected, actual in zip(structured.options, visible.options))
