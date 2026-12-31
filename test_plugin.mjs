// Exercise the actual plugin's public lifecycle with an in-memory SDK substitute.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { randomUUID } from 'node:crypto';
import { test } from 'node:test';

async function load(control, remote=false) {
  let code = await readFile(new URL('./plugin/entry.mjs',import.meta.url),'utf8');
  if(control) code=code.replace('const control = false;', 'const control = true;');
  const plugin=(await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'))).default;
  const calls=[], files=new Map(), root='__KANO_MAILBOX__/';
  let dispose;
  const app={id:'a', pluginId:'sample', name:'Demo', status:'stopped',path:'not-for-export'};
  const api={
    meta:{isRemoteServer:()=>remote,getKanoVersion:()=>'test',getPluginVersion:()=>'test'},
    fs:{exists:async p=>files.has(p),readFile:async p=>files.get(p),writeFile:async(p,v)=>files.set(p,v)},
    onDispose:cb=>{dispose=cb},logger:{warn:()=>{}},
    apps:{
      list:id=>id==='sample'?[app]:[],
      start:async id=>{calls.push(['start',id]);app.status='running'},
      stop:async id=>{calls.push(['stop',id]);app.status='stopped'},
      restart:async id=>{calls.push(['restart',id])},
      openTab:async (id,t)=>calls.push(['tab',id,t])
    },
    ui:{openServerManager:async()=>calls.push(['panel'])},
    models:{list:async()=>[{file_name:'example.bin',size:1048576,full_path:'private'}],
      openMarket:async q=>calls.push(['market',q])},
    downloads:{list:()=>[{name:'hello',status:'pending',filePath:'private'}]},
    system:{getSnapshot:()=>({cpuPercent:2.1,gpus:[],memory:{}})}
  };
  let next;
  async function intercept(fn) {
    const real=globalThis.setTimeout;
    globalThis.setTimeout=cb=>{next=cb;return 0};
    try {await fn()} finally {globalThis.setTimeout=real}
  }
  await intercept(()=>plugin.activate(api));
  async function run(action,opts={}) {
    files.delete(root+'reply.json');
    const msg={id:randomUUID().replaceAll('-',''),action,expires:Date.now()+12000,plugins:['sample'],app_id:'a',...opts};
    files.set(root+'request.json',JSON.stringify(msg));
    if(next) await intercept(next);
    return JSON.parse(files.get(root+'reply.json') || 'null');
  }
  return {calls,run,close:()=>dispose?.()};
}

test('public fields only, no remote operation',async()=>{
  const s=await load(false);
  for(const a of ['status','apps','hardware','downloads','models']) {
    const r=await s.run(a);
    assert.equal(r.ok,true);
    assert.doesNotMatch(JSON.stringify(r.value),/private|not-for-export/);
  }
  assert.equal((await s.run('start')).ok,false);
  assert.deepEqual(s.calls,[]);
  s.close();
  const remote=await load(true,true);
  assert.equal(await remote.run('start'),null);
  assert.deepEqual(remote.calls,[]);
});

test('lifecycle, navigation, duplicate and expiry guards',async()=>{
  const s=await load(true);
  const id='f'.repeat(32);
  assert.equal(await s.run('start',{expires:0}),null);
  assert.equal((await s.run('start',{app_id:'missing'})).ok,false);
  assert.equal((await s.run('start',{id})).ok,true);
  assert.equal(await s.run('start',{id}),null);
  assert.equal((await s.run('stop')).ok,false);
  await s.run('restart',{confirm:true});
  await s.run('open_tab',{target:'sample:editor'});
  await s.run('hardware_panel');
  await s.run('model_market',{target:'example'});
  await s.run('stop',{confirm:true});
  assert.deepEqual(s.calls,[['start','a'],['restart','a'],['tab','a','sample:editor'],['panel'],['market','example'],['stop','a']]);
  s.close();
});
