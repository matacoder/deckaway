const {test,expect}=require('./fixtures');

test('the iframe scrollbar follows the dark terminal through late startup and a light panel theme',async({app,page})=>{
  app.sessions=app.sessions.slice(0,1);
  await page.route('https://panel.test/t/?*',route=>route.fulfill({contentType:'text/html',body:`
    <style>.xterm .xterm-viewport{height:100px;overflow-y:scroll}</style>
    <script>
      addEventListener("load",()=>setTimeout(()=>{
        document.body.innerHTML='<div class="xterm"><div class="xterm-viewport"><div style="height:500px">Terminal output</div></div></div>';
      },50));
    </script>
  `}));
  await app.open({mode:'term',width:1200,height:800});
  const frame=page.frameLocator('#stage iframe.on');
  const viewport=frame.locator('.xterm-viewport');
  const scrollbar=()=>viewport.evaluate(e=>({
    scheme:getComputedStyle(e).colorScheme,
    track:getComputedStyle(e,'::-webkit-scrollbar-track').backgroundColor,
    thumb:getComputedStyle(e,'::-webkit-scrollbar-thumb').backgroundColor,
  }));
  const palette={scheme:'dark',track:'rgb(40, 40, 40)',thumb:'rgb(119, 119, 125)'};
  await expect.poll(scrollbar).toEqual(palette);
  await viewport.evaluate(e=>e.scrollTop=200);
  await expect.poll(()=>viewport.evaluate(e=>e.scrollTop)).toBe(200);
  await page.evaluate(()=>{localStorage.setItem('cc.theme','light');applyTheme()});
  await expect(page.locator('html')).toHaveAttribute('data-theme','light');
  expect(await scrollbar()).toEqual(palette);
  await expect(frame.locator('#cc-terminal-scrollbars')).toHaveCount(1);
});
