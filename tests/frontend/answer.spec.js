const {test,expect}=require('./fixtures');

test('full answer opens at the start of the latest reply when the wrapped screen only has its tail',async({app,page})=>{
  const start='Start of the latest answer';
  const end='End of the latest answer';
  const body=Array.from({length:520},(_,i)=>'Paragraph '+i+' with details that no longer fit on the wrapped terminal screen.').join('\n\n');
  const turns=[
    {role:'user',text:'An earlier question'},
    {role:'assistant',text:'An earlier reply'},
    {role:'user',text:'The latest question'},
    {role:'assistant',text:'## '+start+'\n\n'+body+'\n\n'+end},
  ];
  app.sessions[0].preview='Only the last terminal lines remain.\n'+end;
  let truncated=false;
  await page.route('https://panel.test/api/session_info?*',route=>route.fulfill({json:{supported:true}}));
  await page.route('https://panel.test/api/conversation?*',route=>route.fulfill({json:{supported:true,turns,reply_truncated:truncated}}));
  await app.open({width:390,height:844});
  const screen=page.locator('#pre > .ln');
  await expect(screen.filter({hasText:end})).toBeVisible();
  await expect(screen.filter({hasText:start})).toHaveCount(0);
  await page.locator('#msg').fill('Keep this draft');
  await page.getByRole('button',{name:'Полный ответ'}).click();
  const reader=page.locator('#talk_view'),first=reader.getByRole('heading',{name:start});
  await expect(first).toBeInViewport();
  const last=reader.getByText(end,{exact:true});
  await last.scrollIntoViewIfNeeded();
  await expect(last).toBeInViewport();
  const earlier=reader.getByText('An earlier reply',{exact:true});
  await earlier.scrollIntoViewIfNeeded();
  await expect(earlier).toBeInViewport();
  await expect(page.locator('#talk_truncated')).toBeHidden();
  truncated=true;
  await page.evaluate(()=>refreshConversation());
  await expect(page.locator('#talk_truncated')).toBeVisible();
  await reader.getByRole('button',{name:'Закрыть'}).click();
  await expect(reader).toBeHidden();
  await expect(page.locator('#msg')).toHaveValue('Keep this draft');
});
