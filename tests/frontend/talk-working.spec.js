const { test, expect, session } = require('./fixtures');

test('the conversation shows only that the agent is working, and nothing once it waits', async ({ app, page }) => {
  const turns = [{ role: 'user', text: 'замерь скорость' }, { role: 'assistant', text: 'Запускаю замер.' }];
  await page.route('https://panel.test/api/session_info?*', route => route.fulfill({ json: { supported: true } }));
  await page.route('https://panel.test/api/conversation?*', route => route.fulfill({ json: { supported: true, turns } }));
  app.sessions = [session('demo', { agent: 'claude', activity: Math.floor(Date.now() / 1000) })];
  await app.open({ width: 390, height: 844, active: 'demo' });
  await page.evaluate(() => openConversation());
  const working = page.locator('#talk_working');
  await expect(working).toBeVisible();
  await expect(working).toHaveText('Claude работает…');
  await expect(working).toHaveAttribute('role', 'status');
  await page.evaluate(() => { sessions[0].activity = 1; renderTitle(); });
  await expect(working).toBeHidden();
});
