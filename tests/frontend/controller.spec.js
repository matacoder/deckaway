const { test, expect } = require('./fixtures');

const at = Math.floor(Date.now() / 1000);
const run = (id, stage, state, agent, summary, extra = {}) => ({ id, task: 1, stage, round: 1, agent, model: '', state, started: at - 900 + id * 60, finished: state === 'running' ? null : at - 860 + id * 60, report: { summary }, ...extra });
const task = (id, title, state, extra = {}) => ({ id, title, state, stage: 'journey', start_after: at, created: at - 1000, started: at - 900, finished: null, size: 'M', ui: true, round: 1, question: '', shots: [], branch: '', size_of_change: '', runs: [], ...extra });
const project = () => ({
  id: 1, name: 'Падел Директор', settings: { hours: [10, 23], per_hour: 1, hold: 120, checks: 'just check', memory: '', paused: false }, waits: 'pace', thinking: false,
  standing: { claude: 'plenty', codex: 'on_pace', antigravity: 'over_pace' }, workers: ['claude', 'codex', 'antigravity'],
  usage: { claude: { windows: [{ percent: 30, secs: 604800, label: 'неделя' }] }, codex: { windows: [{ percent: 55, secs: 604800, label: 'неделя' }] } },
  repos: [{ id: 1, name: 'club-site', path: '/home/test/projects/club-site', deck: '', settings: { trees: ['.claude/worktrees/w1'], base: 'origin/main', show: '', card: '', note: '', commit: '', ship: '' } }],
  tasks: [
    task(3, 'Напоминание о брони за два часа до игры', 'queued'),
    task(2, 'Клиент видит, почему оплата не прошла', 'running', { stage: 'code_review', round: 2, runs: [
      run(1, 'journey', 'ok', 'claude', 'Человек платит с телефона и не понимает отказ банка'), run(2, 'architecture', 'ok', 'claude', 'Показать причину под кнопкой'), run(3, 'arch_review', 'ok', 'codex', 'Просто и верно'),
      run(4, 'build', 'ok', 'codex', 'Причина отказа показана'), run(5, 'checks', 'ok', 'code', 'ok'), run(6, 'code_review', 'ok', 'claude', 'Замечаний нет'),
      run(7, 'design_review', 'changes', 'antigravity', 'Отступ сбит', { report: { summary: 'Отступ сбит', notes: ['Между причиной и кнопкой 7px, нужно 16px'] } }),
      run(8, 'build', 'ok', 'codex', 'Отступ исправлен', { round: 2 }), run(9, 'checks', 'ok', 'code', 'ok', { round: 2 }), run(10, 'code_review', 'running', 'claude', '', { round: 2, report: {} })] }),
    task(1, 'Поиск клиента по последним цифрам телефона', 'done', { stage: 'commit', finished: at - 7200, started: at - 9000, shots: [{ kind: 'before', name: 'search-phone' }, { kind: 'mockup', name: 'search-phone' }, { kind: 'after', name: 'search-phone' }], branch: 'deckaway/task-1', size_of_change: '4 files changed, 61 insertions(+)',
      runs: [run(11, 'build', 'ok', 'codex', 'Поиск работает', { report: { summary: 'Поиск работает', was: 'Нужен был весь номер', now: 'Хватает четырёх цифр' } }), run(12, 'commit', 'ok', 'code', '')] }),
  ],
  messages: [{ id: 1, who: 'owner', text: 'Клиенты жалуются, что оплата просто не проходит', task: null, at: at - 1000 }, { id: 2, who: 'controller', text: 'Понял, покажем причину отказа.', task: null, at: at - 990 },
    { id: 3, who: 'event', text: 'Беру в работу: Клиент видит, почему оплата не прошла', task: 2, at: at - 985 }],
});
const showProjects = async page => { if (page.viewportSize().width < 761) await page.locator('.bar .m-only').first().click(); };

