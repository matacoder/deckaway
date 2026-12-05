const { test, expect, session } = require('./fixtures');

const decision = (id, extra = {}) => ({ id, session: 'demo', key: 'k-' + id, question: 'Добавить индекс сейчас или после релиза, когда нагрузка спадёт?',
  context: 'Запрос списка заказов идёт 4 с. Индекс строится 10 минут и блокирует запись.', options: ['Сейчас', 'После релиза'],
  status: 'open', answer: '', asked: 1800000000, sent: null, folder: '/home/demo/p', live: true, title: 'demo', ...extra });

test('questions from agents are answered and sent from the side panel on a phone @smoke', async ({ app, page }) => {
  app.sessions = [session('demo', { agent: 'claude', decisions: 2 })];
  app.decisions = [decision('a'), decision('b', { options: [] })];
  await app.open({ width: 390, height: 844, active: 'demo' });
  await page.evaluate(() => openProject('decisions'));
  const cards = page.locator('#decisions_body .dec-card');
  await expect(cards).toHaveCount(2);
  const body = page.locator('#decisions_body');
  expect(await body.evaluate(e => e.scrollWidth <= e.clientWidth)).toBe(true);
  // iOS zooms into a field under 16 px.
  expect(await cards.first().locator('textarea').evaluate(e => parseFloat(getComputedStyle(e).fontSize))).toBeGreaterThanOrEqual(16);
  await cards.first().getByRole('button', { name: 'После релиза' }).click();
  await cards.nth(1).locator('textarea').fill('Не сейчас');
  await page.locator('#decisions_body .dec-footer button').click();
  await expect.poll(() => app.decisionSends).toEqual([['a', 'b']]);
  await expect(page.locator('#decisions_body .dec-card.sent')).toHaveCount(2);
});

test('the folder path in Files has a line of its own above its buttons', async ({ app, page }) => {
  app.sessions = [session('demo', { agent: 'claude' })];
  await app.open({ width: 390, height: 844, active: 'demo' });
  await page.evaluate(() => {
    files.session = active; files.listing = { path: '/home/demo/projects/agent-deck/frontend', home: '/home/demo', parent: '/home/demo/projects/agent-deck',
      entries: [{ name: 'app.js', dir: false, size: 10 }] };
    $('project_dlg').open || openProject('files'); files.session = active; renderFiles();
  });
  const crumbs = await page.locator('#files_body .files-crumbs').boundingBox(), up = await page.locator('#files_body .files-up').first().boundingBox();
  expect(crumbs.y + crumbs.height).toBeLessThanOrEqual(up.y + 1);
});

test('addresses in a question open as links; the rest stays plain text', async ({ app, page }) => {
  app.sessions = [session('demo', { agent: 'claude', decisions: 1 })];
  app.decisions = [decision('a', { question: 'Выкладываем?', context: 'Бронь — http://100.68.39.62:8830/pav/booking.html?view=time, «Как» — http://100.68.39.62:8831/how.html. <b>x</b>' })];
  await app.open({ width: 390, height: 844, active: 'demo' });
  await page.evaluate(() => openProject('decisions'));
  const links = page.locator('#decisions_body .dec-ctx a');
  await expect(links).toHaveCount(2);
  expect(await links.evaluateAll(a => a.map(x => [x.href, x.target, x.textContent]))).toEqual([
    ['http://100.68.39.62:8830/pav/booking.html?view=time', '_blank', 'http://100.68.39.62:8830/pav/booking.html?view=time'],
    ['http://100.68.39.62:8831/how.html', '_blank', 'http://100.68.39.62:8831/how.html']]);
  await expect(page.locator('#decisions_body .dec-ctx')).toContainText('how.html. <b>x</b>');
  await expect(page.locator('#decisions_body .dec-ctx b')).toHaveCount(0);
  if (process.env.SHOT_DIR) await page.locator('#decisions_body .dec-card').screenshot({ path: process.env.SHOT_DIR + '/decision-links.png' });
});

test('an agent asking for a secret gets it pasted from its card; the value never shows as text', async ({ app, page }) => {
  app.sessions = [session('demo', { agent: 'claude', decisions: 1 })];
  app.decisions = [decision('s', { key: 'secret.DB_URL', question: 'DB_URL: give this secret to session demo?', context: 'e2e against staging', options: [] })];
  await app.open({ width: 390, height: 844, active: 'demo' });
  await page.evaluate(() => openProject('decisions'));
  const card = page.locator('#decisions_body .dec-card');
  await expect(card.locator('.dec-q')).toHaveText('Агент просит секрет DB_URL');
  await expect(card).toContainText('DB_URL нет на других компьютерах');
  await expect(card.locator('textarea')).toHaveCount(0);
  const field = card.locator('input[type=password]');
  await field.fill('postgres://secret');
  if (process.env.SHOT_DIR) await card.screenshot({ path: process.env.SHOT_DIR + '/secret-card.png' });
  await card.getByRole('button', { name: 'Дать' }).click();
  await expect.poll(() => app.vaultActions).toEqual([{ path: '/api/vault_grant', body: { deck: '', id: 's', name: 'DB_URL', source: '', value: 'postgres://secret' } }]);
  await expect(page.locator('#decisions_body')).not.toContainText('postgres://secret');
});

test('secrets in Settings are names only; a value is typed once and removed by name', async ({ app, page }) => {
  app.vault = ['OPENAI_API_KEY'];
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openSettings('agents'));
  const card = page.locator('[data-card=vault]');
  await expect(card.locator('.vault-row code')).toHaveText(['OPENAI_API_KEY']);
  await card.locator('#vault_name').fill('1BAD');
  await card.locator('#vault_value').fill('x');
  await card.getByRole('button', { name: 'Сохранить' }).click();
  expect(app.vaultActions || []).toEqual([]);
  await card.locator('#vault_name').fill('DB_URL');
  await card.getByRole('button', { name: 'Сохранить' }).click();
  await expect(card.locator('.vault-row code')).toHaveText(['DB_URL', 'OPENAI_API_KEY']);
  await expect(card.locator('#vault_value')).toHaveValue('');
  if (process.env.SHOT_DIR) await card.screenshot({ path: process.env.SHOT_DIR + '/vault-settings.png' });
});
