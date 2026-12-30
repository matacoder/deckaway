const fs=require('fs');
const path=require('path');

const root=path.join(__dirname,'../../frontend');
const read=name=>fs.readFileSync(path.join(root,name),'utf8');
const style=read('style.css'),themes=read('themes.css');
const plain=css=>css.replace(/\/\*[\s\S]*?\*\//g,'');
const scripts=fs.readdirSync(root).filter(name=>name.endsWith('.js')).map(read).join('\n');

const SCALE=/^--(?:t-\d+|s-\d+|label-gap|h-sm|h|tap)$/;
// A drawing and the marks of a chart keep their own sizes; code has the size its owner chose.
const OWN_TEXT_SIZE=[/\.arch-map /,/\.load-axis/];

test('every token the styles use exists: a misspelt one silently drops its rule',()=>{
  const defined=new Set([...plain(style+themes).matchAll(/(--[\w-]+)\s*:/g)].map(m=>m[1]));
  // Sizes measured by the page (a sidebar's width, a menu's place) are set by its scripts.
  for(const [,name] of scripts.matchAll(/["'](--[\w-]+)["']/g))defined.add(name);
  const missing=[...plain(style+themes).matchAll(/var\((--[\w-]+)/g)].map(m=>m[1]).filter(name=>!defined.has(name));
  expect([...new Set(missing)]).toEqual([]);
});

test('text sizes come from the scale',()=>{
  const stray=[];
  for(const [,selector,body] of plain(style+themes).matchAll(/([^{}]+)\{([^{}]*)\}/g)){
    if(OWN_TEXT_SIZE.some(own=>own.test(selector)))continue;
    for(const [declaration] of body.matchAll(/(?:^|;)\s*font(?:-size)?\s*:[^;]*/g)){
      const size=declaration.replace(/var\(--code-font,\s*\d+px\)/g,'').replace(/\/\s*[\d.]+px/,'');
      if(/[\d.]+px/.test(size)&&!/max\(16px,\)/.test(size))stray.push(selector.trim()+' {'+declaration.replace(/^;/,'').trim()+'}');
    }
  }
  expect(stray).toEqual([]);
});

test('themes change colours and corners, never the scale',()=>{
  const names=[...plain(themes).matchAll(/(--[\w-]+)\s*:/g)].map(m=>m[1]);
  expect(names.length).toBeGreaterThan(0);
  expect(names.filter(name=>SCALE.test(name))).toEqual([]);
});
