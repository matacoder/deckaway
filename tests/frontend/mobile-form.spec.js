const {test,expect}=require('./fixtures');
test('mobile keyboard viewport @smoke',async({app,page})=>{
 await page.setViewportSize({width:390,height:844});
 await page.addInitScript(()=>{
  const viewport=new EventTarget();Object.assign(viewport,{height:844,offsetTop:0,scale:1});
  Object.defineProperty(window,'visualViewport',{value:viewport});
 });
 await page.route('**/api/windows_status',r=>r.fulfill({json:{windows:{available:true,ready:true,version:'5.1',windows_home:'C:\\Users\\dmata',agents:['claude','codex']}}}));
 await app.open();await page.evaluate(()=>openNew());
 await expect(page.locator('#dlg')).toHaveClass(/windows-run/);
 await page.locator('#n_name').fill('myapp-auth');
 await page.evaluate(()=>{Object.assign(visualViewport,{height:410,offsetTop:130});visualViewport.dispatchEvent(new Event('resize'))});
 await expect(page.locator('#dlg')).toHaveCSS('top','130px');
 await page.evaluate(()=>new Promise(requestAnimationFrame));
 const box=await page.locator('#dlg').boundingBox();expect(box.height).toBeCloseTo(410,2);
 await expect(page.locator('#n_name')).toBeFocused();
 const field=await page.locator('#n_name').boundingBox();
 expect(field.y).toBeGreaterThanOrEqual(box.y);
 expect(field.y+field.height).toBeLessThanOrEqual(box.y+box.height);
});
