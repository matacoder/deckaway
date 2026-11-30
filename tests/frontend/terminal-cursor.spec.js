const {test,expect}=require('./fixtures');

for(const delayed of [false,true]){
  test('embedded terminal keeps a steady real cursor '+(delayed?'with late ttyd initialization':'on attach'),async({app,page})=>{
    app.sessions=app.sessions.slice(0,1);
    await page.route('https://panel.test/t/?*',route=>route.fulfill({contentType:'text/html',body:
      '<script>const handlers = new Map();' +
      'const key = id => (id.prefix || "") + (id.intermediates || "") + id.final;' +
      'const termFixture = {' +
        'focus(){}, options:{cursorBlink:true,cursorStyle:"block"}, shown:true, focusReporting:false,' +
        'parser:{registerOscHandler(){},registerCsiHandler(id,fn){handlers.set(key(id),fn)}},' +
        'receive(id,params){' +
          'if(handlers.get(id)?.(params))return;' +
          'if(id===" q"){this.options.cursorStyle=params[0]===3?"underline":"bar";this.options.cursorBlink=true}' +
          'if(id==="?l"&&params.includes(25))this.shown=false;' +
          'if(id==="?h")for(const param of params){' +
            'if(param===12)this.options.cursorBlink=true;' +
            'if(param===25)this.shown=true;' +
            'if(param===1004)this.focusReporting=true;' +
          '}' +
        '}' +
      '};' +
      (delayed?'window.addEventListener("load",()=>setTimeout(()=>{window.term=termFixture},50));':'window.term=termFixture;')+
      '</script>'
    }));
    await app.open({mode:'term',width:1200,height:800});
    const iframe=await page.locator('#stage iframe.on').elementHandle();
    const frame=await iframe.contentFrame();
    await frame.waitForFunction(()=>window.term?.options.cursorBlink===false);
    await frame.evaluate(()=>window.term.receive(' q',[3]));
    expect(await frame.evaluate(()=>window.term.options)).toEqual({cursorBlink:false,cursorStyle:'underline'});
    await frame.evaluate(()=>window.term.receive('?l',[25]));
    expect(await frame.evaluate(()=>window.term.shown)).toBe(false);
    await frame.evaluate(()=>window.term.receive('?h',[12,25,1004]));
    expect(await frame.evaluate(()=>[window.term.options.cursorBlink,window.term.shown,window.term.focusReporting])).toEqual([false,true,true]);
  });
}
