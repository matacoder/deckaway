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
