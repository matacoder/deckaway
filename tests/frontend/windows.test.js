/** @jest-environment node */
const {WINDOWS_AGENTS,WINDOWS_INSTALLABLE,mntToWindowsPath,sessionDisplayPath,sessionShortPath,sessionRuntimeTag,sessionWhereTooltip,windowsRoot,windowsFolder,windowsState}=require('../../frontend/windows');
const {breadcrumbParts,displayFilePath,joinFilePath}=require('../../frontend/files');
const {boot,settle}=require('./harness');

test('Windows runtime supports Claude, Codex, Antigravity, Pi and terminal',()=>{
  expect(WINDOWS_AGENTS).toEqual(['claude','codex','antigravity','pi','shell']);
  expect(WINDOWS_INSTALLABLE).toEqual(['claude','codex','antigravity','pi']);
});

test('Windows project root defaults to dev under Windows home and honors configured directory',()=>{
  windowsState.status={windows_home:'C:\\Users\\dmata'};
  expect(windowsRoot()).toBe('C:\\Users\\dmata\\dev');
  expect(windowsFolder('myapp')).toBe('C:\\Users\\dmata\\dev\\myapp');
  expect(windowsFolder('')).toBe('C:\\Users\\dmata\\dev\\project');
  windowsState.status={windows_home:'C:\\Users\\dmata',projects_dir:'C:\\Users\\dmata\\work\\'};
  expect(windowsRoot()).toBe('C:\\Users\\dmata\\work');
  expect(windowsFolder('api')).toBe('C:\\Users\\dmata\\work\\api');
  windowsState.status=null;
  expect(windowsRoot()).toBe('');
  expect(windowsFolder('api')).toBe('');
});

test('WSL /mnt paths convert to Windows paths and display clearly per runtime',()=>{
  expect(mntToWindowsPath('/mnt/c/Users/dmata/dev/app')).toBe('C:\\Users\\dmata\\dev\\app');
  expect(mntToWindowsPath('/mnt/d')).toBe('D:\\');
  expect(mntToWindowsPath('/home/dev/app')).toBe('');
  const winSession={name:'check',runtime:'windows',path:'/mnt/c/Users/dmata/pc'};
  const wslSession={name:'deck',runtime:'',path:'/home/dev/dev/agent-deck'};
  expect(sessionDisplayPath(winSession)).toBe('C:\\Users\\dmata\\pc');
  expect(sessionShortPath(winSession)).toBe('C:\\Users\\dmata\\pc');
  expect(sessionShortPath({runtime:'windows',path:'/mnt/c/Users/dmata/dev/app'})).toBe('C:\\…\\app');
  expect(sessionDisplayPath(wslSession)).toBe('~/dev/agent-deck');
  expect(sessionRuntimeTag(winSession,{wsl:true})).toBe('Windows');
  expect(sessionRuntimeTag(wslSession,{wsl:true})).toBe('WSL');
  expect(sessionRuntimeTag(wslSession,{wsl:false})).toBe('');
  expect(sessionWhereTooltip(winSession,'RED',{wsl:true})).toBe('RED · Windows (PowerShell) · C:\\Users\\dmata\\pc');
  expect(sessionWhereTooltip(wslSession,'RED',{wsl:true})).toBe('RED · Linux (WSL) · ~/dev/agent-deck');
});

test('file browser breadcrumbs and paths work for home, Windows drives and root',()=>{
  expect(breadcrumbParts({path:'/home/dev/app',home:'/home/dev'})).toEqual([['~','/home/dev'],['app','/home/dev/app']]);
  expect(breadcrumbParts({path:'/mnt/c/Users/dmata/pc',home:'/home/dev'})).toEqual([
    ['C:\\','/mnt/c'],['Users','/mnt/c/Users'],['dmata','/mnt/c/Users/dmata'],['pc','/mnt/c/Users/dmata/pc'],
  ]);
  expect(breadcrumbParts({path:'/mnt/c/Users/dmata/pc',home:'/mnt/c/Users/dmata',runtime:'windows'},s=>s)).toEqual([
    ['Диски','windows-drives'],['C:\\','/mnt/c'],['Users','/mnt/c/Users'],['dmata','/mnt/c/Users/dmata'],['pc','/mnt/c/Users/dmata/pc'],
  ]);
  expect(breadcrumbParts({path:'windows-drives',home:'/mnt/c/Users/dmata',runtime:'windows'},s=>s)).toEqual([
    ['Диски','windows-drives'],
  ]);
  expect(breadcrumbParts({path:'/opt/agent-deck',home:'/home/dev'})).toEqual([
    ['/','/'],['opt','/opt'],['agent-deck','/opt/agent-deck'],
  ]);
  expect(displayFilePath('/mnt/c/Users/dmata/pc/README.md','/home/dev')).toBe('C:\\Users\\dmata\\pc\\README.md');
  expect(displayFilePath('windows-drives','/mnt/c/Users/dmata')).toBe('');
  expect(joinFilePath('/','opt')).toBe('/opt');
  expect(joinFilePath('/opt','app')).toBe('/opt/app');
});

test('native drive paths stay native in the file browser',()=>{
  const root='D:\\',project='D:\\projects\\DeckAway';
  expect(breadcrumbParts({path:project,runtime:'windows'},s=>s)).toEqual([
    ['Диски','windows-drives'],[root,root],['projects','D:\\projects'],['DeckAway',project],
  ]);
  expect(joinFilePath(project,'notes.md')).toBe(project+'\\notes.md');
});

