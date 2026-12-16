const {test,expect,session}=require('./fixtures');

const fill=async page=>page.evaluate(()=>{
  $("session_meta").hidden=false;$("session_where").hidden=false;$("session_open_folder").hidden=false;
  $("session_containers_box").hidden=false;$("session_containers_name").textContent="MacBook-Pro-Denis.local";
  $("session_computer").textContent="MacBook-Pro-Denis.local · этот компьютер";
  $("ctx_age_box").hidden=false;$("ctx_age").textContent="12д 07ч";$("ctx_text").textContent="Контекст 332k";$("ctx").dataset.level="full";
});
const box=locator=>locator.boundingBox();
const apart=(a,b)=>a.x+a.width<=b.x+0.5||b.x+b.width<=a.x+0.5||a.y+a.height<=b.y+0.5||b.y+b.height<=a.y+0.5;

for(const width of [900,1100,1500]){
  test(`the session status line never overlaps its parts at ${width}px`,async({app,page},info)=>{
    test.skip(info.project.name!=='chromium','a desktop window');
    app.sessions=[session('demo',{agent:'claude'})];
    await app.open({width,height:700,active:'demo'});
    await fill(page);
    const parts=[await box(page.locator('#session_computer_box')),await box(page.locator('#session_open_folder')),await box(page.locator('#ctx_age_box')),await box(page.locator('#ctx_text')),await box(page.locator('#session_containers_box'))];
    for(let i=0;i<parts.length;i+=1)for(let j=i+1;j<parts.length;j+=1)expect(apart(parts[i],parts[j]),`${i} and ${j} overlap`).toBe(true);
    await page.locator('#session_meta').screenshot({path:`test-results/session-meta-${width}.png`});
  });
}

test('on a phone the computer line sits under the buttons and the context',async({app,page},info)=>{
  test.skip(info.project.name!=='webkit-iphone','a phone');
  app.sessions=[session('demo',{agent:'claude'})];
  await app.open({width:390,height:844,active:'demo'});
  await fill(page);
  const visible=[];
  for(const id of ['b_talk','b_compact','ctx_age_box','ctx_text','session_computer_box','session_open_folder','session_containers_box']){
    const b=await box(page.locator('#'+id));if(b&&b.width)visible.push(b);
  }
  for(let i=0;i<visible.length;i+=1)for(let j=i+1;j<visible.length;j+=1)expect(apart(visible[i],visible[j]),`${i} and ${j} overlap`).toBe(true);
  await page.locator('#session_meta').screenshot({path:'test-results/session-meta-phone.png'});
});
