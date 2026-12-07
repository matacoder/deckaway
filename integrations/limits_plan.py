"""What an agent needs to spread the day's work over the owner's subscriptions and local models.

The panel's own limits (`usage()`, cached and shared with the page, so asking never adds calls to a provider)
are turned into a pace per window: what is left, what should be left when the current day of the window ends
(the window split into equal days from its start, as the page's plan), the spare or the overspend, and a line
of advice. Served to agents on this computer by the model relay (`GET /limits`, its token), read by the
`deck-limits` skill.
"""
import math
import time

AGENTS = {'claude': 'Claude Code', 'codex': 'Codex', 'antigravity': 'Antigravity (Gemini)', 'kimi': 'Kimi'}
WORDS = (('неделя', 'week'), ('5 часов', '5h'), ('5 ч', '5h'), ('Общий · месяц', 'month total'),
         ('Kimi Code · месяц', 'month Kimi Code'), (' и ', ' and '))
SHORT = 86400  # A window shorter than a day has no daily plan: it is used up and waits for its reset.


def english(label):
    for russian, word in WORDS:
        label = label.replace(russian, word)
    return label


def duration(window):
    secs = window.get('secs')
    if isinstance(secs, (int, float)) and secs > 0:
        return secs
    if window.get('period') == 'month' and isinstance(window.get('resets_at'), (int, float)):
        return 30 * 86400  # Close enough for a daily share; the page gives months their real length.
    return None


def pace(window, now):
    """Left, planned left at the end of the window's current day, and the spare between them, in percent."""
    used = window.get('percent')
    if not isinstance(used, (int, float)) or not math.isfinite(used):
        return None
    left = round(max(0.0, min(100.0, 100 - used)))
    result = {'window': english(str(window.get('label') or '')), 'left': left, 'resets_at': window.get('resets_at')}
    length, reset = duration(window), window.get('resets_at')
    if not isinstance(reset, (int, float)) or reset <= 0:
        result['resets_at'] = None
        result['note'] = 'untouched: the window starts with the first request'
        return result
    result['resets_in_hours'] = round(max(0, reset - now) / 3600, 1)
    if not length or length < SHORT:
        return result
    days = max(1, round(length / 86400))
    day = min(days, max(1, math.floor((now - (reset - length)) / (length / days)) + 1))
    plan = round(100 * (days - day) / days)
    result.update(day=day, days=days, plan=plan, spare=left - plan, daily_share=round(100 / days, 1),
                  day_ends_in_hours=round(max(0, reset - length + day * length / days - now) / 3600, 1))
    return result


def verdict(windows):
    """The tightest window decides: an empty short window blocks now, a long one over pace asks to save."""
    if any(w['left'] <= 2 for w in windows):
        return 'blocked'
    paced = [w for w in windows if 'spare' in w]
    if any(w['left'] <= 10 and 'spare' not in w for w in windows):
        return 'tight'
    if paced and min(w['spare'] for w in paced) < 0:
        return 'over_pace'
    if paced and min(w['spare'] for w in paced) >= min(w['daily_share'] for w in paced):
        return 'plenty'
    return 'on_pace'


ADVICE = {
    'blocked': 'used up in one window; do not start work on it until that window resets',
    'tight': 'a short window is nearly used up; small tasks only until it resets',
    'over_pace': 'spent ahead of plan; prefer another agent or a local model today',
    'plenty': 'more than a full day ahead of plan; good for heavy work today',
    'on_pace': "within today's share; use it, keep big jobs for the agent with the most spare",
}


def explain(name, windows):
    lines = []
    for w in windows:
        text = f"{w['window'] or 'limit'}: {w['left']}% left"
        if 'plan' in w:
            text += (f", plan {w['plan']}% at the end of day {w['day']}/{w['days']} (in {w['day_ends_in_hours']} h): "
                     + (f"{w['spare']}% spare to use today" if w['spare'] >= 0 else f"{-w['spare']}% over plan, "
                        f"about {math.ceil(-w['spare'] / w['daily_share'])} day(s) of share to make up")
                     + f"; resets in {w['resets_in_hours']} h")
        elif w.get('resets_in_hours') is not None:
            text += f", resets in {w['resets_in_hours']} h"
        if w.get('note'):
            text += f" ({w['note']})"
        lines.append(text)
    return lines


def plan(usage, local_models=(), now=None):
    now = time.time() if now is None else now
    agents = []
    for name, data in (usage or {}).items():
        if not isinstance(data, dict):
            continue
        entry = {'agent': name, 'title': AGENTS.get(name, name)}
        if data.get('error') and not data.get('windows'):
            entry.update(state='unknown', advice=f"limits not readable: {data['error']}")
            agents.append(entry)
            continue
        windows = [w for w in (pace(item, now) for item in data.get('windows') or [] if isinstance(item, dict)) if w]
        if not windows:
            continue
        state = verdict(windows)
        entry.update(state=state, windows=windows, explanation=explain(name, windows), advice=ADVICE[state],
                     stale=bool(data.get('stale')))
        if data.get('plan'):
            entry['plan_name'] = data['plan']
        agents.append(entry)
    order = ['plenty', 'on_pace', 'over_pace', 'tight', 'blocked', 'unknown']
    agents.sort(key=lambda a: (order.index(a['state']),
                               -min((w.get('spare', w['left']) for w in a.get('windows', [])), default=0)))
    local = [{key: m.get(key) for key in ('id', 'name', 'model', 'source', 'context_length')}
             for m in local_models if isinstance(m, dict)]
    return {'now': int(now), 'agents': agents, 'local_models': local, 'summary': summary(agents, local)}


def summary(agents, local):
    good = [a['title'] for a in agents if a['state'] in ('plenty', 'on_pace')]
    save = [a['title'] for a in agents if a['state'] in ('over_pace', 'tight', 'blocked')]
    lines = []
    if good:
        lines.append('Spend first: ' + ', '.join(good) + ' (ordered by spare).')
    if save:
        lines.append('Save: ' + ', '.join(save) + '.')
    if local:
        lines.append(f'{len(local)} local model(s) cost no subscription: give them routine, well-specified work '
                     '(the deck-local skill), and review the result.')
    return ' '.join(lines) or 'No limits known on this computer.'
