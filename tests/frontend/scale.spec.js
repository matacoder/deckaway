const { test, expect, session } = require('./fixtures');

const SIZES = [{ width: 390, height: 844 }, { width: 1280, height: 900 }];
const heights = locator => locator.evaluateAll(nodes => nodes.filter(n => n.offsetParent).map(n => Math.round(n.getBoundingClientRect().height)));
const noSidewaysScroll = page => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);

for (const size of SIZES) {
  test(`settings at ${size.width} px: one gap between a label and its field, buttons of one height`, async ({ app, page }) => {
    await app.open(size);
    await page.evaluate(() => openSettings('general'));
    await expect(page.locator('#project_directory')).toBeVisible();
    const gap = id => page.evaluate(id => {
      const field = document.getElementById(id), label = document.querySelector(`label[for="${id}"]`);
      return Math.round(field.getBoundingClientRect().top - label.getBoundingClientRect().bottom);
    }, id);
    // A list and a text field used to stand at different distances from their labels.
    const gaps = [];
    for (const id of ['ui_language', 'ui_theme', 'code_font', 'context_heavy', 'project_directory']) gaps.push(await gap(id));
    expect(gaps).toEqual(gaps.map(() => 6));
    const fields = await heights(page.locator('#hub_general .hub-card select, #hub_general .hub-card input:not([type=checkbox])'));
    expect(new Set(fields).size).toBe(1);
    const buttons = await heights(page.locator('#hub_general .hub-card .acts button'));
    expect(buttons.length).toBeGreaterThan(0);
    expect(new Set(buttons).size).toBe(1);
    expect(await page.locator('.hub-content').evaluate(e => e.scrollWidth <= e.clientWidth)).toBe(true);
    expect(await noSidewaysScroll(page)).toBe(true);
  });

  test(`the message row at ${size.width} px: its buttons are of one height`, async ({ app, page }) => {
    await app.open(size);
    const buttons = await heights(page.locator('.inrow .attachbtn, .inrow .sendbtn'));
    expect(buttons.length).toBeGreaterThan(1);
    expect(new Set(buttons).size).toBe(1);
    if (size.width < 761) expect(buttons[0]).toBeGreaterThanOrEqual(44);
    expect(await noSidewaysScroll(page)).toBe(true);
  });

  test(`questions at ${size.width} px: the answer field and its buttons are of one height`, async ({ app, page }) => {
    app.sessions = [session('demo', { agent: 'claude', decisions: 1 })];
    app.decisions = [{ id: 'a', session: 'demo', key: 'a', question: 'Which index?', context: '', options: ['Now', 'Later'],
      status: 'open', answer: '', asked: 1800000000, sent: null, folder: '/home/demo/p', live: true, title: 'demo' }];
    await app.open({ ...size, active: 'demo' });
    await page.evaluate(() => openProject('decisions'));
    const card = page.locator('#decisions_body .dec-card');
    await expect(card.locator('textarea')).toBeVisible();
    const options = await heights(card.locator('.dec-option')), actions = await heights(card.locator('.dec-actions button'));
    expect(new Set([...options, ...actions]).size).toBe(1);
    // A button in the colour of its card reads as plain text.
    const fill = locator => locator.evaluate(e => getComputedStyle(e).backgroundColor);
    const own = await fill(card.locator('.dec-option').first());
    expect(own).not.toBe(await fill(card));
    expect(await fill(card.locator('.dec-actions button:not(.dec-send)'))).toBe(own);
    for (const mic of await card.locator('.dec-mic').all()) expect(await fill(mic)).toBe(own);
    expect(await page.locator('#decisions_body').evaluate(e => e.scrollWidth <= e.clientWidth)).toBe(true);
  });
}

for (const size of SIZES) {
  test(`the board at ${size.width} px: its list and fields look like those elsewhere`, async ({ app, page }) => {
    app.board = { tmux: { tail: ['ok'], summary: { line: 'Payments', done: 'Shall I go on?', at: 1800000000, asks: true } } };
    await app.open(size);
    await page.locator('#b_board').click();
    await expect(page.locator('.tile-quiet').first()).toBeVisible();
    const look = (selector, names) => page.locator(selector).first().evaluate((e, names) => names.map(name => getComputedStyle(e)[name]), names);
    // The browser's own arrow is brighter and stands closer to the edge than the panel's.
    const arrow = ['appearance', 'backgroundImage', 'backgroundPosition', 'paddingLeft', 'paddingRight'];
    const usual = await look('#ui_language', arrow);
    expect(usual[0]).toBe('none');
    for (const list of ['#board_group', '#deck_select']) expect(await look(list, arrow)).toEqual(usual);
    if (size.width < 761) {
      const field = ['paddingTop', 'paddingLeft', 'borderRadius', 'fontSize', 'lineHeight'];
      const message = await look('#msg', field);
      expect(await look('.tile-reply textarea', field)).toEqual(message);
      for (const one of ['#board_group', '.tile-quiet']) expect(await look(one, ['borderRadius'])).toEqual([message[2]]);
      expect([...new Set(await heights(page.locator('.tile-reply textarea, .tile-send, .tile-quiet, #board_group')))]).toEqual([44]);
    }
    expect(await noSidewaysScroll(page)).toBe(true);
  });
}

