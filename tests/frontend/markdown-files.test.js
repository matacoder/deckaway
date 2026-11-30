/** @jest-environment node */
const {boot}=require('./harness');

const path='/home/demo/article.md';
async function open(content){
  const w=boot({
    '/api/file':()=>({path,content}),
    '/api/files':()=>({path:'/home/demo',home:'/home/demo',entries:[]}),
  });
  await w.openFile(path);
  return w;
}
const reader=w=>w.document.querySelector('#files_body');
const click=(w,label)=>[...reader(w).querySelectorAll('button')].find(button=>button.textContent===label).click();

test('a long Markdown file renders in pages and can switch to source and back',async()=>{
  const article=Array.from({length:70},(_,i)=>[
    '## Раздел '+(i+1),
    '**Описание.** '+('Проверяем, как отображается длинная статья. '.repeat(15)),
    '',
  ].join('\n')).join('\n');
  expect(article.length).toBeGreaterThan(32768);
  const w=await open(article);
  try{
    const box=reader(w);
    expect(box.querySelector('.md h2').textContent).toBe('Раздел 1');
    expect(box.querySelector('.md strong').textContent).toBe('Описание.');
    click(w,'Следующая страница');
    const heading=box.querySelector('.md h2');
    expect(Number(heading.dataset.line)).toBeGreaterThan(1);
    expect(article.split('\n')[Number(heading.dataset.line)-1]).toBe('## '+heading.textContent);
    click(w,'Текст');
    expect(box.querySelector('.files-view')).not.toBeNull();
    click(w,'Просмотр');
    expect(box.querySelector('.md h2').dataset.line).toBe(heading.dataset.line);
    click(w,'Предыдущая страница');
    expect(box.querySelector('.md h2').dataset.line).toBe('1');
  }finally{w.close()}
});

test('oversized fenced code and tables retain formatting and source ranges on the next page',async()=>{
  const code=Array.from({length:410},(_,i)=>'code '+(i+1));
  const rows=Array.from({length:405},(_,i)=>'| Ряд '+(i+1)+' | Значение |');
  const w=await open(['```text',...code,'```','','| Название | Данные |','|---|---|',...rows].join('\n'));
  try{
    const box=reader(w);
    expect(box.querySelector('pre').dataset.end).toBe('400');
    click(w,'Следующая страница');
    expect(box.querySelector('pre code').textContent).toBe(code.slice(399).join('\n'));
    expect(box.querySelector('pre').dataset.line).toBe('401');
    expect(box.querySelector('pre').dataset.end).toBe('412');
    click(w,'Следующая страница');
    expect(box.querySelector('th').textContent).toBe('Название');
    click(w,'Следующая страница');
    expect(box.querySelector('th').textContent).toBe('Название');
    expect(box.querySelector('td').textContent).toBe('Ряд 399');
    expect(box.querySelector('.md-table').dataset.line).toBe('814');
  }finally{w.close()}
});

test('one huge line has a bounded preview followed by normal rendered content',async()=>{
  const long='x'.repeat(60000);
  const w=await open(long+'\n\n# Следующий раздел');
  try{
    const box=reader(w);
    expect(box.textContent).toContain('Строка слишком длинная для просмотра');
    expect(box.querySelector('pre').textContent.length).toBeLessThan(600);
    click(w,'Текст');
    expect(box.querySelector('.files-view .code').textContent).toBe(long);
    click(w,'Просмотр');
    click(w,'Следующая страница');
    expect(box.querySelector('.md h1').dataset.line).toBe('3');
  }finally{w.close()}
});
