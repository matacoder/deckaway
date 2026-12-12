const { test, expect, session } = require('./fixtures');

test("Claude's suggested next step is a button that puts it into the message field", async ({ app, page }) => {
  const screen = '● Готово.\n────────\n\x1b[39m❯ \x1b[2mпуш и выкат\x1b[0m\n────────\n';
  app.sessions = [session('demo', { agent: 'claude', preview_ansi: screen }), session('shell', { agent: 'shell', preview_ansi: screen })];
  await app.open({ width: 390, height: 844, active: 'demo' });
  await expect(page.locator('#suggest_chip')).toBeVisible();
  await expect(page.locator('#suggest_text')).toHaveText('пуш и выкат');
  const sent = app.sends.length;
  await page.locator('#suggest_chip').click();
  await expect(page.locator('#msg')).toHaveValue('пуш и выкат');
  await expect(page.locator('#msg')).toBeFocused();
  // Typed text stays; the suggestion goes after it.
  await page.locator('#msg').fill('потом');
  await page.locator('#suggest_chip').click();
  await expect(page.locator('#msg')).toHaveValue('потом пуш и выкат');
  expect(app.sends.length).toBe(sent);
  // Only Claude suggests: the same dim text in a terminal is not offered.
  await page.evaluate(() => select('shell'));
  await expect(page.locator('#suggest_chip')).toBeHidden();
});

test('on a wide window the suggestion sits under the keys, which keep the quick prompts on their row', async ({ app, page }) => {
  const screen = '● Готово.\n────────\n\x1b[39m❯ \x1b[2mпуш и выкат\x1b[0m\n────────\n';
  app.sessions = [session('demo', { agent: 'claude', preview_ansi: screen })];
  await app.open({ width: 1280, height: 800, active: 'demo' });
  await page.evaluate(() => { quick.saved = [{ label: 'Тесты', text: 'run the tests' }]; fitKeyRow(); });
  await expect(page.locator('#suggest_chip')).toBeVisible();
  await expect(page.locator('#quick_prompts .quick-chip').first()).toBeVisible();
  const keys = await page.locator('#screen_keys').boundingBox(), quick = await page.locator('#quick_prompts .quick-chip').first().boundingBox();
  const chip = await page.locator('#suggest_chip').boundingBox();
  // The quick prompts (and their pencil) stay beside the keys instead of a row of its own under the suggestion.
  expect(quick.y).toBeLessThan(keys.y + keys.height);
  expect(chip.y).toBeGreaterThanOrEqual(keys.y + keys.height - 1);
});

test('a long suggestion wraps instead of being cut off', async ({ app, page }) => {
  const long = 'ок, как закончат — коммить и делай редактор состава лейн с превью и проверкой конфликтов';
  app.sessions = [session('demo', { agent: 'claude', preview_ansi: `● Готово.\n────────\n\x1b[39m❯ \x1b[2m${long}\x1b[0m\n────────\n` })];
  await app.open({ width: 390, height: 844, active: 'demo' });
  const text = page.locator('#suggest_text');
  await expect(text).toHaveText(long);
  const size = await text.evaluate(el => ({ scroll: el.scrollWidth, client: el.clientWidth, height: el.offsetHeight, line: parseFloat(getComputedStyle(el).lineHeight) }));
  expect(size.scroll).toBeLessThanOrEqual(size.client);
  expect(size.height).toBeGreaterThan(size.line * 1.5);
});
