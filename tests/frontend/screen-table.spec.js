const { test, expect } = require('./fixtures');

const SCREEN = [
  '● Где расходятся и что я выбираю:',
  '',
  '  ┌─────────────────────────────┬──────────────────────────────────────────┬───────────────────────────────────┬──────────────────────────────────────────────┐',
  '  │           Вопрос            │                  Fable                   │               Codex               │                  Мой выбор                   │',
  '  ├─────────────────────────────┼──────────────────────────────────────────┼───────────────────────────────────┼──────────────────────────────────────────────┤',
  '  │ Поисковик, когда            │ Typesense                                │ OpenSearch                        │ OpenSearch. Он лучше понимает русский язык   │',
  '  │ перерастём базу             │                                          │                                   │ на наборе реальных запросов                  │',
  '  ├─────────────────────────────┼──────────────────────────────────────────┼───────────────────────────────────┼──────────────────────────────────────────────┤',
  '  │ Пиковая нагрузка            │ ~150 запросов/с                          │ ~830 запросов/с                   │ Нагрузочный тест до запуска                  │',
  '  └─────────────────────────────┴──────────────────────────────────────────┴───────────────────────────────────┴──────────────────────────────────────────────┘',
  '',
  '  Вопросы к тебе:',
].join('\n');

test('a table an agent drew in box lines reads as a table on a phone', async ({ app, page }) => {
  app.sessions[0].preview = SCREEN;
  await app.open({ width: 390, height: 844 });
  const table = page.locator('#pre .screen-table');
  await expect(table).toHaveCount(1);
  await expect(table.locator('th')).toHaveText(['Вопрос', 'Fable', 'Codex', 'Мой выбор']);
  await expect(table.locator('tr').nth(1).locator('td').first()).toHaveText('Поисковик, когда перерастём базу');
  await expect(page.locator('#pre .hrl')).toHaveCount(0);
  if (process.env.SHOT_DIR) await page.screenshot({ path: process.env.SHOT_DIR + '/screen-table.png' });
});

test('a screen redrawn after resizes shows its header once and rules without glued text', async ({ app, page }) => {
  const header = pad => ['', ' ▐▛███▜▌   Claude Code v2.1.334', '▝▜█████▛▘  Opus 5.5 · Claude Max', pad + '~/dev/3090'];
  app.sessions[0].preview = [...header('    '), ...header('    '), ...header('  '), '', '  Updated: 53 features', '',
    '─'.repeat(60) + '> Try "fix lint errors"', '─'.repeat(60), '───────', '  ⏵⏵ auto mode on', ''].join('\n');
  await app.open({ width: 390, height: 844 });
  const pre = page.locator('#pre');
  await expect(pre).toContainText('Try "fix lint errors"');
  await expect(pre.getByText('Claude Code v2.1.334')).toHaveCount(1);
  await expect(pre.locator('.ln', { hasText: '─' })).toHaveCount(0);
  await expect(pre.locator('.ln', { hasText: 'Try' })).toHaveText('> Try "fix lint errors"');
  if (process.env.SHOT_DIR) await page.screenshot({ path: process.env.SHOT_DIR + '/screen-resized.png' });
});

test('a picture named twice on the screen is not redrawn while the agent works', async ({ app, page }) => {
  const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64');
  await page.route('**/api/image**', route => route.fulfill({ contentType: 'image/png', body: png }));
  const screen = spin => ['● Read(/tmp/shot.png)', '', '● Готово:', '/tmp/shot.png', '', spin, ''].join('\n');
  app.sessions[0].preview = screen('✻ Orbiting… 1s');
  await app.open({ width: 390, height: 844 });
  const thumbs = page.locator('#pre .img-thumb img');
  await expect(thumbs).toHaveCount(2);
  await page.evaluate(() => {
    window.__removed = [];
    new MutationObserver(list => { for (const m of list) for (const n of m.removedNodes) if (n.querySelector?.('img')) window.__removed.push(n) })
      .observe(document.getElementById('pre'), { childList: true, subtree: true });
    window.__imgs = [...document.querySelectorAll('#pre .img-thumb img')];
  });
  for (const second of [2, 3, 4]) {
    await page.evaluate(text => { const s = cur(); s.preview = text; updateScreen(s) }, screen(`✻ Orbiting… ${second}s`));
  }
  await expect(page.locator('#pre')).toContainText('Orbiting… 4s');
  expect(await page.evaluate(() => {
    const now = [...document.querySelectorAll('#pre .img-thumb img')];
    return { same: now.length === 2 && now.every((img, i) => img === window.__imgs[i]), removed: window.__removed.length };
  })).toEqual({ same: true, removed: 0 });
});