test('a project shows its work, the reviews behind it and takes a wish @smoke', async ({ app, page }) => {
  app.controllers = [project()];
  await app.open();
  await showProjects(page);
  await page.locator('.ctl-row').click();
  await expect(page.locator('#controller')).toBeVisible();
  await expect(page.locator('#stage')).toBeHidden();
  await expect(page.locator('.ctl-step.running')).toContainText('Ревью');
  await expect(page.locator('.ctl-doing')).toContainText('круг 2');
  await page.locator('.ctl-card .ctl-link').click();
  const review = page.locator('.ctl-run', { hasText: 'Ревью дизайна' });
  await review.locator('.ctl-run-head').click();
  await expect(review).toContainText('нужно 16px');
  await expect(review).toContainText('Что делал агент: 2');
  await page.locator('.ctl-past-head').click();
  await expect(page.locator('.ctl-past')).toContainText('Хватает четырёх цифр');
  await expect(page.locator('.ctl-past figcaption')).toHaveText(['Как было', 'Мокап', 'Как стало']);
  await page.locator('#ctl_queue .ctl-btn', { hasText: 'Не брать' }).click();
  await expect.poll(() => app.controllerActions.at(-1)).toEqual(['act', { id: 3, do: 'stop' }]);
  await page.locator('#ctl_tabs [data-tab=talk]').click();
  await page.locator('#ctl_say').fill('Добавь фильтр по клубу');
  await page.locator('.ctl-send').click();
  await expect.poll(() => app.controllerActions.at(-1)).toEqual(['say', { project: 1, text: 'Добавь фильтр по клубу' }]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
});

test('a question waits for an answer, and the page returns to the project after a reload', async ({ app, page }) => {
  app.controllers = [project()];
  Object.assign(app.controllers[0].tasks[1], { state: 'asks', question: 'Какой банк?' });
  await app.open({ width: 1280, height: 860 });
  await page.locator('.ctl-row').click();
  await page.locator('.ctl-question textarea').fill('Любой');
  await page.locator('.ctl-question .pri').click();
  await expect.poll(() => app.controllerActions.at(-1)).toEqual(['act', { id: 2, do: 'answer', text: 'Любой' }]);
  await page.reload();
  await expect(page.locator('#controller')).toBeVisible();
  await page.locator('.tab', { hasText: 'other' }).click();
  await expect(page.locator('#controller')).toBeHidden();
  await page.locator('.ctl-fold').click();
  await expect(page.locator('#tabs')).toBeHidden();
});

test('a new project asks for a name and a folder', async ({ app, page }) => {
  await app.open({ width: 1280, height: 860 });
  await page.locator('#controllers .row-add').click();
  await page.locator('#ctl_form').getByLabel('Название').fill('Падел');
  await page.locator('#ctl_form').getByLabel('Или папка на этом компьютере').fill('~/projects/club-site');
  await page.locator('#ctl_form .pri').click();
  await expect.poll(() => app.controllerActions.map(([action]) => action)).toEqual(['project', 'repo']);
});

test('a repository from GitHub shows its commands and is prepared with one button', async ({ app, page }) => {
  app.controllerOffer = { repo: 'me/site', folder: '/home/test/projects/site', there: false, described: true, name: 'Сайт', about: 'Сайт клуба', checks: 'npm test', memory: '', settings: { trees: [], base: 'origin/main', show: '', card: '', note: '', commit: '', ship: 'just ship', setup: 'npm ci' } };
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController(null));
  await page.locator('.ctl-pick .repo').first().click();
  await expect(page.locator('.ctl-offer')).toContainText('/home/test/projects/site');
  await expect(page.locator('.ctl-commands')).toContainText('just ship');
  await page.locator('#ctl_form').getByLabel('Команда проверки').fill('npm run check');
  await expect(page.locator('.ctl-commands')).toContainText('npm run check');
  expect(app.controllerActions).toEqual([]);
  await page.locator('.ctl-offer .pri').click();
  await expect.poll(() => app.controllerActions[0]).toEqual(['prepare', expect.objectContaining({ git: 'me/site', name: 'Сайт', about: 'Сайт клуба', settings: expect.objectContaining({ checks: 'npm run check' }), repo: expect.objectContaining({ setup: 'npm ci', ship: 'just ship' }) })]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
});

test('a repository keeps its fixed trees and its own commands', async ({ app, page }) => {
  app.controllers = [project()];
  await app.open({ width: 1280, height: 860 });
  await page.locator('.ctl-row').click();
  await expect(page.locator('.ctl-card')).toBeVisible();
  await page.locator('#ctl_gear').click();
  await page.locator('.ctl-repo summary').click();
  await page.locator('.ctl-repo textarea').fill('.claude/worktrees/w1\n.claude/worktrees/w2\n');
  await page.locator('.ctl-repo').getByLabel('Команда снимков').fill('just shots');
  await page.locator('#ctl_form > .pri').click();
  await expect.poll(() => app.controllerActions.find(([action]) => action === 'repo')).toEqual(['repo', { id: 1, settings: { trees: ['.claude/worktrees/w1', '.claude/worktrees/w2'], base: 'origin/main', show: 'just shots', card: '', note: '', commit: '', ship: '', setup: '' } }]);
});
