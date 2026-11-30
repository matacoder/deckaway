/** @jest-environment node */
const {boot,DECK,routesFor,session,settle}=require('./harness');

const model='qwen/qwen3.8-27b',profileId='a'.repeat(24),releaseId='b'.repeat(24);
const source={kind:'lmstudio',profile:profileId,model};
const recipe={id:'qwen38-official-v1',name:'Qwen3.8 27B',version:1,min_vram_mib:24000,
  source:'https://example.com/recipe',model:{size:16810714336,alias:model},runtime:{version:'b12847'},parameters:{context:131072}};
const gpu={id:'GPU-demo',name:'NVIDIA GeForce RTX 3090',eligible:true,total_mib:24576,free_mib:24162};
const candidate={id:'cache',path:'/mnt/models/qwen.gguf',size:recipe.model.size,source:'custom'};
const inventory={supported:true,reason:'',gpus:[gpu],candidates:[candidate,{id:'other',path:'/tmp/other.gguf',size:1}],free_disk_bytes:4e10};
const noGPU={supported:false,reason:'nvidia_unavailable',gpus:[],candidates:[]};
const idle={active:null,previous:null,running:false,releases:[],job:null};
const running={...idle,active:releaseId,running:true,releases:[{id:releaseId,profile_id:profileId,name:recipe.name}]};
const profile={id:profileId,status:'online',managed_release:releaseId,name:recipe.name,models:[{id:model,name:model}]};
const harnesses={claude:{installed:true,session:''},pi:{installed:false,session:''}};
const payload=state=>({recipes:[recipe],state,harnesses});
let window, field;
function start(extra={},setup){
  window=boot({
    ...routesFor({local:()=>({sessions:[session('alpha')]})}),
    '/api/lmstudio':()=>({profiles:[],discovery:{phase:'idle'}}),
    '/api/local_inference':()=>payload(idle),
    '/api/local_inventory':()=>({inventory}),
    '/api/locales':()=>({languages:[]}),
    ...extra
  },undefined,setup);
  field=id=>window.document.getElementById(id);
  return window;
}
async function openModels(){
  await window.openSettings('models');
  await settle();
}
afterEach(()=>window?.close());

test('scans a custom model directory and submits the selected recipe, GPU, cache and harness choice',async()=>{
  const scans=[],installs=[];
  start({
    '/api/local_inventory':(_,r)=>{scans.push(JSON.parse(r.body));return {inventory}},
    '/api/local_install':(_,r)=>{
      installs.push(JSON.parse(r.body));
      return {state:{...idle,job:{action:'install',state:'running',phase:'download',done:50,total:100}}};
    }
  });
  await openModels();
  expect(field('local_candidate').value).toBe('cache');
  expect([...field('local_candidate').options].map(x=>x.value)).toEqual(['cache','']);
  expect(field('local_install_agents').checked).toBe(true);
  field('local_root').value='/mnt/models';
  field('local_root').dispatchEvent(new window.Event('input'));
  expect(field('local_install').disabled).toBe(true);
  await window.scanLocalModels();
  expect(scans).toEqual([{roots:[]},{roots:['/mnt/models']}]);
  await window.installLocalModel();
  expect(installs).toEqual([{recipe_id:recipe.id,gpu_id:gpu.id,candidate_id:candidate.id,roots:['/mnt/models'],harnesses:true}]);
  expect(field('local_progress').hidden).toBe(false);
  expect(field('local_progress').position).toBe(0.5);
  expect(field('local_progress_label').textContent).toContain('Загрузка файлов');
  expect(field('local_install').disabled).toBe(true);
});

test('shows unsupported hardware and ignores a late answer from the previous computer',async()=>{
  let markRequested,finish,remoteRequested;
  const requested=new Promise(r=>markRequested=r);
  start({
    '/api/local_inference':()=>{markRequested();return new Promise(r=>finish=r)},
    ['/deck/'+DECK+'/api/local_inference']:()=>{remoteRequested=true;return payload(idle)},
    ['/deck/'+DECK+'/api/local_inventory']:()=>({inventory:noGPU})
  });
  window.openSettings('models');
  await requested;
  window.switchDeck(DECK);
  await openModels();
  finish(payload(running));
  await settle();
  expect(remoteRequested).toBe(true);
  expect(field('local_running').textContent).toBe('Модель не установлена');
  expect(field('local_options').hidden).toBe(true);
  expect(field('local_inventory_status').textContent).toContain('nvidia-smi');
});

test('pauses progress polling when hidden and retains the edited path and focus',async()=>{
  let hidden=false,count=0,poll;
  start({'/api/local_inference':()=>{count++;return payload({...idle,job:{state:'running',phase:'verify'}})}},win=>{
    Object.defineProperty(win.document,'hidden',{get:()=>hidden});
    const schedule=win.setTimeout.bind(win);
    win.setTimeout=(fn,ms,...args)=>{
      if(fn.name==='refreshLocalSetup')poll=fn;
      return schedule(fn,ms,...args);
    };
  });
  await openModels();
  const path=field('local_root');
  path.value='/custom/partial';path.focus();path.dispatchEvent(new window.Event('input'));
  expect(poll).toBeDefined();
  hidden=true;window.document.dispatchEvent(new window.Event('visibilitychange'));
  await poll();
  expect(count).toBe(1);
  hidden=false;window.document.dispatchEvent(new window.Event('visibilitychange'));
  await settle();
  expect(count).toBe(2);
  expect(path.value).toBe('/custom/partial');
  expect(window.document.activeElement).toBe(path);
});

test('Claude and Pi can select a managed model without a subscription and keep a stopped choice explicit',async()=>{
  let status='online';
  start({
    '/api/lmstudio':()=>({profiles:[{...profile,status}],discovery:{phase:'idle'}}),
    '/api/agents':()=>({claude:{installed:true,logged_in:false},pi:{installed:true,logged_in:false}})
  });
  await window.openNew();
  await settle();
  const sourceField=field('n_source');
  sourceField.value=JSON.stringify(source);sourceField.dispatchEvent(new window.Event('change'));
  expect(field('n_agent_status').textContent).toBe('Готов к запуску');
  status='offline';
  await window.refreshLMModels();
  expect(sourceField.value).toBe(JSON.stringify(source));
  expect(sourceField.selectedOptions[0].disabled).toBe(true);
  expect(field('n_agent_status').textContent).toBe('Запустите установленную модель');
  status='online';
  await window.refreshLMModels();
  window.pickAgent('pi');
  expect(sourceField.value).toBe(JSON.stringify(source));
  expect(field('n_agent_status').textContent).toBe('Готов к запуску');
});