test('session header shows Windows badge and Windows path, and local open folder button appears when on this computer',async()=>{
  const opened=[];
  const win=boot({
    '/api/sessions':()=>({
      host:{platform:'wsl',wsl:true,can_open_folder:true},
      sessions:[{name:'icloud',agent:'claude',running:true,path:'/mnt/c/Users/dmata/pc',runtime:'windows',group:'pc',created:1,activity:1}],
    }),
    '/api/decks':()=>({decks:[],discovery:{phase:'idle',results:[]}}),
    '/api/network':()=>({name:'RED',public_url:'',bind_host:'127.0.0.1',bind_port:8790}),
    '/api/files':()=>({path:'/mnt/c/Users/dmata/pc',home:'/home/dev',parent:'/mnt/c/Users/dmata',entries:[{name:'notes.txt',dir:false,size:10}]}),
    '/api/open_folder':(_,options)=>{const body=JSON.parse(options.body);opened.push(body);return {ok:true,path:'/mnt/c/Users/dmata/pc'}},
    '/api/locales':()=>({languages:[{code:'ru',name:'Русский'}]}),
  });
  const $=id=>win.document.getElementById(id);
  try{
    await settle();
    win.setManualHere('');
    win.renderTitle();
    win.renderSessionContainers();
    expect($('title').textContent).toContain('Windows');
    expect($('title').textContent).toContain('C:\\Users\\dmata\\pc');
    expect($('title').textContent).not.toContain('/mnt/c/');
    expect($('session_open_folder').hidden).toBe(false);
    $('session_open_folder').click();
    await settle();
    expect(opened.at(-1)).toEqual({name:'icloud'});

    await win.openProject('files');
    await settle();
    const openBtn=$('files_body').querySelector('.files-open-local');
    expect(openBtn).not.toBeNull();
    openBtn.click();
    await settle();
    expect(opened.at(-1)).toEqual({path:'/mnt/c/Users/dmata/pc'});
    expect(win.problems.filter(p=>!p.includes('window.focus'))).toEqual([]);
  }finally{
    win.close();
  }
});

test('new session dialog in Windows shows dev folders, recent projects, remembers runtime, and installs Antigravity',async()=>{
  const calls=[];
  const win=boot({
    '/api/sessions':()=>({sessions:[]}),
    '/api/decks':()=>({decks:[],discovery:{phase:'idle',results:[]}}),
    '/api/network':()=>({name:'pc',public_url:'',bind_host:'100.64.0.1',bind_port:8790}),
    '/api/windows_status':()=>({windows:{
      available:true,ready:true,version:'5.1.22621',home:'/mnt/c/Users/dmata',
      windows_home:'C:\\Users\\dmata',projects_dir:'C:\\Users\\dmata\\dev',
      admin:false,agents:['claude','codex'],signed_in:{claude:true,codex:true},
    }}),
    '/api/projects':(target)=>{
      if(target.searchParams.get('runtime')==='windows'){
        return {
          root:'C:\\Users\\dmata\\dev',
          projects:['win-api','legacy'],
          folders:[
            {name:'win-api',changed:1790000000,path:'C:\\Users\\dmata\\dev\\win-api'},
            {name:'legacy',changed:1789990000,path:'C:\\Users\\dmata\\legacy',outside:true},
          ],
        };
      }
      return {root:'/home/dev/dev',projects:['linux-app'],folders:[{name:'linux-app',changed:1790000000}]};
    },
    '/api/agent_install':(_,options)=>{
      const body=JSON.parse(options.body);
      calls.push(body);
      return {name:'install-win-'+body.agent};
    },
    '/api/project_directory':()=>({directory:'/home/dev/dev'}),
    '/api/locales':()=>({languages:[{code:'ru',name:'Русский'}]}),
  });
  const $=id=>win.document.getElementById(id);
  try{
    await settle();
    await win.openNew();
    await settle();

    expect($('dlg').classList.contains('windows-run')).toBe(true);
    expect($('n_name').autocomplete).toBe('off');
    win.pickRuntime('windows');
    await settle();
    expect(win.localStorage.getItem('cc.runtime')).toBe('windows');
    expect($('n_folders').hidden).toBe(false);
    expect($('n_folders_state').textContent).toContain('C:\\Users\\dmata\\dev');
    const rows=$('n_folders_list').querySelectorAll('.repo');
    expect(rows.length).toBe(2);
    rows[0].click();
    expect($('n_winpath').value).toBe('C:\\Users\\dmata\\dev\\win-api');
    expect($('n_name').value).toBe('win-api');

    win.pickAgent('antigravity');
    expect($('n_readiness').hidden).toBe(false);
    expect($('n_agent_status').textContent).toContain('не установлен в Windows');
    expect($('n_agent_step').hidden).toBe(false);
    $('n_agent_step').click();
    await settle();
    expect(calls.at(-1)).toEqual({agent:'antigravity',runtime:'windows'});

    await win.openSettings('agents');
    await settle();
    const winCard=$('agent_cards').querySelector('[data-card="windows-agents"]');
    expect(winCard).not.toBeNull();
    expect(winCard.textContent).toContain('Antigravity CLI');
    expect($('win_project_dir_box').hidden).toBe(false);
    expect($('win_project_directory').value).toBe('C:\\Users\\dmata\\dev');
    expect(win.problems.filter(p=>!p.includes('window.focus'))).toEqual([]);
  }finally{
    win.close();
  }
});