for (const size of SIZES) {
  test(`the project panel at ${size.width} px: a field looks like the button beside it`, async ({ app, page }) => {
    const height = size.width < 761 ? 44 : 32;
    await page.route('**/api/git/log?*', r => r.fulfill({ json: { name: 'demo', branch: 'main', tree: '/work/demo', branches: ['main', 'feature'],
      commits: [{ sha: 'a'.repeat(40), subject: 'First', message: 'First', author: 'Owner', time: 1700000000, short: 'aaaaaaa', added: 1, removed: 1 }], more: false } }));
    await page.route('**/api/files?*', r => r.fulfill({ json: { path: '/work/demo', home: '/work', entries: [{ name: 'note.txt', dir: false, size: 4 }] } }));
    await app.open(size);
    const look = locator => locator.evaluate(e => {
      const style = getComputedStyle(e);
      return { height: Math.round(e.getBoundingClientRect().height), radius: style.borderRadius, fill: style.backgroundColor };
    });
    const style = (locator, name) => locator.evaluate((e, name) => getComputedStyle(e)[name], name);
    await page.evaluate(() => openProject('commits'));
    const branch = page.locator('.git-branch');
    await expect(branch).toBeVisible();
    const list = await look(branch);
    expect(list).toEqual(await look(page.locator('.git-fetch')));
    expect(list).toMatchObject({ height, radius: '8px' });
    expect(await style(branch, 'backgroundImage')).toContain('linear-gradient');
    if (height === 44) expect(await style(branch, 'fontSize')).toBe('16px');
    await page.evaluate(() => openProject('files'));
    await page.locator('.files-add').click();
    const field = page.locator('.files-new input');
    for (const one of [field, page.locator('.files-new button')]) expect(await look(one)).toMatchObject({ height, radius: '8px' });
    if (height === 44) expect(await style(field, 'fontSize')).toBe('16px');
    expect(await noSidewaysScroll(page)).toBe(true);
  });
}

test('Windows agents on a phone: the buttons stand under the name, each word whole', async ({ app, page }) => {
  await page.route('**/api/windows_status', r => r.fulfill({ json: { windows: { available: true, ready: true, version: '7.5.0',
    windows_home: 'C:/Users/test', projects_dir: 'C:/Users/test/dev', agents: ['claude', 'codex'], signed_in: { claude: true, codex: false } } } }));
  await app.open(SIZES[0]);
  await page.evaluate(() => openSettings('agents'));
  const row = page.locator('.win-agent-row').first();
  await expect(row).toBeVisible();
  const [box, meta, acts] = await Promise.all([row, row.locator('.win-agent-meta'), row.locator('.win-agent-acts')].map(e => e.boundingBox()));
  expect(acts.y).toBeGreaterThanOrEqual(meta.y + meta.height);
  expect(acts.width).toBeGreaterThan(box.width * .85);
  // A cut word would take a second line.
  expect(await row.locator('small').evaluate(e => e.offsetHeight)).toBeLessThan(24);
  expect(await noSidewaysScroll(page)).toBe(true);
});

test('the search field of the bar has room for its Russian hint', async ({ app, page }) => {
  await app.open(SIZES[1]);
  expect(await page.locator('.bar-search input').evaluate(e => {
    const pen = document.createElement('canvas').getContext('2d'), look = getComputedStyle(e);
    pen.font = `${look.fontWeight} ${look.fontSize} ${look.fontFamily}`;
    return pen.measureText('Поиск в выводе').width <= e.clientWidth;
  })).toBe(true);
});

test('the hint of the message field stays on one line', async ({ app, page }) => {
  await app.open(SIZES[0]);
  expect(await page.locator('#msg').evaluate(e => getComputedStyle(e, '::placeholder').whiteSpace)).toBe('nowrap');
});
