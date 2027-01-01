"""Small decisions of a controller without state: the order of stages, what a report may carry, checked settings."""
import re
import shlex

from .controller_shots import SHOTS

FAILS, LONGEST = 3, 3600  # Starts of a stage in a row without a result; seconds one may take.
HUNG = 124  # As `timeout` says it: an agent was stopped because nothing came from it any more.
OPEN = ('queued', 'running', 'asks')


def branch(task):
    return f'deckaway/task-{task}'


def takes(task):
    """May the owner's further words still change this task? Not once it is being committed or rolled out, nor a card that
    itself asks which task it belongs to (`like`)."""
    return (task['state'] in OPEN and not task['data'].get('prepare') and not task['data'].get('like')
            and task['stage'] not in ('commit', 'rollout', 'ship') and task['data'].get('resume') != 'ship')


def quiet(task):
    """Does the task wait for the agents' limits by the owner's own choice? Then it asks nothing of the owner."""
    return task['state'] == 'asks' and task['data'].get('choice') == 'limit' and bool(task['data']['limit'].get('quiet'))


def following(stage, data):
    """The next stage of a task that goes on: what is not needed for it is left out."""
    plan = ['card', 'journey', 'architecture', *([] if data.get('size') == 'S' else ['arch_review']), *(['samples', 'before'] if data.get('ui') and data.get('stand') else []), *(['mockup'] if data.get('ui') else []),
            'build', 'checks', 'code_review', *(['show', 'design_review'] if data.get('ui') else []), 'journey_review', 'commit']
    if data.get('refitted') and stage in plan[plan.index('build'):]:  # Every review has seen this work: only the fitting is looked at.
        plan = ['build', 'checks', *(['code_review'] if data['refitted'] == 'conflicts' else []), 'commit']
    return plan[plan.index(stage) + 1]


def pages_of(report):
    """Addresses of the product's screens the task changes, for the project's screenshot command."""
    pages = report.get('pages') if isinstance(report.get('pages'), list) else []
    return [page for page in pages if isinstance(page, str) and re.fullmatch(r'/[\w./?&=%~+@:,-]{0,300}', page)][:4]


def pictures_of(data):
    return [(kind, path) for kind in ('before', 'mockup', 'after') for path in data.get('shots', {}).get(kind, [])]


def card_number(data):
    found = re.search(r'#(\d+)', data.get('card', ''))
    return found[1] if found else ''


def given(task):
    """What the project's own commands know about the task: only as environment, never inside a command line."""
    data = task['data']
    built = data.get('reports', {}).get('build', {})
    return {'DECKAWAY_TASK': str(task['id']), 'DECKAWAY_TITLE': task['title'], 'DECKAWAY_BODY': task['body'], 'DECKAWAY_CARD': data.get('number') or card_number(data),
            'DECKAWAY_BRANCH': branch(task['id']), 'DECKAWAY_PAGES': '\n'.join(data.get('pages', [])), 'DECKAWAY_SHOTS': SHOTS, 'DECKAWAY_SAMPLES': (data.get('shots', {}).get('samples') or [''])[0],
            'DECKAWAY_CHECKED': data.get('checked', ''), 'DECKAWAY_RESULT': str(built.get('summary') or '')[:4000], **({'DECKAWAY_GIT': data['git'], 'DECKAWAY_FOLDER': data.get('folder', '')} if data.get('git') else {})}


def commit_message(task):
    written = task['data'].get('reports', {}).get('build', {}).get('commit')
    return (written.strip()[:4000] if isinstance(written, str) and written.strip() else task['title']) + '\n'


def later_of(report):
    """What a code review would leave as it is: small things, fixed on the way when the work goes back anyway."""
    return [str(note)[:3000] for note in report['later'] if str(note).strip()][:20] if isinstance(report.get('later'), list) else []


def notes_of(report):
    notes = [str(note)[:3000] for note in report.get('notes') or [] if str(note).strip()] if isinstance(report.get('notes'), list) else []
    return notes[:20] or [str(report.get('summary'))[:1000]]


def clean(value, limit, name):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f'{name}: 1–{limit}')
    return value.strip()


def checked(settings):
    together = settings.get('together', 2)
    if type(together) is not int or not 1 <= together <= 10:
        raise ValueError('Задач одновременно: от 1 до 10')
    hours, pace, hold = settings.get('hours', [10, 23]), settings.get('per_hour', 1), settings.get('hold', 120)
    whole = [value for value in (*(hours if isinstance(hours, list) and len(hours) == 2 else ()), pace, hold) if isinstance(value, int) and not isinstance(value, bool)]
    if len(whole) != 4 or not 0 <= hours[0] < hours[1] <= 24 or not 1 <= pace <= 20 or not 0 <= hold <= 3600:
        raise ValueError('Проверьте часы работы и темп')
    checks, memory = settings.get('checks', ''), settings.get('memory', '')
    if not isinstance(checks, str) or not isinstance(memory, str) or len(checks) > 500 or len(memory.encode()) > 12288:
        raise ValueError('Слишком длинный текст')
    if checks:
        shlex.split(checks)  # An unclosed quote is refused here, not in the middle of a task.
    return {'together': together, 'hours': hours, 'per_hour': pace, 'hold': hold, 'checks': checks.strip(), 'memory': memory.strip(), 'paused': settings.get('paused') is True}
