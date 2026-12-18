const { test, expect, session } = require('./fixtures');

const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64');
const PAGE = `<!doctype html><meta charset="utf-8"><body style="font:20px sans-serif;margin:32px;background:#f4f1ea"><h1>Отчёт</h1>
<img src="img/a.png" style="width:240px;height:120px"><p id="state"></p>
<script>try{parent.document;state.textContent='reached'}catch(e){state.textContent='sandboxed'}</script>`;

async function open(app, page, size) {
  const links = [];
  await page.route(/https:\/\/panel\.test\/api\/page_link\?/, route => {
    const query = new URL(route.request().url()).searchParams;
    links.push([query.get('name'), query.get('path')]);
    return route.fulfill({ contentType: 'application/json', body: JSON.stringify({ path: '/srv/out/report.html', url: '/h/here/1.a/b/srv/out/report.html' }) });
  });
  await page.route(/https:\/\/panel\.test\/h\//, route => route.request().url().endsWith('.png')
    ? route.fulfill({ contentType: 'image/png', body: PNG }) : route.fulfill({ contentType: 'text/html', body: PAGE }));
  await page.route(/https:\/\/panel\.test\/api\/files\?/, route => route.fulfill({ contentType: 'application/json', body: JSON.stringify({
    home: '/home/test', path: '/srv/out', parent: '/srv', entries: [{ name: 'report.html', size: 900 }] }) }));
  await page.route(/https:\/\/panel\.test\/api\/file\?/, route => route.fulfill({ contentType: 'application/json', body: JSON.stringify({
    path: '/srv/out/report.html', content: '<h1>source</h1>', hash: 'h', size: 15 }) }));
  app.sessions = [session('demo', { agent: 'claude', preview: '● Готово: out/report.html\n' })];
  await app.open({ ...size, active: 'demo' });
  return links;
}

test('a tap on an HTML path on the screen shows the page with its pictures, sandboxed', async ({ app, page }, info) => {
  const phone = info.project.name !== 'chromium';
  const links = await open(app, page, phone ? { width: 390, height: 844 } : { width: 1200, height: 800 });
  await page.locator('#pre a.file-link').click();
  const frame = page.frameLocator('#page_frame');
  await expect(frame.locator('#state')).toHaveText('sandboxed');
  await expect.poll(() => frame.locator('img').evaluate(img => img.naturalWidth)).toBe(1);
  await expect(page.locator('#page_wait')).toBeHidden();
  expect(links).toEqual([['demo', 'out/report.html']]);
  await expect(page.locator('#page_open')).toHaveAttribute('href', /^\/h\//);
  for (const button of await page.locator('.page-bar button').all()) await expect(button).toBeInViewport();
  await page.screenshot({ path: `test-results/page-${phone ? 'phone' : 'desktop'}.png` });
  await page.locator('.page-bar button', { hasText: 'Текст' }).click();
  await expect(page.locator('#page_dlg')).toBeHidden();
  await expect(page.locator('#files_body')).toContainText('<h1>source</h1>');
});

test('an HTML file in the file browser opens as a page', async ({ app, page }) => {
  const links = await open(app, page, { width: 390, height: 844 });
  await page.evaluate(() => openProject('files'));
  await page.locator('#files_body .files-row', { hasText: 'report.html' }).click();
  await expect(page.frameLocator('#page_frame').locator('h1')).toHaveText('Отчёт');
  expect(links).toEqual([['', '/srv/out/report.html']]);
  await page.locator('.page-bar button[aria-label="Закрыть"]').click();
  await expect(page.locator('#page_dlg')).toBeHidden();
  await expect(page.locator('#files_body .files-row')).toBeVisible();
});
