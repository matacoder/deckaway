/** @jest-environment jsdom */
const fs=require('fs'),path=require('path');
const source=fs.readFileSync(path.join(__dirname,'../../frontend/images.js'),'utf8');
const pick=name=>{const at=source.indexOf('function '+name+'(');let depth=0,i=source.indexOf('{',at);for(;i<source.length;i++){if(source[i]==='{')depth++;else if(source[i]==='}'&&!--depth)break}return source.slice(at,i+1)};
const el=(tag,cls)=>{const n=document.createElement(tag);if(cls)n.className=cls;return n};
const make=new Function('el','tr','activePath','openViewer',`let selectedDeck="d",connection="online";const missingImages=new Map(),MISSING_FOR=60000;
${pick('imageUrl')}\n${pick('imageMissing')}\n${pick('stripKey')}\n${pick('keptStrips')}\n${pick('imageStrip')}\nreturn {keptStrips,imageStrip};`);
const {keptStrips,imageStrip}=make(el,t=>t,p=>p,()=>{});

test('the same picture shown twice keeps both strips on the next redraw (the last one used to be rebuilt)',()=>{
  const box=el('pre');
  const first=imageStrip('s',['/tmp/a.png']),second=imageStrip('s',['/tmp/a.png']);
  box.append(first,second);
  const kept=keptStrips(box);
  expect(imageStrip('s',['/tmp/a.png'],kept)).toBe(first);
  expect(imageStrip('s',['/tmp/a.png'],kept)).toBe(second);
  expect(imageStrip('s',['/tmp/a.png'],kept)).not.toBe(second);  // a third copy is new
});
