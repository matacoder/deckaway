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

test('text selected on the screen is quoted into the message field for a comment, never sent', async ({ app, page }) => {
  app.sessions = [session('demo', { agent: 'claude', preview: '● Готово. Для heretic установщик соберёт модель сам.\n' })];
  await app.open({ width: 390, height: 844, active: 'demo' });
  await expect(page.locator('#quote_chip')).toBeHidden();
  await page.locator('#msg').fill('посмотри');
  await selectSentence(page);
  await expect(page.locator('#quote_chip')).toBeVisible();
  const sent = app.sends.length;
  await page.locator('#quote_chip').click();
  await expect(page.locator('#msg')).toHaveValue('посмотри\n\n> Для heretic установщик соберёт модель сам.\n\n');
  await expect(page.locator('#msg')).toBeFocused();
  await expect(page.locator('#quote_chip')).toBeHidden();
  expect(app.sends.length).toBe(sent);
});
