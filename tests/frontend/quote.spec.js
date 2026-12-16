const { test, expect, session } = require('./fixtures');

// Selects the sentence on the Screen view the way a mouse or a finger would leave it.
const selectSentence = page => page.evaluate(() => {
  const walker = document.createTreeWalker(document.querySelector('#pre'), NodeFilter.SHOW_TEXT);
  let node;
  while ((node = walker.nextNode()) && !node.textContent.includes('heretic'));
  const start = node.textContent.indexOf('Для'), range = document.createRange();
  range.setStart(node, start); range.setEnd(node, node.textContent.indexOf('.', start) + 1);
  getSelection().removeAllRanges(); getSelection().addRange(range);
});
const PREVIEW = '● Готово. Для heretic установщик соберёт модель сам.\n';
const QUOTE = '> Для heretic установщик соберёт модель сам.';

test('a selection opens a comment field beside it; typing goes there and Enter sends quote and comment', async ({ app, page }) => {
  app.sessions = [session('demo', { agent: 'claude', preview: PREVIEW })];
  await app.open({ width: 1200, height: 800, active: 'demo' });
  const keys = [];
  page.on('request', request => { if (/\/api\/(key|keys)\b/.test(request.url())) keys.push(request.url()); });
  await page.locator('#msg').fill('другая задача');
  await page.locator('#pre').click();
  const pop = page.locator('#quote_pop');
  await expect(pop).toBeHidden();
  await selectSentence(page);
  await expect(pop).toBeVisible();
  await expect(page.locator('#quote_preview')).toHaveText('Для heretic установщик соберёт модель сам.');
  // Beside the selection, not at the far end of the window.
  const range = await page.evaluate(() => { const r = getSelection().getRangeAt(0).getBoundingClientRect(); return { bottom: r.bottom }; });
  const box = await pop.boundingBox();
  expect(Math.abs(box.y - range.bottom)).toBeLessThan(40);
  await page.keyboard.type('1 почему так?');
  await page.screenshot({ path: 'test-results/quote-pop.png', clip: { x: 0, y: Math.max(0, box.y - 160), width: 1200, height: 320 } });
  await expect(page.locator('#quote_comment')).toHaveValue('1 почему так?');
  await page.keyboard.press('Enter');
  await expect.poll(() => app.sends.length).toBe(1);
  expect(app.sends[0]).toEqual({ name: 'demo', text: QUOTE + '\n\n1 почему так?' });
  await expect(pop).toBeHidden();
  await expect(page.locator('#msg')).toHaveValue('другая задача');
  expect(keys).toEqual([]);
});

test('the field can put quote and comment into the message field instead, and Esc closes it', async ({ app, page }) => {
  app.sessions = [session('demo', { agent: 'claude', preview: PREVIEW })];
  await app.open({ width: 390, height: 844, active: 'demo' });
  await page.locator('#msg').fill('посмотри');
  await selectSentence(page);
  await expect(page.locator('#quote_pop')).toBeVisible();
  await page.locator('#quote_comment').fill('и это');
  await page.locator('#quote_to_msg').click();
  await expect(page.locator('#msg')).toHaveValue('посмотри\n\n' + QUOTE + '\n\nи это\n');
  await expect(page.locator('#msg')).toBeFocused();
  await expect(page.locator('#quote_pop')).toBeHidden();
  expect(app.sends.length).toBe(0);
  await page.locator('#pre').click();
  await selectSentence(page);
  await expect(page.locator('#quote_pop')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator('#quote_pop')).toBeHidden();
});
