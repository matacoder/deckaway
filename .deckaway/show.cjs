// Pictures of the panel's page at phone and desktop width, with invented answers instead of a server (DECKAWAY_SAMPLES).
// Two keys of the sample file are not requests: "/_storage" is what the browser remembers ({"cc.board.controller": 1}),
// "/_clicks" the selectors to press after loading, one list for all pages or {"<page address>": [...]}.
const fs = require('node:fs'), path = require('node:path');
const { chromium } = require(path.resolve('node_modules/@playwright/test'));

const out = process.env.DECKAWAY_SHOTS || '.deckaway-shots';
const html = fs.readFileSync(process.env.DECKAWAY_PAGE_FILE, 'utf8');
const known = process.env.DECKAWAY_SAMPLES ? JSON.parse(fs.readFileSync(process.env.DECKAWAY_SAMPLES, 'utf8')) : {};
const pages = (process.env.DECKAWAY_PAGES || '').split('\n').filter(Boolean);
const sizes = { phone: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }, desktop: { viewport: { width: 1440, height: 900 } } };
const problems = new Set(), missing = new Set();
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a1X8AAAAASUVORK5CYII=', 'base64');

// Pictures of tasks: an invented timetable, the phone's a long one, so that thumbnails and the viewer have something to show.
const drawn = {};
async function drawPictures(browser) {
  const row = hour => `<tr><th>${hour}:00</th>${[0, 1, 2, 3].map(court => `<td>${(hour * 7 + court * 5) % 3 ? '' : `<b style="background:${['#e6f0ff', '#e0f4e7', '#ece5ff'][(hour + court) % 3]}">Корт ${court + 1}</b>`}</td>`).join('')}</tr>`;
  const timetable = '<!doctype html><meta name="viewport" content="width=device-width"><style>body{margin:16px;font:14px system-ui,sans-serif;color:#1c2330;background:#fff}h1{font-size:22px}table{width:100%;border-collapse:collapse;table-layout:fixed}th{width:44px;font-weight:400;color:#5c6678;vertical-align:top}td{height:76px;border:1px solid #e6e9ef;padding:2px}b{display:block;height:64px;padding:6px;border-radius:5px;font-size:12px}</style>'
    + `<h1>Расписание</h1><table>${Array.from({ length: 15 }, (_, i) => row(i + 8)).join('')}</table>`;
  for (const [size, options] of Object.entries(sizes)) {
    const context = await browser.newContext(options), page = await context.newPage();
    await page.setContent(timetable);
    drawn[size] = await page.screenshot({ fullPage: size === 'phone' });
    await context.close();
  }
}

function taskPicture(url) {
  const task = (known['/api/controller']?.tasks || []).find(found => String(found.id) === url.searchParams.get('id'));
  return drawn[/-desktop$/.test(task?.shots?.[url.searchParams.get('n')]?.name || '') ? 'desktop' : 'phone'];
}

function answer(route) {
  const url = new URL(route.request().url());
  if (url.pathname === '/') return route.fulfill({ contentType: 'text/html; charset=utf-8', body: html });
  if (!url.pathname.startsWith('/api/')) return route.fulfill({ status: 404, body: '' });
  if (url.pathname.endsWith('/api/controller_shot')) return route.fulfill({ contentType: 'image/png', body: taskPicture(url) });
  if (url.pathname === '/api/controller_file') return route.fulfill({ contentType: 'image/png', body: drawn.desktop });
  if (url.pathname === '/api/image') return route.fulfill({ contentType: 'image/png', body: PNG });
  const body = known[url.pathname + url.search] ?? known[url.pathname];
  if (body === undefined) missing.add(url.pathname);
  return route.fulfill({ contentType: 'application/json', body: JSON.stringify(body ?? {}) });
}

async function picture(browser, address, number, size) {
  const context = await browser.newContext({ locale: 'ru-RU', serviceWorkers: 'block', ...sizes[size] });
  await context.addInitScript(kept => { for (const [key, value] of Object.entries(kept)) localStorage.setItem(key, typeof value === 'string' ? value : JSON.stringify(value)); }, known['/_storage'] || {});
  const page = await context.newPage();
  page.on('pageerror', error => problems.add(`${address} ${size}: ${String(error).slice(0, 300)}`));
  await page.route('**/*', answer);
  await page.goto('http://127.0.0.1' + address, { waitUntil: 'load' });
  await page.waitForTimeout(1200);
  const clicks = known['/_clicks'] || [];
  for (const selector of Array.isArray(clicks) ? clicks : clicks[address] || []) {
    await page.locator(selector).first().click({ timeout: 4000 }).catch(() => problems.add(`${address} ${size}: cannot press ${selector}`));
    await page.waitForTimeout(400);
  }
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  if (wide > 1) problems.add(`${address} ${size}: the page is ${wide}px wider than the screen`);
  await page.screenshot({ path: path.join(out, `${number}-panel-${size}.png`) });
  await context.close();
}

(async () => {
  if (!pages.length) throw new Error('the plan names no pages');
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch();
  await drawPictures(browser);
  for (const [index, address] of pages.entries()) for (const size of Object.keys(sizes)) await picture(browser, address, index + 1, size);
  await browser.close();
  if (missing.size) console.log('No sample for: ' + [...missing].sort().join(', '));
  console.log([...problems].join('\n') || 'Pictures: ' + fs.readdirSync(out).length);
  process.exit(problems.size ? 1 : 0);
})().catch(error => { console.error(String(error.message).split('\n')[0]); process.exit(/Executable doesn't exist|shared libraries/.test(error.message) ? 78 : 1); });
