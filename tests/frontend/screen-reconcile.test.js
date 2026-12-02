/** @jest-environment jsdom */
const fs=require('fs'),path=require('path');
const source=fs.readFileSync(path.join(__dirname,'../../frontend/screen.js'),'utf8');
const pick=name=>{const at=source.indexOf('function '+name+'(');let depth=0,i=source.indexOf('{',at);for(;i<source.length;i++){if(source[i]==='{')depth++;else if(source[i]==='}'&&!--depth)break}return source.slice(at,i+1)};
const glyphs=source.match(/const CELL_GLYPHS=.*;/)[0];
const make=new Function('screenHistory','el',`${glyphs}\n${pick('cellText')}\n${pick('screenReconcile')}\nreturn {cellText,screenReconcile};`);
const el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n};
const history={node:null};
const {cellText,screenReconcile}=make(history,el);
const line=t=>el('div','ln',t);
const strip=k=>{const n=el('div','img-strip');n.dataset.key=k;return n};

test('a spinner symbol takes one cell and the text stays the same',()=>{
  const span=el('span','');cellText(span,'✻ Orbiting… ⏺ done');
  expect(span.textContent).toBe('✻ Orbiting… ⏺ done');
  expect([...span.querySelectorAll('.cell')].map(n=>n.textContent)).toEqual(['✻','⏺']);
});

test('unchanged lines and pictures stay the same nodes while the screen scrolls and its tail changes',()=>{
  const p=el('pre');const picture=strip('a');
  for(const n of [line('one'),line('two'),picture,line('spin 1')])p.append(n);
  const two=p.children[1];
  screenReconcile(p,[line('two'),picture,line('spin 2'),line('three')]);
  expect([...p.children].map(n=>n.textContent)).toEqual(['two','','spin 2','three']);
  expect(p.children[0]).toBe(two);expect(p.children[1]).toBe(picture);
});

test('a full change replaces everything, the earlier conversation at the top included (it is put back when wanted)',()=>{
  const p=el('pre');p.append(el('section','earlier','before'),line('a'),line('b'));
  screenReconcile(p,[line('x'),strip('k'),line('y')]);
  expect([...p.children].map(n=>n.className+':'+n.textContent)).toEqual(['ln:x','img-strip:','ln:y']);
});

const {repeatedBlocks,dropRuns}=require('../../frontend/screen.js');
test('a header redrawn on every resize is shown once, the last copy; ordinary repeats stay',()=>{
  const header=pad=>['▐▛███▜▌ Claude Code v2','▝▜█████▛▘ Opus 5.5',pad+'~\\dev\\3090',''];
  const texts=[...header(''),...header(''),...header('  '),'Updated: 53 features','ok','ok','',''];
  expect([...repeatedBlocks(texts)]).toEqual([0,1,2,3,4,5,6,7]);
  expect(repeatedBlocks(['a','','a','','b']).size).toBe(0);  // one filled line is not a block
});
test('a rule glued to the next line is cut off its text, styles kept',()=>{
  expect(dropRuns([{text:'────',style:{dim:true}},{text:'──> Try',style:{}}],6)).toEqual([{text:'> Try',style:{}}]);
});

test('a picture further down stays in place when the lines before it are gone, never moved',()=>{
  const p=el('pre'),picture=strip('a');
  for(const n of [line('one'),line('spin 1'),picture,line('tail')])p.append(n);
  const moved=[];new MutationObserver(list=>{for(const m of list)for(const n of m.removedNodes)moved.push(n)}).observe(p,{childList:true});
  screenReconcile(p,[line('one'),picture,line('tail 2')]);
  return Promise.resolve().then(()=>{
    expect([...p.children].map(n=>n.className+':'+n.textContent)).toEqual(['ln:one','img-strip:','ln:tail 2']);
    expect(p.children[1]).toBe(picture);expect(moved).not.toContain(picture);
  });
});
