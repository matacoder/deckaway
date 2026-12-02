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
