const { test, expect, PNG } = require('./fixtures');

function newRelease(app) {
  app.version.latest = '0.2.0';
  app.version.update = true;
}

test('latest installed version has no update action @smoke', async ({ app, page }) => {
  await app.open();
  await expect(page.locator('#ver')).toContainText('v0.1.0');
  await expect(page.locator('#ver a')).toHaveAttribute('href', 'https://github.com/matacoder/deckaway');
  await expect(page.locator('#ver a')).toHaveAttribute('target', '_blank');
  await expect(page.locator('#b_update')).toHaveCount(0);
  await page.evaluate(() => sheet(true));
  await expect(page.locator('#s_update')).toBeHidden();
});

test('mobile release update runs once, shows progress and preserves drafts on reload', async ({ app, page }) => {
  newRelease(app);
  await app.open();
  await page.locator('#msg').fill('Unsent draft');
  await page.locator('#image_files').setInputFiles({ name: 'saved.png', mimeType: 'image/png', buffer: PNG });
  await expect(page.locator('#attachments')).toContainText('saved.png');
  await page.evaluate(() => sheet(true));
  await page.locator('#sheet').getByRole('menuitem', { name: 'Обновить до v0.2.0', exact: true }).click();
  await expect.poll(() => app.updates.length).toBe(1);
  await expect(page.locator('#b_send')).toBeDisabled();
  await page.evaluate(() => startPanelUpdate());
  expect(app.updates).toEqual([{}]);
  app.version.job = { phase: 'downloading', message: 'Скачиваю v0.2.0…' };
  await page.evaluate(() => loadVersion());
  await page.evaluate(() => sheet(true));
  await expect(page.locator('#s_update')).toHaveText('Скачиваю v0.2.0…');
  await expect(page.locator('#s_update')).toBeDisabled();
  app.version.version = '0.2.0';
  app.version.update = false;
  app.version.job = { phase: 'done', version: '0.2.0', message: 'Панель обновлена' };
  app.revision = 'updated-interface';
  await page.evaluate(() => loadVersion());
  await expect(page.locator('#s_update')).toContainText('Перезагрузить страницу');
  await page.locator('#s_update').click();
  await expect.poll(() => app.navigations).toBe(2);
  await expect(page.locator('#msg')).toHaveValue('Unsent draft');
  await expect(page.locator('#attachments')).toContainText('saved.png');
  await expect(page.locator('#b_send')).toBeEnabled();
});

test('failed update permits retry and leaves unsent text intact', async ({ app, page }) => {
  newRelease(app);
  await app.open({ width: 1280, height: 800 });
  await page.locator('#msg').fill('Keep this');
  await page.evaluate(() => openSettings('app'));
  const update = page.locator('#b_update');
  await expect(update).toHaveText('Обновить до v0.2.0');
  const failure = 'GitHub is unavailable';
  app.updateError = failure;
  app.version.job = { phase: 'error', message: failure };
  const failedJob = page.waitForResponse(async response =>
    response.url().endsWith('/api/version') && (await response.json()).job.phase === 'error');
  await update.click();
  await expect(page.locator('#toast')).toContainText(failure);

  // Let the follow-up status refresh settle before retrying the failed job.
  await failedJob;
  await page.waitForFunction(() => versionLoading === null);
  await expect(update).toHaveText('Повторить обновление');
  await expect(page.locator('#msg')).toHaveValue('Keep this');
  await expect(page.locator('#b_send')).toBeEnabled();
  app.updateError = null;
  await update.click();
  await expect.poll(() => app.updates.length).toBe(2);
  await expect(update).toBeDisabled();
});

test('retry button keeps a press through a version status refresh', async ({ app, page }) => {
  newRelease(app);
  app.version.job = { phase: 'error', message: 'GitHub is unavailable' };
  await app.open({ width: 1280, height: 800 });
  await page.evaluate(() => openSettings('app'));
  const update = page.locator('#b_update');
  await expect(update).toHaveText('Повторить обновление');
  await update.scrollIntoViewIfNeeded();
  const bounds = await update.boundingBox();
  const pressed = await update.elementHandle();
  await page.mouse.move(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
  await page.mouse.down();

  // A refusal before a job starts can be followed by an idle server status.
  app.version.job = { phase: 'idle' };
  await page.evaluate(() => loadVersion());
  await expect(update).toHaveText('Обновить до v0.2.0');
  expect(await pressed.evaluate(node => node.isConnected)).toBe(true);
  await page.mouse.up();
  await expect.poll(() => app.updates.length).toBe(1);
  await expect(update).toBeDisabled();
});

test('development checkout disables automatic installation', async ({ app, page }) => {
  newRelease(app);
  app.version.can_update = false;
  await app.open({ width: 1280, height: 800 });
  await expect(page.locator('#b_update')).toBeDisabled();
  await expect(page.locator('#ver')).toHaveAttribute('title', /через git/);
  expect(app.updates).toEqual([]);
});

test('update waits for a pending message instead of interrupting its send', async ({ app, page }) => {
  newRelease(app);
  await app.open({ width: 1280, height: 800 });
  await page.locator('#msg').fill('In flight');
  const gate = app.holdSend();
  await page.locator('#b_send').click();
  await expect.poll(() => app.sends.length).toBe(1);
  await page.evaluate(()=>openSettings('app'));
  await page.locator('#b_update').click();
  await expect(page.locator('#toast')).toContainText('Дождитесь окончания отправки');
  expect(app.updates).toEqual([]);
  gate.release();
  await expect(page.locator('#send_state')).toContainText('Отправлено');
  await page.evaluate(()=>openSettings('app'));
  await page.locator('#b_update').click();
  await expect.poll(() => app.updates.length).toBe(1);
});

test('a previous completed update does not turn the next release button into reload', async ({ app, page }) => {
  newRelease(app);
  app.version.job = { phase: 'done', version: '0.1.0' };
  await app.open();
  await page.evaluate(() => sheet(true));
  await page.locator('#s_update').click();
  await expect.poll(() => app.updates.length).toBe(1);
  expect(app.navigations).toBe(1);
});

test('older completed update does not show a permanent reload status',async({app,page})=>{
 app.version.version='1.0.4';app.version.job={phase:'done',version:'1.0.3'};
 await app.open({width:1000});await page.evaluate(()=>openSettings('app'));
 await expect(page.locator('#version_meta')).toContainText('v1.0.4');
 await expect(page.locator('#version_status')).not.toContainText('Обновлено');
 await expect(page.locator('#b_update')).toHaveCount(0);
 await expect(page.locator('#b_refresh_interface')).toBeVisible();
});

test('manual interface refresh from settings preserves a draft and shows the UI revision',async({app,page})=>{
 await app.open({width:1000});await page.locator('#msg').fill('Keep my draft');
 await page.evaluate(()=>openSettings('app'));
 await expect(page.locator('.version-build')).toContainText('UI');
 await page.locator('#b_refresh_interface').click();
 await expect.poll(()=>app.navigations).toBe(2);
 await expect(page.locator('#msg')).toHaveValue('Keep my draft');
});
