/** @jest-environment node */
const {WINDOWS_AGENTS,WINDOWS_INSTALLABLE,mntToWindowsPath,windowsRoot,windowsFolder,windowsState}=require('../../frontend/windows');
const {boot,settle}=require('./harness');

test('Windows runtime supports Claude, Codex, Antigravity and terminal',()=>{
  expect(WINDOWS_AGENTS).toEqual(['claude','codex','antigravity','shell']);
  expect(WINDOWS_INSTALLABLE).toEqual(['claude','codex','antigravity']);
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

test('WSL /mnt paths convert to Windows paths',()=>{
  expect(mntToWindowsPath('/mnt/c/Users/dmata/dev/app')).toBe('C:\\Users\\dmata\\dev\\app');
  expect(mntToWindowsPath('/mnt/d')).toBe('D:\\');
  expect(mntToWindowsPath('/home/dev/app')).toBe('');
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
    expect(win.problems).toEqual([]);
  }finally{
    win.close();
  }
});
