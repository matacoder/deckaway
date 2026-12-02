const { test, expect } = require('./fixtures');

const event = (name, data) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;

test('the open screen follows the live stream and the list stops carrying it', async ({ app, page }) => {
  app.screenStream = event('full', { text: 'one\ntwo\nspinner 1\n' }) + event('patch', { drop: 2, ins: ['spinner 2', 'three', ''] });
  await app.open({ width: 390, height: 844 });
  await expect(page.locator('#pre')).toContainText('three');
  await expect(page.locator('#pre')).toContainText('spinner 2');
  await expect(page.locator('#pre')).not.toContainText('spinner 1');
  await expect(page.locator('#pre')).not.toContainText('Output from');
  expect(app.streamRequests[0]).toBe(app.sessions[0].name);
});

test('a computer without the stream keeps the screen in the list', async ({ app, page }) => {
  await app.open({ width: 390, height: 844 });
  await expect(page.locator('#pre')).toContainText('Output from');
  await expect.poll(() => app.streamRequests.length).toBeGreaterThan(0);
  const asked = app.sessionRequests.length;
  await expect.poll(() => app.sessionRequests.length, { timeout: 8000 }).toBeGreaterThan(asked);
  expect(app.sessionRequests.at(-1)).toBe(app.sessions[0].name);
  expect(app.streamRequests.length).toBe(1);  // not asked again on every list
});
