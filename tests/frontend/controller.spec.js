const { test, expect, reviewedCode } = require('./fixtures');

const at = Math.floor(Date.now() / 1000);
const run = (id, stage, state, agent, summary, extra = {}) => ({ id, task: 1, stage, round: 1, agent, model: '', state, started: at - 900 + id * 60, finished: state === 'running' ? null : at - 860 + id * 60, report: { summary }, ...extra });
const task = (id, title, state, extra = {}) => ({ id, title, state, stage: 'journey', start_after: at, created: at - 1000, started: at - 900, finished: null, size: 'M', ui: true, round: 1, question: '', shots: [], branch: '', size_of_change: '', runs: [], ...extra });
const project = () => ({
  id: 1, name: 'Падел Директор', settings: { hours: [10, 23], per_hour: 1, hold: 120, checks: 'just check', memory: '', paused: false }, waits: 'pace', thinking: false, attaches: true,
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
  await expect(page.locator('.ctl-card .ctl-who')).toHaveCSS('margin-left', '0px');
  const review = page.locator('.ctl-run', { hasText: 'Ревью дизайна' });
  await review.locator('.ctl-run-head').click();
  await expect(review).toContainText('нужно 16px');
  await expect(review).toContainText('Что делал агент: 2');
  await page.locator('.ctl-past-head').click();
  await expect(page.locator('.ctl-past')).toContainText('Хватает четырёх цифр');
  await expect(page.locator('.ctl-past figcaption')).toHaveText(['Как было', 'Как стало']);
  await page.locator('#ctl_queue .ctl-btn', { hasText: 'Не брать' }).click();
  await expect.poll(() => app.controllerActions.at(-1)).toEqual(['act', { id: 3, do: 'stop' }]);
  await page.locator('#ctl_say').fill('Добавь фильтр по клубу');
  await page.locator('#ctl_reply .sendbtn').click();
  await expect.poll(() => app.controllerActions.at(-1)).toEqual(['say', { project: 1, text: 'Добавь фильтр по клубу' }]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
});

for (const width of [390, 1280]) test(`what was asked and added since stands with every task (${width})`, async ({ app, page }) => {
  const one = project(), added = [{ n: 1, text: 'Добавь кнопку «Оплатить другой картой»', at: at - 600, files: [] }, { n: 3, text: 'Вот так это выглядит', at: at - 300, files: ['отказ банка на телефоне.png'] }];
  Object.assign(one.tasks[0], { body: 'Напоминайте игрокам о брони', added: [added[0]] });
  Object.assign(one.tasks[1], { body: 'Оплата не проходит, и непонятно почему', added });
  Object.assign(one.tasks[2], { body: 'Искать по четырём цифрам' });  // A computer on an earlier version sends no additions.
  app.controllers = [one];
  await app.open({ width, height: 844 });
  await page.evaluate(() => openController('1'));
  const card = page.locator('#ctl_now .ctl-card'), link = card.locator('.ctl-asked-link');
  await expect(link).toHaveText('Что просили+2');
  await expect(card.locator('.ctl-asked')).toHaveCount(0);
  await link.click();
  await expect(link).toHaveText('Скрыть просьбу');
  await expect(link).toHaveAttribute('aria-expanded', 'true');
  await expect(card.locator('.ctl-asked > li')).toHaveCount(3);
  await expect(card.locator('.ctl-asked > li').first()).toContainText('Просьба');
  await expect(card.locator('.ctl-asked > li').last()).toContainText('Дополнение 3');
  await expect(card.locator('.ctl-asked .ctl-sent')).toHaveText('отказ банка на телефоне.png');
  const queued = page.locator('#ctl_queue .ctl-task');
  await queued.locator('.ctl-asked-link').click();
  await expect(queued.locator('.ctl-asked')).toContainText('Дополнение 1');
  // On a phone the text is read before the buttons, on a wide screen under the row.
  const [text, button] = await Promise.all(['.ctl-asked', '.ctl-btn >> nth=0'].map(part => queued.locator(part).boundingBox()));
  expect(text.y < button.y).toBe(width === 390);
  await page.locator('.ctl-past-head').click();
  await expect(page.locator('.ctl-past .ctl-asked')).toContainText('Искать по четырём цифрам');
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
});

const SHOTS = ['before', 'mockup', 'after'].flatMap(kind => ['desktop', 'phone'].map(size => ({ kind, name: '1-panel-' + size })));
const shownPicture = page => page.locator('#viewer_img').evaluate(img => { const url = new URL(img.src);return url.pathname + ' ' + url.searchParams.get('id') + ' ' + url.searchParams.get('n'); });

test('a picture of a task opens over the page, each its own, without the mockups of a finished one @smoke', async ({ app, page }) => {
  const one = project();
  Object.assign(one.tasks[1], { shots: SHOTS.slice(0, 4) });
  Object.assign(one.tasks[2], { shots: SHOTS });
  app.controllers = [one];
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1'));
  await expect(page.locator('#ctl_now figcaption')).toHaveText(['Как было', 'Мокап']);
  await page.locator('.ctl-past-head').click();
  const shots = page.locator('.ctl-past .ctl-shot');
  await expect(shots).toHaveCount(4);
  for (const [i, n] of [0, 1, 4, 5].entries()) {
    await shots.nth(i).click();
    expect(await shownPicture(page)).toBe('/api/controller_shot 1 ' + n);
    await expect(page.locator('#viewer_caption')).toHaveText(`${i + 1} / 4 · ${i < 2 ? 'Как было' : 'Как стало'} · ${i % 2 ? 'Телефон' : 'Компьютер'}`);
    await page.locator('#viewer_close').click();
  }
  // WebKit gives a clicked button no focus: it is there first, as with a keyboard.
  await shots.nth(3).focus();
  await page.keyboard.press('Enter');
  await page.locator('#viewer_next').click();
  await expect(page.locator('#viewer_caption')).toHaveText('1 / 4 · Как было · Компьютер');
  // The page asks its server on, and what stands under the picture waits.
  const place = await shots.nth(3).evaluate(button => { button.dataset.same = 'yes';return button.getBoundingClientRect().top; });
  one.tasks[2].title = 'Другое название';
  await page.evaluate(() => { clearInterval(ctl.timer);return loadController(); });
  await expect(page.locator('#viewer')).toBeVisible();
  expect(await shownPicture(page)).toBe('/api/controller_shot 1 0');
  await page.keyboard.press('Escape');
  await expect(page.locator('#viewer')).toBeHidden();
  await expect(page.locator('.ctl-shot[data-same]')).toBeFocused();
  expect(await page.locator('.ctl-shot[data-same]').evaluate(button => button.getBoundingClientRect().top)).toBe(place);
  await page.evaluate(() => loadController());
  await expect(page.locator('.ctl-past')).toContainText('Другое название');
  expect(page.context().pages()).toHaveLength(1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
});

test('a small picture that did not load says so', async ({ app, page }) => {
  const one = project();
  Object.assign(one.tasks[1], { shots: SHOTS.slice(0, 1) });
  app.controllers = [one];
  await page.route('**/api/controller_shot?*', route => route.fulfill({ status: 404, json: { error: 'Запись не найдена' } }));
  await app.open({ width: 1280, height: 860 });
  await page.evaluate(() => openController('1'));
  await expect(page.locator('#ctl_now .ctl-shot')).toHaveText('Картинка недоступна');
  await page.locator('#ctl_now .ctl-shot').click();
  await expect(page.locator('#viewer_error')).toBeVisible();
});

test('a question waits for an answer, and the page returns to the project after a reload', async ({ app, page }) => {
  app.controllers = [project()];
  Object.assign(app.controllers[0].tasks[1], { state: 'asks', question: 'Какой банк?' });
  await app.open({ width: 1280, height: 860 });
  await page.locator('.ctl-row').click();
  await page.locator('.ctl-question textarea').fill('Любой');
  await page.locator('.ctl-question .sendbtn').click();
  await expect.poll(() => app.controllerActions.at(-1)).toEqual(['act', { id: 2, do: 'answer', text: 'Любой' }]);
  await page.reload();
  await expect(page.locator('#controller')).toBeVisible();
  await page.locator('.tab', { hasText: 'other' }).click();
  await expect(page.locator('#controller')).toBeHidden();
});

const file = (name, size = 2048) => ({ name, mimeType: name.endsWith('.png') ? 'image/png' : 'text/plain', buffer: Buffer.alloc(size, 1) });
const attach = async (page, field, files) => {
  const [chooser] = await Promise.all([page.waitForEvent('filechooser'), field.locator('.ctl-attach').click()]);
  await chooser.setFiles(files);
};

for (const width of [390, 1280]) test(`files go with a message to the project, with text and without (${width})`, async ({ app, page }) => {
  app.controllers = [project()];
  app.controllers[0].messages.push({ id: 4, who: 'owner', text: '', task: null, at: at - 900, files: ['отказ банка.png'] });
  await app.open({ width, height: 844 });
  await page.evaluate(() => openController('1'));
  if (width === 390) await page.locator('#ctl_tabs [data-tab=talk]').click();
  const field = page.locator('#ctl_reply .ctl-compose'), send = page.locator('#ctl_reply .sendbtn');
  await expect(field.locator('.ctl-attach')).toBeInViewport();
  await expect(field.locator('.micbtn')).toBeInViewport();
  await expect(page.locator('#ctl_talk .ctl-sent')).toContainText('отказ банка.png');
  await attach(page, field, [file('экран.png'), file('журнал.txt')]);
  await expect(field.locator('.ctl-file')).toHaveCount(2);
  await expect(field.locator('.ctl-file progress')).toHaveCount(0);
  await field.locator('.ctl-file', { hasText: 'экран.png' }).getByRole('button').click();
  await expect(field.locator('.ctl-file')).toHaveCount(1);
  await expect.poll(() => app.controllerActions.at(-1)?.[0]).toBe('discard');
  await send.click();
  await expect.poll(() => app.controllerActions.at(-1)).toEqual(['say', { project: 1, text: '', attachments: [{ attachment: '2'.padStart(32, '0') + '--file.txt', name: 'журнал.txt' }] }]);
  await expect(field.locator('.ctl-file')).toHaveCount(0);
  expect(app.uploads.map(upload => upload.project)).toEqual(['1', '1']);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
});

// Work longer than a phone's screen, and a conversation too.
const phoneWork = async (app, page) => {
  const one = project();
  one.tasks.push(...Array.from({ length: 12 }, (_, i) => task(20 + i, 'Сделанная задача ' + i, 'done', { stage: 'commit', finished: at - 9000, ships: true, runs: [run(40 + i, 'build', 'ok', 'codex', 'Готово')] })));
  one.messages = Array.from({ length: 40 }, (_, i) => ({ id: i + 1, who: 'owner', text: 'Сообщение ' + (i + 1), task: null, at: at - 900 + i }));
  app.controllers = [one];
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1'));
  await expect(page.locator('.ctl-past')).toHaveCount(13);
};

test('on a phone the field stands still under the work and covers nothing of it @smoke', async ({ app, page }) => {
  await phoneWork(app, page);
  const form = page.locator('#ctl_reply');
  await expect(page.locator('.ctl-reply')).toHaveCount(1);
  await expect(page.locator('#ctl_talk')).toBeHidden();
  for (const part of ['.ctl-attach', '#ctl_say', '.micbtn', '.sendbtn']) await expect(form.locator(part)).toBeInViewport({ ratio: 1 });
  const place = await form.boundingBox(), list = await page.locator('.ctl-work').boundingBox();
  expect(place.y + place.height).toBeLessThanOrEqual(844.5);
  expect(Math.abs(list.y + list.height - place.y)).toBeLessThan(1);
  await page.locator('.ctl-work').evaluate(box => { box.scrollTop = box.scrollHeight; });
  expect(await form.boundingBox()).toEqual(place);
  const last = page.locator('.ctl-past').last().getByRole('button', { name: 'Выкатить' }), button = await last.boundingBox();
  expect(button.y + button.height).toBeLessThanOrEqual(place.y);
  await last.click({ trial: true });
  await page.locator('#ctl_tabs [data-tab=talk]').click();
  expect(await form.boundingBox()).toEqual(place);
  await page.locator('#ctl_gear').click();
  await expect(form).toBeHidden();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
});

test('a message begun under the work keeps its text and files, and opens the conversation once it is sent', async ({ app, page }) => {
  await phoneWork(app, page);
  const field = page.locator('#ctl_reply .ctl-compose'), input = page.locator('#ctl_say'), view = page.locator('#controller'), send = page.locator('#ctl_reply .sendbtn');
  const tab = name => page.locator(`#ctl_tabs [data-tab=${name}]`).click();
  await input.fill('Поправь отступ');
  await attach(page, field, [file('экран.png')]);
  await tab('talk');
  await expect(input).toHaveValue('Поправь отступ');
  await expect(field.locator('.ctl-file')).toContainText('экран.png');
  await tab('work');
  await page.evaluate(() => {
    const event = new Event('paste', { bubbles: true, cancelable: true });
    Object.defineProperty(event, 'clipboardData', { value: { types: ['Files'], files: [new File(['x'], 'вставка.txt')], getData: () => '' } });
    document.body.dispatchEvent(event);
  });
  await expect(field.locator('.ctl-file')).toHaveCount(2);
  await expect(field.locator('.ctl-file progress')).toHaveCount(0);
  await expect(view).toHaveAttribute('data-tab', 'work');

  await page.route('**/api/controller_say', route => route.fulfill({ status: 400, json: { error: 'Нет места' } }), { times: 1 });
  await send.click();
  await expect(page.locator('#toast')).toContainText('Нет места');
  await expect(view).toHaveAttribute('data-tab', 'work');
  await expect(input).toHaveValue('Поправь отступ');
  await expect(field.locator('.ctl-file')).toHaveCount(2);

  await send.click();
  await expect(view).toHaveAttribute('data-tab', 'talk');
  await expect(input).toHaveValue('');
  await expect(field.locator('.ctl-file')).toHaveCount(0);
  expect(app.controllerActions.at(-1)[1].attachments).toHaveLength(2);
  expect(await page.locator('#ctl_talk').evaluate(box => box.scrollHeight - box.scrollTop - box.clientHeight)).toBeLessThanOrEqual(1);
});

test('an answer sent on a phone leaves the owner at the work, and an empty project keeps its button', async ({ app, page }) => {
  app.controllers = [project()];
  Object.assign(app.controllers[0].tasks[1], { state: 'asks', question: 'Какой банк?' });
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1'));
  await page.locator('.ctl-question textarea').fill('Любой');
  await page.locator('.ctl-question .sendbtn').click();
  await expect.poll(() => app.controllerActions.at(-1)?.[1].text).toBe('Любой');
  await expect(page.locator('.ctl-question textarea')).toHaveValue('');
  await expect(page.locator('#controller')).toHaveAttribute('data-tab', 'work');
  Object.assign(app.controllers[0], { repos: [], tasks: [] });
  await page.evaluate(() => loadController());
  await page.locator('.ctl-empty').getByRole('button', { name: 'Добавить репозиторий' }).click();
  await expect(page.locator('#ctl_form')).toBeVisible();
});

const asking = (extra = {}) => {
  const one = project();
  Object.assign(one.tasks[1], { state: 'asks', stage: 'architecture', question: 'Какой банк?', ...extra });
  return one;
};

for (const width of [320, 390, 900]) test(`under the work an open question has the only field and the only send button (${width}) @smoke`, async ({ app, page }) => {
  const one = asking();
  app.controllers = [one];
  await app.open({ width, height: 844 });
  await page.evaluate(() => openController('1'));
  const card = page.locator('.ctl-question'), field = card.locator('textarea'), fields = page.locator('#controller textarea:visible'), arrows = page.locator('#controller .sendbtn:visible');
  await expect(field).toBeVisible();
  await expect(fields).toHaveCount(1);
  await expect(arrows).toHaveCount(1);
  await expect(card.locator('.pri')).toHaveCount(0);
  // One row: paperclip, field, microphone, arrow.
  const row = await Promise.all(['.ctl-attach', 'textarea', '.micbtn', '.sendbtn'].map(part => card.locator(part).boundingBox()));
  row.slice(1).forEach((box, i) => { expect(box.x).toBeGreaterThan(row[i].x + row[i].width - 1);expect(Math.abs(box.y - row[i].y)).toBeLessThan(1); });
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  await expect(page.locator('#ctl_limits')).toBeVisible();
  await field.focus();
  await page.evaluate(() => document.body.classList.add('keyboard-open'));
  await expect(page.locator('.ctl-side')).toBeHidden();
  await page.evaluate(() => document.body.classList.remove('keyboard-open'));
  await expect(page.locator('.ctl-side')).toBeVisible();

  // The conversation is one tab away, with its own field.
  await page.locator('#ctl_tabs [data-tab=talk]').click();
  await expect(page.locator('#ctl_say')).toBeVisible();
  await expect(fields).toHaveCount(1);
  await page.locator('#ctl_tabs [data-tab=work]').click();
  await expect(page.locator('#ctl_say')).toBeHidden();

  await field.fill('Любой');
  await page.route('**/api/controller_act', async route => {
    Object.assign(one.tasks[1], { state: 'running', question: '' });
    await route.fallback();
  });
  await card.locator('.sendbtn').click();
  await expect(card).toHaveCount(0);
  await expect(page.locator('#controller')).toHaveAttribute('data-tab', 'work');
  await expect(page.locator('#ctl_say')).toBeVisible();
  await expect(arrows).toHaveCount(1);
  expect(app.controllerActions.at(-1)).toEqual(['act', { id: 2, do: 'answer', text: 'Любой' }]);
});

for (const extra of [{ stage: 'show' }, { stage: 'build', choice: 'local' }]) test(`a question answered with buttons leaves the conversation its field (${extra.stage})`, async ({ app, page }) => {
  app.controllers = [asking(extra)];
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1'));
  await expect(page.locator('.ctl-question .pri')).toBeVisible();
  await expect(page.locator('#ctl_say')).toBeVisible();
});

for (const width of [320, 390, 900]) test(`an answer and the pending conversation keep separate files (${width})`, async ({ app, page }) => {
  const one = project();
  app.controllers = [one];
  await app.open({ width, height: 844 });
  await page.evaluate(() => openController('1'));
  await expect(page.locator('.ctl-card')).toBeVisible();
  await page.locator('#ctl_say').fill('Поправь');
  await attach(page, page.locator('#ctl_reply .ctl-compose'), [file('draft.txt')]);
  await expect(page.locator('#ctl_reply .ctl-file')).toContainText('draft.txt');
  await expect(page.locator('#ctl_reply progress')).toHaveCount(0);
  await page.locator('#ctl_say').focus();
  Object.assign(one.tasks[1], { state: 'asks', stage: 'architecture', question: 'Какой банк?' });
  await page.evaluate(() => loadController());
  await expect(page.locator('.ctl-question textarea')).toBeVisible();
  await expect(page.locator('#ctl_say')).toBeFocused();
  await page.evaluate(() => { document.activeElement.blur();renderController(); });
  await expect(page.locator('#ctl_say')).toBeHidden();
  await page.locator('#ctl_tabs [data-tab=talk]').click();
  await expect(page.locator('#ctl_say')).toHaveValue('Поправь');
  await expect(page.locator('#ctl_reply .ctl-file')).toContainText('draft.txt');
  await page.locator('#ctl_tabs [data-tab=work]').click();
  const answer = page.locator('.ctl-question');
  await page.evaluate(() => {
    const event = new Event('paste', { bubbles: true, cancelable: true });
    Object.defineProperty(event, 'clipboardData', { value: { types: ['Files'], files: [new File(['x'], 'answer.txt')], getData: () => '' } });
    document.body.dispatchEvent(event);
  });
  await expect(answer.locator('.ctl-file')).toContainText('answer.txt');
  await expect(answer.locator('progress')).toHaveCount(0);
  await page.route('**/api/controller_act', async route => {
    Object.assign(one.tasks[1], { state: 'running', question: '' });
    await route.fallback();
  });
  await answer.locator('.sendbtn').click();
  await expect(page.locator('#ctl_say')).toBeVisible();
  await expect(page.locator('#ctl_say')).toHaveValue('Поправь');
  await expect(page.locator('#ctl_reply .ctl-file')).toContainText('draft.txt');
  expect(app.controllerActions.at(-1)[1].attachments.map(a => a.name)).toEqual(['answer.txt']);
});

test('a file pasted under the work goes to the answer in sight, and goes alone', async ({ app, page }) => {
  app.controllers = [asking()];
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1'));
  const card = page.locator('.ctl-question');
  await expect(card).toBeVisible();
  await page.evaluate(() => {
    const event = new Event('paste', { bubbles: true, cancelable: true });
    Object.defineProperty(event, 'clipboardData', { value: { types: ['Files'], files: [new File(['x'], 'вставка.txt')], getData: () => '' } });
    document.body.dispatchEvent(event);
  });
  await expect(card.locator('.ctl-file')).toContainText('вставка.txt');
  await expect(card.locator('.ctl-file progress')).toHaveCount(0);
  await card.locator('.sendbtn').click();
  await expect.poll(() => app.controllerActions.at(-1)?.[1]).toMatchObject({ id: 2, do: 'answer', text: '', attachments: [{ name: 'вставка.txt' }] });
  await expect(card.locator('.ctl-file')).toHaveCount(0);
});

test('on a wide screen the one field stays under the conversation, and sending changes no tab', async ({ app, page }) => {
  app.controllers = [project()];
  await app.open({ width: 1280, height: 860 });
  await page.evaluate(() => openController('1'));
  await expect(page.locator('.ctl-card')).toBeVisible();
  const [work, talk, form] = await Promise.all(['.ctl-work', '#ctl_talk', '.ctl-reply'].map(part => page.locator(part).boundingBox()));
  expect(form.x).toBeGreaterThanOrEqual(work.x + work.width);
  expect(Math.abs(form.y - talk.y - talk.height)).toBeLessThan(1);
  await page.locator('#ctl_say').fill('Сделай иконку');
  await page.locator('#ctl_reply .sendbtn').click();
  await expect.poll(() => app.controllerActions.at(-1)?.[0]).toBe('say');
  await expect(page.locator('#ctl_say')).toHaveValue('');
  await expect(page.locator('#controller')).toHaveAttribute('data-tab', 'work');
});

for (const width of [390, 1280]) test(`conversation follows new messages only at the end (${width})`, async ({ app, page }) => {
  app.controllers = [project()];
  app.controllers[0].messages = Array.from({ length: 40 }, (_, i) => ({ id: i + 1, who: i % 2 ? 'controller' : 'owner', text: 'Сообщение ' + (i + 1), task: null, at: at - 900 + i }));
  await app.open({ width, height: 844 });
  await page.evaluate(() => openController('1'));
  const tab = name => page.locator(`#ctl_tabs [data-tab=${name}]`).click();
  const talk = page.locator('#ctl_talk'), left = () => talk.evaluate(box => box.scrollHeight - box.scrollTop - box.clientHeight);
  await expect(page.locator('.ctl-doing')).toBeVisible();
  await tab('talk');
  expect(await left()).toBeLessThanOrEqual(1);
  expect(Math.round(await talk.evaluate(box => box.getBoundingClientRect().bottom - box.lastElementChild.getBoundingClientRect().bottom))).toBe(12);
  const append = async id => {
    app.controllers[0].messages.push({ id, who: 'owner', text: 'Новое ' + id, at });
    await page.evaluate(() => loadController());
    await expect(talk).toContainText('Новое ' + id);
  };
  await append(41);
  expect(await left()).toBeLessThanOrEqual(1);
  await talk.evaluate(box => { box.scrollTop = 80; });
  await append(42);
  expect(await talk.evaluate(box => box.scrollTop)).toBe(80);
  await page.evaluate(() => { ctl.signs.clear(); renderController(); });
  expect(await left()).toBeGreaterThan(100);
  await tab(width === 390 ? 'work' : 'watch');
  await tab('talk');
  expect(await left()).toBeLessThanOrEqual(1);
});

for (const width of [390, 1280]) test(`who thinks, who answered and who does a step are named (${width})`, async ({ app, page }) => {
  const one = project(), say = (id, extra) => ({ id, who: 'controller', text: 'Ответ ' + id, task: null, at: at - 900 + id, agent: '', model: '', ...extra });
  Object.assign(one, { thinking: true, thinker: { agent: 'claude', model: 'haiku' } });
  one.messages.push(say(4, { agent: 'codex', model: 'gpt-6-luna' }), say(5, { agent: 'codex' }), say(6), say(7, { agent: 'antigravity', model: 'gemini-' + 'verylongname'.repeat(8) }));
  Object.assign(one.tasks[1].runs.at(-1), { model: 'opus' });
  Object.assign(one.tasks[1].runs[3], { model: 'gpt-6-astra' });
  app.controllers = [one];
  await app.open({ width, height: 844 });
  await page.evaluate(() => openController('1'));
  const fits = async () => {
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
    for (const box of ['#ctl_talk', '.ctl-work']) expect(await page.locator(box).evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(0);
  };
  const card = page.locator('#ctl_now .ctl-doing');
  await expect(card.locator('b')).toHaveText('Claude Opus');
  await expect(card).toHaveAttribute('title', 'opus');
  await page.locator('.ctl-card .ctl-link').click();
  await expect(page.locator('.ctl-run', { hasText: 'Причина отказа показана' })).toContainText('Codex · GPT-6 Astra');
  await expect(page.locator('.ctl-run', { hasText: 'Проверки' }).first()).toContainText('Программа');
  await fits();
  if (width === 390) await page.locator('#ctl_tabs [data-tab=talk]').click();
  const waiting = page.locator('#ctl_talk .ctl-doing'), message = n => page.locator('#ctl_talk .ctl-msg').nth(n - 1);
  await expect(waiting.locator('b')).toHaveText('Claude Haiku');
  await expect(waiting).toContainText('думает…');
  await expect(message(4).locator('.ctl-by')).toContainText('Codex · GPT-6 Luna · ');
  await expect(message(5).locator('.ctl-by')).toHaveText(/^◎Codex · [^·]+$/);
  for (const n of [1, 2, 3, 6]) await expect(message(n).locator('.ctl-by')).toHaveCount(0);
  await fits();

  one.thinker = { agent: 'antigravity', model: 'gemini-helium-low' };
  await page.evaluate(() => loadController());
  await expect(waiting.locator('b')).toHaveText('Antigravity · Gemini Helium');
  delete one.thinker;  // A computer on an earlier version.
  await page.evaluate(() => loadController());
  await expect(waiting).toHaveCount(0);
  await expect(page.locator('#ctl_talk .ctl-msg').last()).toHaveText('Думает…');
});

test('the send arrow and the cross of a file look like those of a session',async ({ app, page }) => {
  app.controllers = [project()];
  await app.open({ width: 1280, height: 860 });
  await page.evaluate(() => openController('1'));
  const style = (selector, name) => page.locator(selector).evaluate((node, key) => getComputedStyle(node)[key], name);
  for (const button of ['#ctl_reply .sendbtn', '#b_send', '#quote_send']) expect(await style(button + ' svg', 'strokeWidth')).toBe('2.6px');
  await attach(page, page.locator('#ctl_reply .ctl-compose'), [file('журнал.txt')]);
  await expect(page.locator('#ctl_reply .ctl-file progress')).toHaveCount(0);
  const cross = '#ctl_reply .ctl-file button', color = await style(cross, 'color'), background = await style(cross, 'backgroundColor');
  await page.locator(cross).hover();
  await expect.poll(() => style(cross, 'color')).not.toBe(color);
  await expect.poll(() => style(cross, 'backgroundColor')).not.toBe(background);
});

test('a file that cannot go says why, and the eleventh is not taken', async ({ app, page }) => {
  app.controllers = [project()];
  await app.open({ width: 1280, height: 860 });
  await page.evaluate(() => openController('1'));
  const field = page.locator('#ctl_reply .ctl-compose');
  await attach(page, field, [file('пусто.txt', 0)]);
  await expect(field.locator('.ctl-file.error')).toContainText('файл пустой');
  // Two hundred megabytes are not made for a test: only the size is asked before sending.
  await page.evaluate(() => { const big = new File(['x'], 'видео.mov');Object.defineProperty(big, 'size', { value: 201 * 1024 * 1024 });return ctlAttach(ctlSayField(), [big]); });
  await expect(field.locator('.ctl-file.error', { hasText: 'видео.mov' })).toContainText('больше 200 МБ');
  expect(app.uploads).toEqual([]);
  await attach(page, field, Array.from({ length: 11 }, (_, i) => file(`n${i}.txt`)));
  await expect(page.locator('#toast')).toContainText('до 10 файлов');
  await expect(field.locator('.ctl-file:not(.error)')).toHaveCount(10);
});

for (const [width, tall] of [[390, 44], [1280, 40]]) test(`an empty field is as high as its buttons, and a reason is read whole (${width})`, async ({ app, page }) => {
  app.controllers = [project()];
  await app.open({ width, height: 844 });
  await page.evaluate(() => openController('1'));
  if (width === 390) await page.locator('#ctl_tabs [data-tab=talk]').click();
  const input = page.locator('#ctl_say'), height = async locator => (await locator.boundingBox()).height;
  expect(await height(input)).toBe(tall);
  expect(await height(page.locator('#ctl_reply .ctl-attach'))).toBe(tall);
  // The hint itself fits one line; measured as text, because a hint cut short does not widen the field.
  expect(await input.evaluate(node => {
    const style = getComputedStyle(node), pen = document.createElement('canvas').getContext('2d');
    pen.font = `${style.fontSize} ${style.fontFamily}`;
    return node.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) - pen.measureText(node.placeholder).width;
  })).toBeGreaterThanOrEqual(0);
  await input.fill('Д');
  expect(await height(input)).toBe(tall);
  await input.fill('Раз\nДва\nТри');
  expect(await height(input)).toBeGreaterThan(tall);
  await input.fill('');
  expect(await height(input)).toBe(tall);

  await page.route('**/api/upload_raw*', route => route.abort());
  await attach(page, page.locator('#ctl_reply .ctl-compose'), [file('журнал.txt')]);
  const row = page.locator('#ctl_reply .ctl-file.error'), reason = row.locator('small');
  await expect(reason).toHaveText('Не приложен: нет соединения');
  expect(await reason.evaluate(node => node.scrollWidth <= node.clientWidth && node.scrollHeight <= node.clientHeight)).toBe(true);
  expect(await height(row)).toBeGreaterThanOrEqual(48);
  if (width === 390) expect(await height(reason)).toBeGreaterThan(20);
  const [outer, inner] = [await row.boundingBox(), await row.locator('.ctl-file-text').boundingBox()];
  expect(inner.y - outer.y).toBeGreaterThanOrEqual(6);
  expect(outer.y + outer.height - inner.y - inner.height).toBeGreaterThanOrEqual(6);
});

test('an answer carries its own files, and a draft outlives a refusal and a reload', async ({ app, page }) => {
  app.controllers = [project()];
  Object.assign(app.controllers[0].tasks[1], { state: 'asks', question: 'Какой банк?' });
  await app.open({ width: 1280, height: 860 });
  await page.evaluate(() => openController('1'));
  const card = page.locator('.ctl-question');
  await attach(page, card, [file('письмо банка.txt')]);
  await expect(card.locator('.ctl-file progress')).toHaveCount(0);
  await card.locator('textarea').fill('Вот письмо');
  await page.route('**/api/controller_act', route => route.fulfill({ status: 400, json: { error: 'файл не найден; приложите его заново' } }), { times: 1 });
  await card.locator('.sendbtn').click();
  await expect(page.locator('#toast')).toContainText('Ответ не отправлен');
  await expect(card.locator('textarea')).toHaveValue('Вот письмо');
  await page.reload();
  await expect(card.locator('textarea')).toHaveValue('Вот письмо');
  await expect(card.locator('.ctl-file')).toContainText('письмо банка.txt');
  await expect(page.locator('#ctl_say')).toHaveValue('');
  await card.locator('.sendbtn').click();
  await expect.poll(() => app.controllerActions.at(-1)).toEqual(['act', { id: 2, do: 'answer', text: 'Вот письмо', attachments: [{ attachment: '1'.padStart(32, '0') + '--file.txt', name: 'письмо банка.txt' }] }]);
  await expect(card.locator('.ctl-file')).toHaveCount(0);
});

const COMMANDS = { trees: [], base: 'origin/main', show: '', card: '', note: '', commit: '', ship: 'just ship', setup: 'npm ci', checks: 'npm test' };
const offered = app => {
  app.controllerRepos = [{ name: 'club-site', path: '/home/test/projects/club-site', github: '', changed: at }, { name: 'demo', path: '/home/test/projects/demo', github: 'me/demo', changed: at }];
  app.controllerOffer = { repo: '', path: '/home/test/projects/demo', folder: '/home/test/projects/demo', there: true, described: true, name: 'Демо', about: 'О проекте', memory: 'Не спешить', settings: COMMANDS };
};

test('the plus offers a controller for a repository of this computer in one step @smoke', async ({ app, page }) => {
  offered(app);
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openNew());
  await expect(page.locator('#dlg_title')).toContainText('Создать');
  await expect(page.locator('#agsel')).toBeVisible();
  await page.locator('#n_kind').getByRole('button', { name: /Контроллер/ }).click();
  await expect(page.locator('#agsel')).toBeHidden();
  await expect(page.locator('#gh:visible, #n_skip:visible, #n_proj:visible, #n_source:visible')).toHaveCount(0);
  await page.locator('#n_lead .repo', { hasText: 'demo' }).click();
  await page.locator('#n_lead .ctl-one summary', { hasText: 'demo' }).click();
  await expect(page.locator('#n_lead .ctl-commands')).toBeVisible();
  await expect(page.locator('#n_lead .ctl-commands')).toContainText('just ship');
  await expect(page.locator('#dlg').getByLabel('Название проекта')).toHaveValue('Демо');
  expect(app.controllerActions).toEqual([]);
  app.controllers = [project()];
  await page.locator('#n_go').click();
  await expect.poll(() => app.controllerActions).toEqual([['project', { name: 'Демо' }], ['prepare', { project: 1, path: '/home/test/projects/demo', about: 'О проекте', memory: 'Не спешить', repo: COMMANDS }]]);
  await expect(page.locator('.ctl-card').first()).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  await page.evaluate(() => openNew());
  await expect(page.locator('#agsel')).toBeVisible();
  await expect(page.locator('#n_name')).toHaveValue('');
});

test('a name alone is enough, and the plus of a folder brings its repository', async ({ app, page }) => {
  offered(app);
  await app.open({ width: 1280, height: 860 });
  await page.evaluate(() => openNew({ path: '/home/test/projects/demo', project: 'demo' }));
  await page.locator('#n_kind [data-kind="lead"]').click();
  await expect(page.locator('#n_lead .repo[aria-checked=true]')).toContainText('demo');
  await page.locator('#n_kind [data-kind="agent"]').click();
  await expect(page.locator('#n_name')).toHaveValue('demo');
  await page.evaluate(() => { $('dlg').close();openNew(); });
  await page.locator('#n_kind [data-kind="lead"]').click();
  await page.locator('#n_name').fill('Падел');
  app.controllers = [{ ...project(), name: 'Падел', repos: [], tasks: [], messages: [] }];
  await page.locator('#n_go').click();
  await expect.poll(() => app.controllerActions).toEqual([['project', { name: 'Падел' }]]);
  await expect(page.locator('.ctl-empty')).toContainText('Добавьте репозитории');
});

test('more repositories join a project, with a check typed for one that has none', async ({ app, page }) => {
  offered(app);
  app.controllers = [project()];
  app.controllerOffer = { ...app.controllerOffer, repo: 'me/site', path: '', there: false, folder: '/home/test/projects/site', settings: { ...COMMANDS, checks: '' } };
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1', 'repos'));
  await expect(page.locator('.ctl-pick .repo')).toHaveText([/club-site.*добавлен/, /demo/, /me\/site/]);
  await expect(page.locator('.ctl-pick .repo').first()).toBeDisabled();
  await expect(page.locator('.ctl-pick .repo').first()).toHaveAttribute('aria-checked', 'true');
  const add = page.locator('.ctl-offer-do .pri'), card = page.locator('.ctl-one');
  await expect(add).toBeDisabled();
  await page.locator('.ctl-pick .repo', { hasText: 'me/site' }).click();
  await expect(add).toHaveText('Добавить и подготовить · 1');
  await expect(card.locator('.ctl-one-text small')).toHaveText('Нет команды проверки');
  await card.locator('summary').click();
  await expect(card).toContainText('/home/test/projects/site');
  await card.getByLabel('Команда проверки').fill('npm run check');
  await expect(card.locator('.ctl-one-text small')).toBeHidden();
  await add.click();
  await expect.poll(() => app.controllerActions).toEqual([['prepare', { project: 1, git: 'me/site', about: 'О проекте', memory: 'Не спешить', repo: { ...COMMANDS, checks: 'npm run check' } }]]);
  await expect(page.locator('.ctl-card').first()).toBeVisible();
});

const chosenRow = (page, name) => page.locator('.ctl-pick .repo', { hasText: name });
const openLead = async (app, page, size) => {
  await app.open(size);
  await page.evaluate(() => openNew());
  await page.locator('#n_kind [data-kind="lead"]').click();
};

for (const width of [390, 1280]) test(`several repositories are ticked, counted and taken back (${width})`, async ({ app, page }) => {
  offered(app);
  app.controllerOffer.settings = { ...COMMANDS, checks: '' };
  await openLead(app, page, { width, height: 844 });
  const go = page.locator('#n_go'), cards = page.locator('#n_lead .ctl-one'), head = page.locator('#n_lead .ctl-chosen-head');
  await expect(page.getByRole('checkbox', { name: /club-site/ })).not.toBeChecked();
  await expect(page.locator('#n_lead .ctl-box:visible')).toHaveCount(3);
  await expect(head).toHaveText('Выбрано: 0');
  await expect(go).toHaveText('Создать');
  const place = () => chosenRow(page, 'demo').evaluate(row => row.offsetTop), before = await place();
  await chosenRow(page, 'club-site').click();
  await expect(cards.locator('small').first()).toHaveText('Нет команды проверки');
  expect(await place()).toBe(before);
  await chosenRow(page, 'demo').click();
  await expect(head).toHaveText('Выбрано: 2');
  await expect(cards.locator('b')).toHaveText(['club-site', 'demo']);
  await expect(go).toHaveText('Создать · 2');
  if (width === 390) for (const target of [chosenRow(page, 'demo'), cards.locator('summary').first(), cards.locator('.ctl-drop').first()]) expect((await target.boundingBox()).height).toBeGreaterThanOrEqual(44);
  expect(await page.locator('#dlg .dlg-body').evaluate(body => body.scrollWidth - body.clientWidth)).toBeLessThanOrEqual(0);
  await page.getByRole('button', { name: 'Убрать club-site' }).click();
  await expect(chosenRow(page, 'club-site')).toHaveAttribute('aria-checked', 'false');
  await expect(cards.locator('b')).toHaveText(['demo']);
  await expect(page.getByRole('button', { name: 'Убрать demo' })).toBeFocused();
  await expect(go).toHaveText('Создать · 1');
});

test('what is ticked and typed survives a search, a late GitHub and a look at one agent', async ({ app, page }) => {
  offered(app);
  app.controllerOffer.settings = { ...COMMANDS, checks: '' };
  let answer;
  const late = new Promise(resolve => { answer = resolve; });
  await openLead(app, page, { width: 1280, height: 860 });
  await page.route('**/api/github/repos', async route => { await late;await route.fulfill({ json: { repos: [{ full_name: 'me/site', private: true, pushed_at: '2026-12-01T00:00:00Z', description: '' }] } }); });
  await page.evaluate(() => { $('dlg').close();openNew(); });
  await page.locator('#n_kind [data-kind="lead"]').click();
  await chosenRow(page, 'demo').click();
  const card = page.locator('#n_lead .ctl-one'), check = card.getByLabel('Команда проверки');
  await card.locator('summary').click();
  await check.fill('make te');
  answer();
  await expect(chosenRow(page, 'me/site')).toBeVisible();
  await expect(check).toBeFocused();
  await check.pressSequentially('st');
  await page.locator('#n_lead').getByLabel('Найти репозиторий').fill('club');
  await expect(chosenRow(page, 'demo')).toHaveCount(0);
  await expect(card.locator('b')).toHaveText('demo');
  await page.locator('#n_kind [data-kind="agent"]').click();
  await expect(page.locator('#n_go')).toHaveText('Создать');
  await expect(page.locator('#n_name')).toHaveValue('');
  await page.locator('#n_kind [data-kind="lead"]').click();
  await expect(page.locator('#n_go')).toHaveText('Создать · 1');
  await expect(page.locator('#n_name')).toHaveValue('Демо');
  await expect(check).toHaveValue('make test');
  await page.evaluate(() => { $('dlg').close();openNew(); });
  await page.locator('#n_kind [data-kind="lead"]').click();
  await expect(page.locator('#n_lead .ctl-chosen-head')).toHaveText('Выбрано: 0');
});

test('a late answer about a repository does not rename the session of one agent', async ({ app, page }) => {
  offered(app);
  let answer;
  const late = new Promise(resolve => { answer = resolve; });
  await openLead(app, page, { width: 1280, height: 860 });
  await page.route('**/api/controller_offer?*', async route => { await late;await route.fulfill({ json: app.controllerOffer }); });
  await chosenRow(page, 'demo').click();
  await expect(page.locator('#n_lead .ctl-one small')).toHaveText('Загружаю…');
  await page.locator('#n_kind [data-kind="agent"]').click();
  const answered = page.waitForResponse('**/api/controller_offer?*');
  answer();
  await (await answered).finished();
  await expect(page.locator('#n_lead .ctl-one summary')).toHaveCount(1);
  await expect(page.locator('#n_name')).toHaveValue('');
  await expect(page.locator('#n_go')).toHaveText('Создать');
});

test('a repository is ticked from the keyboard', async ({ app, page }) => {
  offered(app);
  await openLead(app, page, { width: 1280, height: 860 });
  const box = page.getByRole('checkbox', { name: /demo/ });
  await box.focus();
  await page.keyboard.press('Space');
  await expect(box).toBeChecked();
  await expect(box).toBeFocused();
  await page.keyboard.press('Space');
  await expect(box).not.toBeChecked();
});

test('one that could not be added stays ticked on the page of the new project, with the reason and its check', async ({ app, page }) => {
  offered(app);
  app.controllerOffer.settings = { ...COMMANDS, checks: '' };
  await page.route('**/api/controller_offer?*', route => {
    const folder = new URL(route.request().url()).searchParams.get('path');
    return route.fulfill({ json: { ...app.controllerOffer, path: folder, folder, name: folder.split('/').at(-1) } });
  });
  let refuse = true;
  await page.route('**/api/controller_prepare', route => refuse && route.request().postDataJSON().path.endsWith('/demo') ? route.fulfill({ status: 400, json: { error: 'Папка занята' } }) : route.fallback());
  await openLead(app, page, { width: 390, height: 844 });
  await chosenRow(page, 'club-site').click();
  await chosenRow(page, 'demo').click();
  const card = page.locator('.ctl-one', { hasText: 'demo' });
  await card.locator('summary').click();
  await card.getByLabel('Команда проверки').fill('make test');
  app.controllers = [project()];
  await page.locator('#n_go').click();
  const form = page.locator('#ctl_form'), left = form.locator('.ctl-one');
  await expect(left.locator('b')).toHaveText(['demo']);
  await expect(left.locator('small').first()).toHaveText('Папка занята');
  await expect(form.locator('.repo', { hasText: 'club-site' })).toBeDisabled();
  await left.locator('summary').click();
  await expect(left.getByLabel('Команда проверки')).toHaveValue('make test');
  refuse = false;
  await form.locator('.ctl-offer-do .pri').click();
  await expect.poll(() => app.controllerActions.at(-1)).toEqual(['prepare', expect.objectContaining({ project: 1, path: '/home/test/projects/demo', repo: { ...COMMANDS, checks: 'make test' } })]);
  await expect(form).toBeHidden();
});

test('an old page says so instead of showing the number of the new version', async ({ app, page }) => {
  await app.open({ width: 390, height: 844 });
  await page.locator('#msg').fill('черновик');
  app.revision = 'newer';
  await page.evaluate(() => checkInterfaceVersion());
  await expect(page.locator('#toast')).toContainText('Вышла новая версия');
  await expect(page.locator('#ver')).toHaveText('Обновить страницу');
});

const lent = (id, state, summary, local, extra = {}) => run(id, 'build', state, 'local', summary, { model: 'qwen4-alias', local: { name: 'Qwen4 80B Heretic Uncensored 256K (Q4_K_M)', computer: 'Игровой компьютер в офисе', end: 'done', mark: null, ...local }, ...extra });
const bad = (by, reason) => ({ by, reason, at: at - 600 });

for (const width of [390, 1280]) test(`the work of a local model is named, and a bad result stays marked (${width})`, async ({ app, page }) => {
  const one = project();
  Object.assign(one.tasks[1], { stage: 'build', runs: [lent(1, 'ok', 'Первая попытка', { mark: bad('program', 'checks') }), run(2, 'checks', 'changes', 'code', 'Упали 2 теста'), lent(3, 'running', '', { end: '' }, { round: 2, report: {} })] });
  Object.assign(one.tasks[2], { round: 2, runs: [lent(11, 'ok', 'Поиск работает', { mark: bad('program', 'review') }), run(12, 'code_review', 'changes', 'claude', 'Ищет не то'), lent(13, 'ok', 'Исправлено', {}, { round: 2 })] });
  app.controllers = [one];
  await app.open({ width, height: 844 });
  await page.evaluate(() => openController('1'));
  const fits = async () => {
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
    expect(await page.locator('.ctl-work').evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(0);
  };
  const doing = page.locator('#ctl_now .ctl-doing-local'), past = page.locator('.ctl-past');
  await expect(doing.locator('.ctl-doing b')).toHaveText('Локальная модель');
  await expect(doing.locator('.ctl-local')).toContainText('Qwen4 80B Heretic Uncensored 256K (Q4_K_M) · Игровой компьютер в офисе');
  await expect(doing.locator('.ctl-mark.bad')).toHaveText('Плохой результат · круг 1');
  await expect(past.locator('.ctl-past-head .ctl-mark.bad')).toHaveText('Плохой результат · круг 1');
  await fits();
  await past.locator('.ctl-past-head').click();
  const judge = past.locator('.ctl-judge');
  await expect(judge).toContainText('Ревью вернуло работу');
  await expect(judge).toContainText('замените эту модель на компьютере «Игровой компьютер в офисе»');
  await expect(past.locator('.ctl-run .ctl-mark.bad')).toHaveCount(1);
  await fits();
  await judge.getByRole('button', { name: 'Снять отметку' }).click();
  await expect.poll(() => app.controllerActions.at(-1)).toEqual(['act', { id: 1, do: 'mark', run: 11, bad: false }]);
  one.tasks[2].runs[0].local.mark = null;
  await page.evaluate(() => loadController());
  await expect(past.locator('.ctl-mark')).toHaveCount(0);
  // Without a mark the block is about the last work.
  await judge.getByRole('button', { name: 'Плохой результат' }).click();
  await expect.poll(() => app.controllerActions.at(-1)).toEqual(['act', { id: 1, do: 'mark', run: 13, bad: true }]);
  one.tasks[2].runs[2].local.mark = bad('owner', '');
  await page.evaluate(() => loadController());
  await expect(judge).toContainText('Отмечено вами');
  await judge.getByRole('button', { name: 'Локальные модели' }).click();
  await expect(page.locator('#settings_dlg')).toBeVisible();
});

test('a local model that did not start leaves two buttons, and a cloud agent only on a tap', async ({ app, page }) => {
  const one = project();
  Object.assign(one.tasks[1], { state: 'asks', stage: 'build', choice: 'local', round: 1, question: 'Локальная модель недоступна или занята.', runs: [lent(1, 'failed', 'Недоступна', { end: 'unavailable' })] });
  app.controllers = [one];
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1'));
  const question = page.locator('.ctl-question');
  await expect(question.getByRole('button')).toHaveText(['Попробовать ещё раз', 'Передать облачному агенту']);
  await expect(question.locator('textarea')).toHaveCount(0);
  await expect(question.locator('.ctl-mark')).toHaveText('Не запустилась');
  await expect(question.locator('.ctl-mark.bad')).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  await question.getByRole('button', { name: 'Передать облачному агенту' }).click();
  await expect.poll(() => app.controllerActions.at(-1)).toEqual(['act', { id: 2, do: 'cloud' }]);
  Object.assign(one.tasks[1], { choice: '', question: 'Какой банк?' });
  await page.evaluate(() => loadController());
  await expect(question.locator('textarea')).toHaveCount(1);
});

test('a failed command is run again with one button, and the rollout by itself is a switch', async ({ app, page }) => {
  const one = project();
  Object.assign(one.tasks[0], { state: 'asks', stage: 'show', question: 'Команда проекта не может работать на этом компьютере:\nno browser' });
  app.controllers = [one];
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1'));
  await expect(page.locator('.ctl-question textarea')).toHaveCount(0);
  await page.locator('.ctl-question').getByRole('button', { name: 'Попробовать ещё раз' }).click();
  await expect.poll(() => app.controllerActions.map(([name, body]) => [name, body.do])).toEqual([['act', 'answer']]);
  await page.evaluate(() => openController('1', 'settings'));
  await page.locator('.ctl-repo summary').first().click();
  await page.locator('.ctl-repo').first().getByLabel('Выкатывать сразу').check();
  await page.locator('#ctl_form').getByRole('button', { name: 'Сохранить' }).click();
  await expect.poll(() => app.controllerActions.find(([name]) => name === 'repo')?.[1].settings.auto).toBe('yes');
});

test('the board shows projects above the sessions', async ({ app, page }) => {
  app.controllers = [project()];
  await app.open({ width: 1280, height: 860 });
  await expect(page.locator('.ctl-row')).toContainText('Ревью · Клиент видит');
  await page.evaluate(() => setBoard(true));
  await expect(page.locator('#board_grid > section').first()).toContainText('Клиент видит, почему оплата не прошла');
  await page.locator('.ctl-tile').click();
  await expect(page.locator('#controller')).toBeVisible();
});

test('a project of another computer stands under it and is asked there', async ({ app, page }) => {
  const deck = 'a'.repeat(24), asked = [];
  await page.route('**/api/decks', route => route.fulfill({ json: { decks: [{ id: deck, name: 'Mac M5' }] } }));
  await page.route(`**/deck/${deck}/**`, route => {
    const url = new URL(route.request().url());asked.push(url.pathname.split('/').at(-1));
    if (url.pathname.endsWith('/controllers')) return route.fulfill({ json: { projects: [{ id: 1, name: 'DeckAway', counts: { asks: 1 } }] } });
    if (url.pathname.endsWith('/controller')) return route.fulfill({ json: { ...project(), name: 'DeckAway' } });
    if (url.pathname.endsWith('/sessions')) return route.fulfill({ json: { sessions: [] } });
    return route.fulfill({ json: { ok: true } });
  });
  app.controllers = [project()];
  await app.open({ width: 1280, height: 860 });
  await expect(page.locator('.ctl-row')).toHaveCount(2);
  const mac = page.locator('.ctl-row', { hasText: 'DeckAway' });
  await expect(mac).toContainText('ждёт вас');
  await mac.click();
  await page.locator('.ctl-past-head').click();
  await page.locator('.ctl-past .ctl-shot').last().click();
  expect(await shownPicture(page)).toBe(`/deck/${deck}/api/controller_shot 1 2`);
  await page.locator('#viewer_close').click();
  await page.locator('#ctl_say').fill('Сделай иконку');
  await page.locator('#ctl_reply .sendbtn').click();
  await expect.poll(() => asked).toContain('controller_say');
  // Nothing of one project stays on the page of another, also before its computer has answered.
  expect(await page.evaluate(() => { openController('1');return document.querySelectorAll('.ctl-card, .ctl-task, .ctl-past').length; })).toBe(0);
  expect(app.controllerActions).toEqual([]);
});

for (const width of [390, 1280]) {
  test(`a project's limits stay in place at ${width}px while its lists scroll, and its pencil is in the header`, async ({ app, page }) => {
    const one = project(), height = 700, phone = width < 761;
    one.tasks.push(...Array.from({ length: 20 }, (_, i) => task(20 + i, 'Задача в очереди ' + i, 'queued')));
    one.messages.push(...Array.from({ length: 40 }, (_, i) => ({ id: 10 + i, who: 'owner', text: 'Сообщение ' + i, task: null, at })));
    app.controllers = [one];
    await app.open({ width, height });
    const line = page.locator('#ctl_limits .session-status'), gear = page.locator('#ctl_gear');
    await expect(gear).toBeHidden();
    await showProjects(page);
    await page.locator('.ctl-row').click();
    await expect(line).toBeVisible();
    const place = await line.boundingBox();
    const stands = async () => expect(await line.boundingBox()).toEqual(place);
    expect(place.y + place.height).toBeLessThanOrEqual(height - 12);
    // The page's own content follows the header at once.
    const bar = await page.locator('main > .bar').boundingBox(), first = await page.locator(phone ? '#ctl_tabs' : '.ctl-work').boundingBox();
    expect(first.y - bar.y - bar.height).toBe(phone ? 0 : 12);

    expect(await page.locator('.ctl-work').evaluate(box => { box.scrollTop = 300;return box.scrollTop; })).toBe(300);
    await stands();
    if (phone) await page.locator('#ctl_tabs [data-tab=talk]').click();
    expect(await page.locator('#ctl_talk').evaluate(box => { box.scrollTop = 0;return box.scrollHeight > box.clientHeight; })).toBe(true);
    await stands();

    await gear.click();
    await expect(page.locator('#ctl_form')).toBeVisible();
    expect((await page.locator('#ctl_form').boundingBox()).y - bar.y - bar.height).toBe(12);
    await expect(gear).toHaveAttribute('aria-pressed', 'true');
    await gear.click();
    await expect(page.locator('#ctl_form')).toBeHidden();
    await expect(gear).toHaveAttribute('aria-pressed', 'false');
    await stands();
    await page.locator('#ctl_error').evaluate(node => { node.hidden = false; node.textContent = 'Ошибка'; });
    expect((await page.locator('#ctl_error').boundingBox()).y - bar.y - bar.height).toBe(12);
    await page.evaluate(() => setBoard(true));
    await expect(gear).toBeHidden();
  });
}

test('a project gives the line of its limits to the keyboard and keeps its name beside the pencil', async ({ app, page }) => {
  app.controllers = [project()];
  await app.open({ width: 390, height: 844 });
  await showProjects(page);
  await page.locator('.ctl-row').click();
  await expect(page.locator('#ctl_limits')).toBeVisible();
  // The name is read whole; only the words after it may be cut.
  expect(await page.locator('#board_title').evaluate(title => {
    const name = document.createRange();name.selectNode(title.firstChild);
    return name.getBoundingClientRect().right <= title.getBoundingClientRect().right;
  })).toBe(true);
  const last = await page.locator('#b_settings').boundingBox();
  expect(last.x + last.width).toBeLessThanOrEqual(390);
  await page.locator('#ctl_tabs [data-tab=talk]').click();
  await page.locator('#ctl_say').focus();
  await page.evaluate(() => {
    Object.defineProperty(window, 'visualViewport', { configurable: true, value: { height: 430, offsetTop: 0, scale: 1 } });
    fitViewport();
  });
  await expect(page.locator('#ctl_limits')).toBeHidden();
  const send = await page.locator('#ctl_reply .sendbtn').boundingBox();
  expect(send.y + send.height).toBeLessThanOrEqual(430);
  await page.evaluate(() => { window.visualViewport.height = 844;fitViewport(); });
  await expect(page.locator('#ctl_limits')).toBeVisible();
});

// Four subscriptions: more than a phone or the right column holds in one line.
const limits = (left = 70, extra = {}) => Object.fromEntries(['claude', 'codex', 'antigravity', 'kimi'].map((name, i) => [name, { windows: [{ label: 'неделя', percent: 100 - left + i, secs: 604800, resets_at: at + 3 * 86400 + 600 }], ...extra }]));
const inside = async (page, width) => {
  const line = await page.locator('#ctl_limits .session-status').boundingBox(), side = await page.locator('.ctl-side').boundingBox();
  expect(line.x).toBeGreaterThanOrEqual(side.x);
  expect(line.x + line.width).toBeLessThanOrEqual(side.x + side.width + 0.5);
  expect(line.y + line.height).toBeLessThanOrEqual(844);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
};

for (const width of [390, 1280]) test(`the limits line of sessions stands under a project's field (${width}) @smoke`, async ({ app, page }) => {
  app.controllers = [{ ...project(), usage: limits() }];
  app.usage = limits();
  await app.open({ width, height: 844 });
  const texts = box => page.locator(box + ' .quota-item').evaluateAll(items => items.map(item => [item.textContent, item.title, item.querySelector('.quota-percent').className]));
  await expect(page.locator('#send_state .quota-item')).toHaveCount(4);
  const session = await texts('#send_state');
  await page.evaluate(() => openController('1'));
  const line = page.locator('#ctl_limits .session-status'), more = line.locator('.quota-more'), shown = line.locator('.quota-item:visible');
  await expect(line).toBeVisible();
  expect(await texts('#ctl_limits')).toEqual(session);
  await expect(line.locator('.on')).toHaveCount(0);
  const field = await page.locator('#ctl_reply').boundingBox(), place = await line.boundingBox();
  expect(place.y - field.y - field.height).toBeGreaterThanOrEqual(8);
  expect(place.y - field.y - field.height).toBeLessThan(12);
  await inside(page, width);
  if (width === 390) {
    await page.locator('#ctl_tabs [data-tab=talk]').click();
    expect(await line.boundingBox()).toEqual(place);
  }

  const few = await shown.count();
  expect(few).toBeLessThan(4);
  await more.click();
  await expect(shown).toHaveCount(4);
  await inside(page, width);
  // New numbers make the line anew, and it stays unfolded.
  app.controllers[0].usage = limits(50);
  await page.evaluate(() => loadController());
  await expect(shown.first()).toContainText('50%');
  await expect(shown).toHaveCount(4);
  await expect(more).toHaveAttribute('aria-expanded', 'true');
  await more.click();
  await expect(shown).toHaveCount(few);
  await page.setViewportSize({ width: width === 390 ? 844 : 390, height: 844 });
  await expect(shown).toHaveCount(width === 390 ? 4 : 2);
  await page.setViewportSize({ width, height: 844 });
  await expect(shown).toHaveCount(few);
  await more.click();
  await expect(shown).toHaveCount(4);
});

test('a project without limits has no empty strip, and another project never shows the earlier numbers', async ({ app, page }) => {
  app.controllers = [{ ...project(), usage: {} }, { ...project(), id: 2, usage: limits(30) }];
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1'));
  await expect(page.locator('.ctl-card')).toBeVisible();
  const box = page.locator('#ctl_limits'), field = page.locator('#ctl_reply');
  await expect(box).toBeHidden();
  const low = await field.boundingBox();
  expect(low.y + low.height).toBe(844 - 12);
  app.controllers[0].usage = limits();
  await page.evaluate(() => loadController());
  await expect(box).toBeVisible();
  await box.locator('.quota-more').click();
  await page.evaluate(() => document.body.classList.add('keyboard-open'));
  await expect(box).toBeHidden();
  await page.evaluate(() => document.body.classList.remove('keyboard-open'));
  expect(await page.evaluate(() => { openController('2');return document.querySelectorAll('#ctl_limits .quota-item').length; })).toBe(0);
  await expect(box.locator('.quota-percent').first()).toHaveText('30%');
  await expect(box.locator('.quota-more')).toHaveAttribute('aria-expanded', 'false');
});

test('the limits are of the computer the project lives on, with its note that they are old', async ({ app, page }) => {
  const deck = 'a'.repeat(24);
  await page.route('**/api/decks', route => route.fulfill({ json: { decks: [{ id: deck, name: 'Mac M5' }] } }));
  await page.route(`**/deck/${deck}/**`, route => {
    const { pathname } = new URL(route.request().url());
    if (pathname.endsWith('/controllers')) return route.fulfill({ json: { projects: [{ id: 1, name: 'DeckAway', counts: {} }] } });
    if (pathname.endsWith('/controller')) return route.fulfill({ json: { ...project(), usage: limits(20, { stale: true }) } });
    return route.fulfill({ json: pathname.endsWith('/sessions') ? { sessions: [] } : { ok: true } });
  });
  app.usage = limits(90);
  await app.open({ width: 1280, height: 860 });
  await page.locator('.ctl-row', { hasText: 'DeckAway' }).click();
  const first = page.locator('#ctl_limits .quota-item').first();
  await expect(first).toContainText('20%');
  await expect(first).toHaveAttribute('title', /данные устарели/);
  await expect(page.locator('#send_state .quota-percent').first()).toHaveText('90%');
});

const local = (state, tokens_per_second = null) => ({ checked: true, model: { name: 'Qwen4 Flash-Next Heretic 256K', state, tokens_per_second } });
for (const width of [320, 390, 1280]) test(`the local model stands in the limits line and never folds (${width})`, async ({ app, page }) => {
  app.controllers = [{ ...project(), usage: limits(), local: local('generating', 41.6) }];
  await app.open({ width, height: 844 });
  await page.evaluate(() => openController('1'));
  const model = page.locator('#ctl_limits .quota-local'), shown = page.locator('#ctl_limits .quota-item:not(.quota-local):visible');
  await expect(model).toBeVisible();
  await expect(page.locator('#ctl_limits .session-status')).toHaveCount(1);
  await expect(model).toHaveAttribute('title', 'Qwen4 Flash-Next Heretic 256K · 42 ток/с');
  const few = await shown.count();
  expect(few).toBeGreaterThanOrEqual(1);
  // Whatever the model does, the limits beside it stay as they are and its words are read whole.
  for (const [state, rate, text] of [['generating', 0.4, 'ждёт ответа'], ['waiting', null, 'ждёт ответа'], ['busy', null, 'занята'], ['ready', null, 'готова'], ['unavailable', null, 'недоступна'], ['generating', 412.4, '412ток/с']]) {
    app.controllers[0].local = local(state, rate);
    await page.evaluate(() => loadController());
    await expect(model).toHaveText(text);
    await expect(model).toBeVisible();
    await expect(shown).toHaveCount(few);
    expect(await model.evaluate(item => [...item.querySelectorAll('.quota-state')].every(part => part.scrollWidth <= part.clientWidth))).toBe(true);
    await inside(page, width);
  }
  app.controllers[0].usage = {};
  await page.evaluate(() => loadController());
  await expect(page.locator('#ctl_limits .quota-item')).toHaveCount(1);
  await expect(model).toBeVisible();
  app.controllers[0].local = { checked: true, model: null };
  await page.evaluate(() => loadController());
  await expect(page.locator('#ctl_limits')).toBeHidden();
});

const several = (...tasks) => {
  const one = project(), repo = one.repos[0];
  one.repos = [{ ...repo, note: 'Сайт клуба' }, { ...repo, id: 2, name: 'padel-director', note: 'Приложение игроков' }, { ...repo, id: 3, name: 'padel-trainer-schedule-and-payments-bot', note: '' }, { ...repo, id: 4, name: 'far', deck: 'd1' }];
  one.tasks = tasks.map(item => ({ repo: 1, added: [], candidates: null, like: null, ...item }));
  return one;
};
const lastAct = app => app.controllerActions.filter(([name]) => name === 'act').at(-1)?.[1];

for (const width of [390, 1280]) test(`the owner chooses where a task goes, the likely place first (${width}) @smoke`, async ({ app, page }) => {
  app.controllers = [several(task(5, 'Рекомендации в разделе «Мои»', 'asks', { stage: 'place', choice: 'place', question: 'Куда её направить?', candidates: [2] }))];
  await app.open({ width, height: 844 });
  await page.evaluate(() => openController('1'));
  const card = page.locator('.ctl-card'), places = card.locator('.ctl-place');
  await expect(places.locator('b')).toHaveText(['padel-director', 'club-site', 'padel-trainer-schedule-and-payments-bot']);
  await expect(places.nth(2)).toContainText('Без описания');
  await expect(card.locator('.ctl-where')).toHaveCount(0);
  await expect(card.getByRole('button', { name: 'Не брать' })).toBeVisible();
  for (const place of await places.all()) expect((await place.boundingBox()).height).toBeGreaterThanOrEqual(width < 761 ? 44 : 40);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  await places.first().click();
  await expect.poll(() => lastAct(app)).toEqual({ id: 5, do: 'place', repo: 2 });
});

test('a place may be told in words', async ({ app, page }) => {
  app.controllers = [several(task(5, 'Рекомендации', 'asks', { stage: 'place', choice: 'place', question: 'Куда?' }))];
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1'));
  await page.locator('.ctl-question textarea').fill('В приложение');
  await expect(page.locator('#controller textarea:visible')).toHaveCount(1);
  await page.locator('.ctl-question').getByRole('button', { name: 'Отправить', exact: true }).click();
  await expect.poll(() => lastAct(app)).toEqual({ id: 5, do: 'answer', text: 'В приложение' });
});

test('an addition or a new task is one tap, and a finished task takes no addition', async ({ app, page }) => {
  const doubt = (id, open) => task(id, 'Красная кнопка', 'asks', { stage: 'place', choice: 'merge', question: 'Дополнение?', like: { id: 2, title: 'Синяя кнопка', open } });
  app.controllers = [several(doubt(6, false), doubt(5, true))];
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1'));
  await expect(page.locator('.ctl-place', { hasText: 'Дополнить задачу' })).toHaveCount(1);
  await expect(page.locator('.ctl-place', { hasText: 'Новая задача' })).toHaveCount(2);
  await page.locator('.ctl-place', { hasText: 'Дополнить задачу' }).click();
  await expect.poll(() => lastAct(app)).toEqual({ id: 5, do: 'merge' });
  await page.locator('.ctl-card').filter({ hasNotText: 'Дополнить задачу' }).locator('.ctl-place').click();
  await expect.poll(() => lastAct(app)).toEqual({ id: 6, do: 'new' });
});

const limited = (id, title, quiet, extra = {}) => task(id, title, 'asks', { stage: 'build', choice: 'limit', asked: 1, question: 'Лимит кончился у Claude и Codex, поэтому этот шаг сейчас взять некому.',
  limit: { quiet, agents: ['claude', 'codex'], tried: [], at: null }, runs: [run(1, 'architecture', 'ok', 'claude', 'План готов')], ...extra });
for (const width of [390, 1280]) test(`a task out of limits is started now or told to wait (${width}) @smoke`, async ({ app, page }) => {
  const one = several(limited(5, 'Напоминание о брони', false));
  app.controllers = [one];
  await app.open({ width, height: 844 });
  await page.evaluate(() => openController('1'));
  const card = page.locator('.ctl-card'), buttons = card.locator('.ctl-pair button');
  await expect(card).toHaveClass(/asks/);
  await expect(card).toContainText('Когда лимит вернётся, задача продолжится сама.');
  await expect(buttons).toHaveText(['Сделать сейчас', 'Ждать лимитов']);
  await expect(card.locator('textarea')).toHaveCount(0);
  const [reason, first, stages] = await Promise.all([card.locator('.ctl-limit'), buttons.first(), card.locator('.ctl-steps')].map(part => part.boundingBox()));
  expect(reason.y + reason.height).toBeLessThanOrEqual(first.y);
  expect(first.y + first.height).toBeLessThanOrEqual(stages.y);
  for (const button of await buttons.all()) expect((await button.boundingBox()).height).toBeGreaterThanOrEqual(width < 761 ? 44 : 40);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  // Words that do not fit beside each other put the second button under the first, never a second line into a button.
  const tall = (await buttons.first().boundingBox()).height;
  const say = words => buttons.evaluateAll((all, texts) => all.forEach((button, i) => { button.textContent = texts[i]; }), words);
  await say(['Attendre les limites encore', 'Attendre les limites encore']);
  const [upper, lower] = [await buttons.first().boundingBox(), await buttons.nth(1).boundingBox()];
  expect([upper.height, lower.height]).toEqual([tall, tall]);
  if (width < 761) expect(lower.y).toBeGreaterThanOrEqual(upper.y + upper.height);
  else expect(lower.y).toBe(upper.y);
  await say(['Сделать сейчас', 'Ждать лимитов']);
  await buttons.nth(1).click();
  await expect.poll(() => lastAct(app)).toEqual({ id: 5, do: 'wait' });
  one.tasks[0].limit.quiet = true;
  await page.evaluate(() => loadController());
  await expect(card).not.toHaveClass(/asks/);
  await expect(card).toContainText('Ждёт лимитов, продолжится сама');
  await expect(card).toContainText('Когда вернётся, пока неизвестно.');
  await expect(card.locator('.ctl-step.limit')).toHaveCount(1);
  await expect(buttons).toHaveText(['Сделать сейчас']);
  await buttons.click();
  await expect.poll(() => lastAct(app)).toEqual({ id: 5, do: 'now' });
});

test('a project that only waits for limits has a grey dot, a free one a green dot', async ({ app, page }) => {
  await app.open({ width: 1280, height: 844 });
  await page.route('**/api/controllers', route => route.fulfill({ json: { projects: [
    { id: 1, name: 'Клуб', counts: { limits: 1 }, now: { title: 'Напоминание', stage: 'build', question: '' } }, { id: 2, name: 'Склад', counts: {} }] } }));
  await page.evaluate(() => loadControllers());
  const row = name => page.locator('.ctl-row', { hasText: name });
  const colour = token => page.evaluate(name => {
    const probe = document.body.appendChild(document.createElement('i'));
    probe.style.color = `var(${name})`;
    const value = getComputedStyle(probe).color;
    probe.remove();
    return value;
  }, token);
  await expect(row('Клуб')).toContainText('ждёт лимитов');
  await expect(row('Клуб').locator('.dot')).toHaveCSS('background-color', await colour('--dim'));
  await expect(row('Склад').locator('.dot')).toHaveCSS('background-color', await colour('--ok'));
});

test('a failed start says who was tried, and a step without agents has one button and no field', async ({ app, page }) => {
  const tried = 'Сейчас пробовали Claude и Codex: лимит ещё не вернулся.';
  app.controllers = [several(limited(5, 'Пробовали', true, { question: tried, limit: { quiet: true, agents: ['claude', 'codex'], tried: ['claude', 'codex'], at: null } }),
    limited(6, 'Некому', false, { choice: 'again', limit: null, question: 'На этом компьютере нет агента' }))];
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1'));
  await expect(page.locator('.ctl-card', { hasText: 'Пробовали' })).toContainText(tried);
  const again = page.locator('.ctl-card', { hasText: 'Некому' });
  await expect(again.locator('.ctl-question button')).toHaveText(['Попробовать ещё раз']);
  await expect(again.locator('textarea')).toHaveCount(0);
  await again.locator('.ctl-question button').click();
  await expect.poll(() => lastAct(app)).toEqual({ id: 6, do: 'answer', text: 'Попробовать ещё раз' });
});

test('the repository stands on the card, in the queue and in the history, and an addition can be taken out', async ({ app, page }) => {
  const added = (n, text, split) => ({ n, text, files: [], at: at - 60, ...(split ? { split } : {}) });
  app.controllers = [several(task(8, 'Ждёт места', 'queued', { stage: 'place' }), task(7, 'Ждёт очереди', 'queued', { repo: 2 }),
    task(6, 'Идёт', 'running', { repo: 2, stage: 'build', runs: [run(1, 'build', 'running', 'codex', '')], added: [added(1, 'И красная'), added(2, 'И зелёная', true)] }),
    task(5, 'Готово', 'done', { stage: 'commit', finished: at - 60, runs: [run(2, 'build', 'ok', 'codex', 'Сделано')] }))];
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1'));
  await expect(page.locator('.ctl-card .ctl-where')).toHaveText('padel-director');
  await expect(page.locator('#ctl_queue .ctl-task', { hasText: 'Ждёт места' })).toContainText('репозиторий ещё не выбран');
  await expect(page.locator('#ctl_queue .ctl-task', { hasText: 'Ждёт очереди' })).toContainText('padel-director');
  await expect(page.locator('.ctl-past-head')).toContainText('club-site');
  await page.locator('.ctl-card .ctl-asked-link').click();
  const row = text => page.locator('.ctl-card .ctl-asked > li', { hasText: text });
  await expect(row('И зелёная')).toContainText('вынесено в отдельную задачу');
  await expect(row('И зелёная').locator('button')).toHaveCount(0);
  await row('И красная').getByRole('button', { name: 'Сделать отдельной задачей' }).click();
  await expect.poll(() => lastAct(app)).toEqual({ id: 6, do: 'split', added: 1 });
});

for (const stage of ['setup', 'trial']) test(`stopping ${stage} before rollout only cancels the rollout`, async ({ app, page }) => {
  app.controllers = [several(task(5, 'Поиск клиента', 'running', { stage, for_ship: true, copy: 'w2', runs: [run(1, stage, 'running', 'code', '')] }))];
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1'));
  await page.locator('.ctl-card').getByRole('button', { name: 'Отменить выкат' }).click();
  await expect(page.locator('#confirm_dlg')).toContainText('Отменить выкат?');
  await expect(page.locator('#confirm_text')).toHaveText('Задача вернётся в «Сделано». Выкатить её можно будет позже.');
  await expect(page.locator('#confirm_ok')).toHaveText('Отменить выкат');
  await page.locator('#confirm_ok').click();
  await expect.poll(() => lastAct(app)).toEqual({ id: 5, do: 'stop' });
});

for (const each of ['', 'yes']) test(`a repository keeps its fixed trees and its own commands (each=${each})`, async ({ app, page }) => {
  app.controllers = [project()];
  await app.open({ width: 1280, height: 860 });
  await page.locator('.ctl-row').click();
  await expect(page.locator('.ctl-card')).toBeVisible();
  await page.locator('#ctl_gear').click();
  await page.locator('.ctl-repo summary').click();
  await page.locator('.ctl-repo').getByLabel('Что здесь находится').fill(' Сайт клуба ');
  await page.locator('.ctl-repo').getByLabel('Постоянные рабочие деревья').fill('.claude/worktrees/w1\n.claude/worktrees/w2\n');
  await page.locator('.ctl-repo').getByLabel('Команда снимков').fill('just shots');
  const checkbox = page.locator('.ctl-repo').getByLabel('Запускать подготовку и в каждой временной копии');
  await expect(checkbox).not.toBeChecked();
  if (each) await checkbox.check();
  await page.locator('#ctl_form > .pri').click();
  await expect.poll(() => app.controllerActions.find(([action]) => action === 'repo')).toEqual(['repo', { id: 1, about: 'Сайт клуба', settings: { each, auto: '', trees: ['.claude/worktrees/w1', '.claude/worktrees/w2'], base: 'origin/main', show: 'just shots', card: '', note: '', commit: '', ship: '', setup: '', checks: '' } }]);
});

test('a planned task says whose end it waits for, and trouble says it is tried again', async ({ app, page }) => {
  const planned = (id, title, extra) => task(id, title, 'running', { stage: 'build', runs: [run(id, 'architecture', 'ok', 'claude', 'План готов')], ...extra });
  app.controllers = [several(planned(5, 'Напоминание о брони', { wait: { reason: 'model' }, behind: { id: 4, title: 'Галерея снимков задачи' } }), planned(6, 'Фильтр по семье', { pause: 1 }))];
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1'));
  const card = title => page.locator('.ctl-card', { hasText: title });
  await expect(card('Напоминание о брони').locator('.ctl-doing')).toHaveText('План готов. Начну писать код, когда закончится «Галерея снимков задачи»');
  await expect(card('Фильтр по семье').locator('.ctl-doing')).toHaveText('Сбой сети или Git. Попробую ещё раз сам.');
  await expect(page.locator('.ctl-card.asks')).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
});

test('Start now keeps the pressed button and confirms each dependency on a phone', async ({ app, page }) => {
  const one = project(), queued = one.tasks[0], calls = [];
  queued.wait = { reason: 'after', urgent: true, task: { id: 2, title: one.tasks[1].title } };
  app.controllers = [one];
  let finish;
  const pending = new Promise(resolve => { finish = resolve; });
  await page.route('**/api/controller_act', async route => {
    calls.push(route.request().postDataJSON());
    if (calls.length === 1) return route.fulfill({ json: { ok: false, task: { id: 5, title: 'Новая зависимость' } } });
    await pending;
    queued.state = 'running';
    await route.fulfill({ json: { ok: true } });
  });
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1'));
  const start = page.locator('#ctl_queue .go');
  await expect(page.locator('#ctl_queue')).toContainText(one.tasks[1].title);
  await start.tap();
  await expect(page.locator('#confirm_text')).toContainText(one.tasks[1].title);
  await page.locator('#confirm_dlg [value=cancel]').tap();
  expect(calls).toEqual([]);
  await start.scrollIntoViewIfNeeded();
  const box = await start.boundingBox();
  await page.mouse.move(box.x + 10, box.y + 10);
  await page.mouse.down();
  one.tasks[0].title += '!';
  await page.evaluate(() => loadController());
  await page.mouse.up();
  await page.locator('#confirm_ok').tap();
  await expect(page.locator('#confirm_text')).toContainText('Новая зависимость');
  expect(calls).toHaveLength(1);
  await page.locator('#confirm_ok').tap();
  await expect(start).toBeDisabled();
  await expect(start).toHaveText('Начинаю…');
  await start.evaluate(button => button.click());
  expect(calls).toEqual([2, 5].map(without => ({ id: 3, do: 'go', without })));
  finish();
  await expect(page.locator('#ctl_now')).toContainText(queued.title);
  await expect(start).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test('an older remote project can retry a failed start and explains the upgrade', async ({ app, page }) => {
  const deck = 'a'.repeat(24);
  let attempts = 0;
  await page.route('**/api/decks', route => route.fulfill({ json: { decks: [{ id: deck, name: 'Mac' }] } }));
  await page.route(`**/deck/${deck}/**`, route => {
    const { pathname } = new URL(route.request().url());
    if (pathname.endsWith('/controllers')) return route.fulfill({ json: { projects: [{ id: 1, name: 'Remote', counts: {} }] } });
    if (pathname.endsWith('/controller')) return route.fulfill({ json: project() });
    if (pathname.endsWith('/controller_act') && !attempts++) return route.abort();
    return route.fulfill({ json: { ok: true, sessions: [] } });
  });
  await app.open({ width: 390, height: 844 });
  await showProjects(page);
  await page.locator('.ctl-row', { hasText: 'Remote' }).click();
  const start = page.locator('#ctl_queue .go');
  await start.tap();
  await expect(page.getByText(/Не начато:/)).toBeVisible();
  await expect(start).toBeEnabled();
  await start.tap();
  await expect(page.getByText(/Если задача не начнётся/)).toBeVisible();
  await expect(page.locator('#toast')).toHaveClass(/\binfo\b/);
  expect(attempts).toBe(2);
});

for (const width of [390, 1280]) test('reviewed work by model at ' + width, async ({ app, page }) => {
  const one = project(), {runs, compare} = reviewedCode(at);
  one.tasks = [{...one.tasks.at(-1), runs}];
  app.controllers = [{...one, compare}];
  await app.open({ width, height: 844 });
  await page.evaluate(() => openController('1'));
  const work = page.locator('.ctl-work'), table = work.locator('.ctl-who');
  await expect(table).toContainText('возвратов: 1');
  await expect(table.locator('.ctl-maker').first()).toContainText('Проверки');
  await expect(table.locator('.ctl-maker').first()).not.toContainText('принято');
  await expect(table).toContainText('облачная, модель не указана');
  await expect(work.locator('.ctl-compare')).toHaveCSS('margin-bottom', '8px');
  await expect(table).toHaveCSS('margin-left', width === 390 ? '0px' : '36px');
  if (width === 390) {
    const grade = work.locator('.ctl-run-head.local > .ctl-grade');
    await expect(grade).toHaveCSS('align-items', 'flex-start');
    await expect(grade).toHaveCSS('text-align', 'left');
    await expect(grade).toHaveCSS('max-width', 'none');
  }
  await expect(work.locator('.ctl-compare-body')).toHaveCount(0);
  await work.locator('.ctl-compare button').click();
  await expect(work.locator('.ctl-share')).toHaveText(['0 из 1', '1 из 1']);
  expect(await work.evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(0);
});

test('a serious fault that stays is asked about with two buttons and a field for a hint', async ({ app, page }) => {
  const one = project();
  Object.assign(one.tasks[1], { state: 'asks', stage: 'build', choice: 'stuck', question: 'Код исправляли 4 раза, но серьёзная ошибка осталась. Исправлять дальше или принять как есть?\nПосле обрыва связи список записей остаётся пустым до обновления страницы.' });
  app.controllers = [one];
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1'));
  const question = page.locator('.ctl-question');
  await expect(question.locator('.ctl-choice').getByRole('button')).toHaveText(['Попробовать ещё раз', 'Принять как есть']);
  await expect(question.locator('textarea')).toHaveCount(1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  await question.getByRole('button', { name: 'Принять как есть' }).click();
  await expect.poll(() => app.controllerActions.at(-1)).toEqual(['act', { id: 2, do: 'accept' }]);
});

for (const width of [360,1280]) test('watchers share the conversation column and preserve drafts '+width, async ({app,page})=>{
  await page.setViewportSize({width,height:844});
  app.controllers=[{...project(),watchers:[],proposals:[]}];
  await app.open();await showProjects(page);await page.locator('.ctl-row').click();
  const tab=name=>page.locator('#ctl_tabs [data-tab='+name+']');
  await tab('talk').click();
  const input=page.locator('#ctl_reply textarea');
  await input.fill('draft');await tab('watch').click();
  await expect(input).toBeHidden();
  expect(await tab('watch').evaluate(node=>node.getBoundingClientRect().right<=innerWidth&&node.scrollWidth<=node.clientWidth)).toBe(true);
  await page.locator('.ctl-kind').filter({hasText:'Лог ошибок'}).click();
  await expect(page.locator('.ctl-periods [aria-checked=true]')).toContainText('30');
  await page.locator('.ctl-watch-form textarea').fill('alerts');
  await tab('talk').click();await expect(input).toHaveValue('draft');
  await tab('watch').click();await expect(page.locator('.ctl-watch-form textarea')).toHaveValue('alerts');
});

for (const action of ['click', 'Enter']) test(`a remote session replaces the project on the first ${action} and survives reload`, async ({ app, page }) => {
  const deck = 'a'.repeat(24);
  app.controllers = [project()];
  await page.route('**/api/decks', route => route.fulfill({ json: { decks: [{ id: deck, name: 'Mac' }] } }));
  await page.route(`**/deck/${deck}/**`, route => {
    const path = new URL(route.request().url()).pathname;
    const sessions = [app.sessions[0], { ...app.sessions[1], name: 'booking', preview: 'Booking output' }];
    return route.fulfill({ json: path.endsWith('/sessions') ? { sessions } : { projects: [] } });
  });
  await app.open();
  await showProjects(page);
  await page.locator('.ctl-row').click();
  await expect(page.locator('#controller')).toBeVisible();
  await showProjects(page);
  const row = page.locator('.tab.remote').filter({ hasText: 'booking' });
  if (action === 'click') await row.click();
  else await row.press('Enter');
  await expect(page.locator('#controller')).toBeHidden();
  await expect(page.locator('#title b')).toHaveText('booking');
  await page.reload();
  await expect(page.locator('#title b')).toHaveText('booking');
  await expect(page.locator('#controller')).toBeHidden();
});

for (const width of [390, 900, 1280]) test(`stage motion and short conversation spacing (${width})`, async ({ app, page }) => {
  const one = project();
  one.messages.length = 2;
  one.watchers = [];
  app.controllers = [one];
  await app.open({ width, height: 844 });
  await page.evaluate(() => openController('1'));
  const dot = page.locator('.ctl-step.running .ctl-dot');
  await expect(dot).toBeVisible();
  const motion = () => dot.evaluate(node => ['::before', '::after'].map(p => getComputedStyle(node, p).animationName));
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  expect(await motion()).toEqual(['spin', 'pulse']);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  expect(await motion()).toEqual(['none', 'none']);
  const positions = () => page.locator('#watch-task-2 .ctl-step .ctl-dot').evaluateAll(nodes => nodes.map(n => n.getBoundingClientRect().x));
  if (width === 390) {
    const labels = page.locator('#watch-task-2 .ctl-step-name');
    await expect(labels).toHaveCount(5);
    expect(await labels.evaluateAll(nodes => nodes.filter(n =>
      n.offsetHeight > Math.ceil(parseFloat(getComputedStyle(n).lineHeight))).map(n => n.textContent))).toEqual([]);
  }
  const active = await positions();
  one.tasks[1].pause = 1;
  await page.evaluate(() => loadController());
  await expect(page.locator('.ctl-step.wait')).toBeVisible();
  await expect(page.locator('.ctl-card .ctl-doing b')).toHaveCount(0);
  expect(await positions()).toEqual(active);
  for (const [tab, selector] of [['talk', '#ctl_talk'], ['watch', '.ctl-watchers.blank']]) {
    await page.locator('#ctl_tabs [data-tab=' + tab + ']').click();
    const first = page.locator(selector + ' > :first-child');
    await expect(first).toBeVisible();
    expect(await first.evaluate(el => el.getBoundingClientRect().top - document.querySelector('#ctl_tabs').getBoundingClientRect().bottom)).toBe(12);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  }
});

for (const width of [390, 1280]) test('watcher validation uses hint typography at ' + width, async ({ app, page }) => {
  app.controllers = [{ ...project(), watchers: [] }];
  await app.open({ width, height: 844 });
  await page.evaluate(() => openController('1'));
  await page.locator('#ctl_tabs [data-tab=watch]').click();
  await page.locator('.ctl-kind', { hasText: 'Разговор' }).click();
  await page.locator('.ctl-watch-save .pri').click();
  const hints = page.locator('.ctl-required');
  await expect(hints).toHaveCount(2);
  for (const hint of await hints.all()) {
    await expect(hint).toHaveCSS('font-size', width === 390 ? '13px' : '12px');
    await expect(hint).toHaveCSS('line-height', '18px');
  }
});

test('both project composers fit the simulated keyboard viewport', async ({ app, page }) => {
  app.controllers = [asking()];
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openController('1'));
  for (const selector of ['.ctl-question', '#ctl_reply']) {
    if (selector === '#ctl_reply') await page.locator('#ctl_tabs [data-tab=talk]').click();
    const box = page.locator(selector), input = box.locator('textarea'), send = box.locator('.sendbtn');
    await input.fill('Текст');
    await page.evaluate(() => {
      Object.defineProperty(window, 'visualViewport', { configurable: true, value: { height: 430, offsetTop: 0, scale: 1 } });
      fitViewport();
    });
    for (const element of [input, send]) {
      await expect.poll(() => element.evaluate(node => {
        const rect = node.getBoundingClientRect();
        return rect.top >= 0 && rect.bottom <= 430 && node.contains(document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2));
      })).toBe(true);
      await element.click({ trial: true });
    }
    await page.evaluate(() => { window.visualViewport.height = 844;fitViewport(); });
    await expect(page.locator('#ctl_limits')).toBeVisible();
  }
});

for (const width of [390, 1280]) test(`sent controller pictures open and files download (${width})`, async ({ app, page }) => {
  app.controllers = [project()];
  const files = ['Снимок экрана.png', 'договор.pdf', 'old.zip'];
  app.controllers[0].messages.push({ id: 8, who: 'owner', text: 'Вот', at, files,
    kept: files.map((name, n) => ({ name, size: 2048, image: n === 0, there: n !== 2 })) });
  await app.open({ width, height: 844 });
  await page.evaluate(() => openController('1'));
  if (width === 390) await page.locator('#ctl_tabs [data-tab=talk]').click();
  await page.locator('.ctl-pic').click();
  await expect(page.locator('#viewer_caption')).toHaveText(files[0]);
  await page.locator('#viewer_close').click();
  await expect(page.locator('a.ctl-got')).toHaveAttribute('href', '/api/controller_file?id=8&n=1&download=1');
  await expect(page.locator('.ctl-got.gone')).toContainText('Файла уже нет');
});

for (const [width,height] of [[761,844],[900,844],[844,390]]) {
  test('compact project keeps three tabs at ' + width, async ({ app, page }) => {
    app.controllers = [project()];
    await app.open({ width, height });
    await page.locator('.ctl-row').click();
    await expect(page.locator('#ctl_body #ctl_tabs button:visible')).toHaveCount(3);
    await expect(page.locator('#project_resizer')).toBeHidden();
    await page.locator('#ctl_tabs [data-tab=watch]').click();
    await expect(page.locator('#ctl_watch')).toBeVisible();
    await expect(page.locator('.ctl-work')).toBeHidden();
  });
}

for (const width of [1001, 1280, 1440, 1920]) {
  for (const expanded of [false, true]) test('desktop watcher tab stays in view at ' + width + (expanded ? ' with wide dock' : ''), async ({ app, page }) => {
    const p = project();
    Object.assign(p.tasks[1], { state: 'asks', question: 'Какой банк?' });
    app.controllers = [{ ...p, watchers: [], proposals: [] }];
    await page.addInitScript(wide => {
      if (window !== top) return;
      localStorage.setItem('cc.project', 'files');
      if (wide) localStorage.setItem('cc.project-w', '1100');
      localStorage.setItem('cc.theme', wide ? 'dark' : 'light');
    }, expanded);
    await page.route('**/api/files?*', route => route.fulfill({ json: {
      path: '/work', home: '/work', entries: [{ name: 'note.txt', dir: false, size: 4 }]
    } }));
    await page.route('**/api/file?*', route => route.fulfill({ json: { path: '/work/note.txt', content: 'Note', hash: 'original' } }));
    await app.open({ width });
    const dock = page.locator('#project_dlg.docked[open]');
    await expect(dock).toBeVisible();
    const pane = page.locator('#right_pane');
    let savedWidth = (await pane.boundingBox()).width;
    await dock.locator('.files-row').filter({ hasText: 'note.txt' }).click();
    await dock.getByRole('button', { name: 'Изменить', exact: true }).click();
    await dock.locator('.files-text').fill('Unsaved');
    await page.locator('.ctl-row').click();
    await expect(page.locator('.ctl-question')).toContainText('Какой банк?');
    const watch = page.locator('#ctl_tabs [data-tab=watch]');
    const inView = () => watch.evaluate(button => {
      const r = button.getBoundingClientRect();
      return !scrollX && !scrollY && r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight &&
        button.scrollWidth <= button.clientWidth && button.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
    });
    expect(await inView()).toBe(true);
    const rect = await pane.boundingBox();
    expect(rect.y).toBe(0);
    expect(rect.x + rect.width).toBeCloseTo(width);
    expect((await pane.locator('#ctl_tabs').boundingBox()).height).toBe(44);
    const work = await page.locator('.ctl-work').boundingBox();
    expect(work.width).toBeGreaterThanOrEqual(300);
    expect(work.x + work.width).toBeLessThanOrEqual(rect.x);
    if (!expanded && width >= 1280) expect(rect.width).toBe(savedWidth);
    const edge = pane.locator('#project_resizer');
    if (expanded && width < 1920) {
      await edge.click();
      const { x, y } = await edge.boundingBox();
      await page.mouse.move(x + 3, y + 100);
      await page.mouse.down();
      await page.mouse.move(x + 40, y + 100);
      await page.mouse.move(x - 40, y + 100);
      await page.mouse.up();
      await edge.press('ArrowLeft');
      expect(await page.evaluate(() => localStorage.getItem('cc.project-w'))).toBe('1100');
    } else if (width === 1920) {
      await edge.press('ArrowRight');
      savedWidth = Math.round(rect.width - 16);
      expect((await pane.boundingBox()).width).toBe(savedWidth);
    }
    await expect(dock).toBeHidden();
    await expect(page.locator('.ctl-work')).toBeVisible();
    await watch.click();
    await expect(page.locator('.ctl-watchers.blank')).toBeVisible();
    expect(await inView()).toBe(true);
    await page.locator('#tabs [data-session="tmux"]').click();
    await expect(dock).toBeVisible();
    expect((await pane.boundingBox()).width).toBe(savedWidth);
    await expect(dock.locator('.files-text')).toHaveValue('Unsaved');
  });
}

for (const [label, body] of [['Файлы проекта', '#files_body'], ['История изменений', '#git_body']]) {
  test('desktop project palette returns to the session for ' + label, async ({ app, page }) => {
    app.controllers = [project()];
    await app.open({ width: 1280 });
    await page.locator('.ctl-row').click();
    await expect(page.locator('#ctl_tabs')).toBeVisible();
    await page.keyboard.press('Control+k');
    await page.locator('#palette_q').fill(label);
    await page.locator('#palette_list button').filter({ hasText: label }).click();
    await expect(page.locator('#controller')).toBeHidden();
    await expect(page.locator('#project_dlg.docked ' + body)).toBeVisible();
  });
}

test('missing ship command shows discovery in rollout and releases old branches', async ({ app, page }) => {
  const one=project();
  one.tasks=[
    task(2,'Найти способ выката','running',{repo:1,stage:'rollout',size:'S',ui:false,ships:true,rollout:true,
      runs:[run(1,'commit','ok','code',''),run(2,'rollout','running','claude','')]}),
    task(1,'Старая готовая задача','done',{repo:1,stage:'commit',size:'S',ui:false,ships:true,rollout:true,
      branch:'deckaway/task-1',finished:at-100,runs:[run(3,'commit','ok','code','')]})
  ];
  app.controllers=[one];
  await app.open();await showProjects(page);await page.locator('.ctl-row').click();
  await expect(page.locator('.ctl-doing')).toContainText('выбирает способ выката');
  await expect(page.locator('.ctl-card .ctl-step.running')).toContainText('Выкат');
  await page.locator('.ctl-past-head').click();
  const button=page.locator('.ctl-past').getByRole('button',{name:'Выкатить',exact:true});
  await expect(button).toBeVisible();
  await page.screenshot({path:require('node:path').resolve('test-results/rollout.png'),fullPage:true});
  await button.click();await page.locator('#confirm_ok').click();
  await expect.poll(()=>lastAct(app)).toEqual({id:1,do:'ship'});
});

test('a project can start with a message and show its local folder', async ({app,page}) => {
  app.controllers = [{...project(),folders:true,repos:[],tasks:[],messages:[]}];
  await app.open({width:1280,height:860});
  await page.locator('.ctl-row').click();
  await expect(page.locator('.ctl-empty')).toContainText('Напишите, что нужно сделать');
  await expect(page.locator('.ctl-empty .pri')).toHaveCount(0);
  await expect(page.locator('#ctl_say')).toHaveAttribute('placeholder','Что сделать?');
  await page.locator('#ctl_gear').click();
  await expect(page.locator('.ctl-own')).toContainText('Появится при первой задаче');
  await expect(page.locator('.ctl-own textarea')).toHaveCount(0);
});

test('project folder settings have a path and description only', async ({app,page}) => {
  app.controllers = [{...project(),folders:true,repos:[{id:7,own:true,ready:true,path:'/home/test/Мои заметки',name:'Мои заметки',note:'Notes'}],tasks:[],messages:[]}];
  await app.open({width:1280,height:860});
  await page.locator('.ctl-row').click();
  await expect(page.locator('.ctl-empty')).toBeVisible();
  await page.locator('#ctl_gear').click();
  await expect(page.locator('.ctl-own')).toContainText('/home/test/Мои заметки');
  await expect(page.locator('.ctl-own textarea')).toHaveValue('Notes');
  await expect(page.locator('.ctl-own textarea + small.ctl-dim')).toHaveText('По этому описанию контроллер решает, куда направить задачу.');
  await expect(page.locator('.ctl-repo')).toHaveCount(0);
});
