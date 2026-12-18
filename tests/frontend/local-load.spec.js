const {test,expect}=require('./fixtures');

test('the local model load card shows what runs now and the tokens of the last hour',async({app,page})=>{
 const minute=Math.floor(Date.now()/60000),minutes=[];
 for(let i=0;i<60;i+=1)if(i%3)minutes.push([minute-59+i,2+i%4,4000+i*90,12000,1+i%5]);
 await page.route('**/api/local_load',r=>r.fulfill({json:{minute,minutes,requests:3,bindings:3,
  now:{requests:3,leases:2,agents:5,tokens_per_second:412.4,models:['qwen4-35b-a3b-heretic-basalt']}}}));
 await page.route('**/api/local_inference',r=>r.fulfill({json:{platform:'windows',recipes:[],state:{releases:[]}}}));
 await app.open({width:390,height:844});
 await page.locator('#b_settings').click();await page.locator('#tab_models').click();
 const card=page.locator('#local_load_card');
 await expect(card).toBeVisible();
 await expect(page.locator('#local_load_status')).toHaveText('412 ток/с · Агентов сейчас: 5');
 await expect(page.locator('#local_load_readout')).toContainText('Пик одновременно: 5');
 await expect(card.locator('#local_load_tokens rect')).toHaveCount(40);
 await card.locator('#local_load_tokens').click({position:{x:300,y:40}});
 await expect(page.locator('#local_load_readout')).toContainText('ток/мин');
 await card.screenshot({path:'test-results/local-load-hour.png'});
 await card.getByRole('button',{name:'Сутки',exact:true}).click();
 await expect(page.locator('#local_load_readout')).toContainText('Токенов за сутки');
 await card.screenshot({path:'test-results/local-load.png'});
});
