const {test,expect,session}=require('./fixtures');

const screen=n=>Array.from({length:n},(_,i)=>`строка ${i} `+'вывод агента '.repeat(4)).join('\n')+'\n❯ последняя строка\n';

test('"To new output" lands at the bottom even when the screen is redrawn right after the tap',async({app,page})=>{
  app.sessions=[session('demo',{agent:'claude',preview:screen(1500)})];
  await app.open({width:390,height:844,active:'demo'});
  const pre=page.locator('#pre');
  await expect(pre).toContainText('последняя строка');
  await pre.evaluate(p=>{p.scrollTop=0;p.dispatchEvent(new Event('scroll'))});
  await expect(page.locator('#jump')).toBeVisible();
  await page.locator('#jump').click();
  // The live screen changes in the same moment, as it does while an agent works.
  await page.evaluate(text=>{updateScreen({...sessions[0],preview:text})},screen(1510));
  await page.waitForTimeout(300);
  await page.evaluate(text=>{updateScreen({...sessions[0],preview:text})},screen(1520));
  const gap=await pre.evaluate(p=>p.scrollHeight-p.scrollTop-p.clientHeight);
  expect(gap).toBeLessThan(5);
  await expect(page.locator('#jump')).toBeHidden();
  await expect(page.getByText('последняя строка')).toBeInViewport();
});
