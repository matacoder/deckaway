const { test, expect } = require('./fixtures');
const picture = 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="1179" height="2556"><rect width="1179" height="2556" fill="#9c3"/></svg>');

const long = 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="780" height="4000"><rect width="780" height="4000" fill="#39c"/></svg>');
// WebKit has no Touch constructor: a plain event carries the touch lists the viewer reads.
const swipe = (page, from, to) => page.evaluate(([from, to]) => {
  const at = ([x, y]) => ({ clientX: x, clientY: y }), send = (type, touches, point) => document.getElementById('viewer').dispatchEvent(Object.assign(new Event(type, { bubbles: true, cancelable: true }), { touches, changedTouches: [at(point)] }));
  send('touchstart', [at(from)], from);send('touchmove', [at(to)], to);send('touchend', [], to);
}, [from, to]);

test('a long picture opens by width and scrolls, and only a swipe from its top closes it', async ({ app, page }) => {
  await app.open({ width: 390, height: 844 });
  await page.evaluate(([long, picture]) => showViewer([{ url: long, name: 'long.png' }, { url: picture, name: 'shot.png' }], 0), [long, picture]);
  const area = page.locator('#viewer_scroll'), image = page.locator('#viewer_img'), top = () => area.evaluate(box => box.scrollTop);
  await expect(page.locator('#viewer_fit')).toHaveText('Целиком');
  // A scroll bar that takes room (Linux, Windows) leaves the picture less than the area.
  expect(Math.round((await image.boundingBox()).width)).toBe(await area.evaluate(box => box.clientWidth));
  await page.keyboard.press('ArrowDown');
  await expect.poll(top).toBeGreaterThan(0);
  await swipe(page, [200, 300], [200, 500]);
  await expect(page.locator('#viewer')).toBeVisible();
  await swipe(page, [200, 300], [290, 500]);
  await expect(page.locator('#viewer_caption')).toHaveText('1 / 2 · long.png');
  // Another picture begins at its top, whole.
  await swipe(page, [300, 300], [200, 310]);
  await expect(page.locator('#viewer_caption')).toHaveText('2 / 2 · shot.png');
  await expect(page.locator('#viewer_fit')).toHaveText('По ширине');
  expect(await top()).toBe(0);
  const whole = await image.boundingBox();
  expect(whole.y + whole.height).toBeLessThanOrEqual(844 - 64 + 1);
  await image.click();
  await expect(page.locator('#viewer_fit')).toHaveText('Целиком');
  expect((await image.boundingBox()).width).toBeGreaterThan(whole.width);
  await swipe(page, [200, 300], [200, 500]);
  await expect(page.locator('#viewer')).toBeHidden();
});

test('arrow keys leave the only picture where it is', async ({ app, page }) => {
  await app.open({ width: 1280, height: 860 });
  await page.evaluate(url => showViewer([{ url, name: 'shot.png' }], 0), picture);
  const image = page.locator('#viewer_img');
  await expect(image).toBeVisible();
  for (const key of ['ArrowRight', 'ArrowLeft']) {
    await page.keyboard.press(key);
    await expect(image).toBeVisible();
  }
  // The same address twice in a list: shown without waiting for another load.
  await page.evaluate(url => { closeViewer();showViewer([{ url, name: 'a.png' }, { url, name: 'b.png' }], 0); }, picture);
  await expect(image).toBeVisible();
  await page.keyboard.press('ArrowRight');
  await expect(page.locator('#viewer_caption')).toHaveText('2 / 2 · b.png');
  await expect(image).toBeVisible();
});

test('the scroll bar of a long picture does not close it, the empty field does', async ({ app, page }) => {
  await app.open({ width: 1280, height: 860 });
  await page.evaluate(url => showViewer([{ url, name: 'long.png' }], 0), long);
  const viewer = page.locator('#viewer');
  await expect(page.locator('#viewer_img')).toBeVisible();
  const area = await page.locator('#viewer_scroll').boundingBox(), bar = area.x + area.width - 5;
  await page.mouse.click(bar, area.y + area.height / 2);
  await expect(viewer).toBeVisible();
  // Dragged, and let go beside the bar.
  await page.mouse.move(bar, area.y + 20);
  await page.mouse.down();
  await page.mouse.move(bar + 30, area.y + 200);
  await page.mouse.up();
  await expect(viewer).toBeVisible();
  await page.mouse.click(area.x + 20, area.y + 200);
  await expect(viewer).toBeHidden();
});

test('a picture that did not load says so and leaves the controls working', async ({ app, page }) => {
  await app.open({ width: 390, height: 844 });
  await page.evaluate(picture => showViewer([{ url: 'data:image/png;base64,AAAA', name: 'gone.png' }, { url: picture, name: 'shot.png' }], 0), picture);
  await expect(page.locator('#viewer_error')).toHaveText('Картинка недоступна');
  await expect(page.locator('#viewer_error')).toBeVisible();
  await page.locator('#viewer_next').click();
  await expect(page.locator('#viewer_error')).toBeHidden();
  await expect(page.locator('#viewer_img')).toBeVisible();
  await page.locator('#viewer_close').click();
  await expect(page.locator('#viewer')).toBeHidden();
});

test('a phone closes a picture with the button or a swipe down', async ({ app, page }) => {
  await app.open({ width: 390, height: 844 });
  const show = () => page.evaluate(url => showViewer([{ url, name: 'shot.png', title: 'shot.png' }], 0), picture);
  await show();
  await expect(page.locator('#viewer_close')).toBeInViewport();
  await expect(page.locator('#viewer_open')).toBeInViewport();
  if (process.env.SHOT_DIR) await page.screenshot({ path: process.env.SHOT_DIR + '/viewer-phone.png' });
  await page.locator('#viewer_close').click();
  await expect(page.locator('#viewer')).toBeHidden();
  await show();
  await page.evaluate(() => {
    const viewer = document.getElementById('viewer');
    // WebKit has no Touch constructor: a plain event carries the touch lists the viewer reads.
    const touch = (type, touches, y) => viewer.dispatchEvent(Object.assign(new Event(type, { bubbles: true }),
      { touches, changedTouches: [{ clientX: 200, clientY: y }] }));
    touch('touchstart', [{ clientX: 200, clientY: 300 }], 300);
    touch('touchend', [], 500);
  });
  await expect(page.locator('#viewer')).toBeHidden();
});
