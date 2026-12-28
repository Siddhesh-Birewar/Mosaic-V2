import assert from 'node:assert/strict';
import {test} from 'node:test';
import {readFileSync} from 'node:fs';
import {dailyViews,viewFor} from '../lib/workspace/navigation.ts';
import {badgeLabels,decodeSlots,pressureMessage} from '../lib/power/status.ts';
import {handle} from '../app/api/power/operation/route.ts';
const token='synthetic-backend-token-only', cookie='b'.repeat(64), origin='http://127.0.0.1:3140';
Object.assign(process.env,{MOSAIC_API_TOKEN:token,MOSAIC_FRONTEND_ORIGIN:origin,MOSAIC_BACKEND_ORIGIN:'http://127.0.0.1:8000',MOSAIC_NATIVE_MODE:'real',MOSAIC_NATIVE_DESKTOP_SESSION:cookie,MOSAIC_NATIVE_SESSION_EXPIRES:String(Date.now()+3600000)});
const req=(body,headers={})=>new Request(origin+'/api/power/operation',{method:'POST',headers:{host:'127.0.0.1:3140',origin,'x-mosaic-client':'i02','content-type':'application/json',cookie:`mosaic_desktop=${cookie}`,...headers},body:JSON.stringify(body)});
const slots={slot_a:{model:'qwen3:1.7b',state:'pinned',resident:true},slot_b:{model:null,state:'unloaded'},memory_pressure:'normal',estimated_mosaic_ram_bytes:2147483648};
test('five daily views route every wired workspace exactly once and exclude mock previews',()=>{
 assert.equal(dailyViews.length,5);
 const ids=dailyViews.flatMap(v=>v.tabs.map(t=>t.id));
 assert.equal(new Set(ids).size,ids.length);
 assert.deepEqual([...ids].sort(),['chat','voice','music','capture','notes','overview','calendar','tasks','learning','knowledge','projects','memory','automations','plugins','shortcuts','models','resources','settings'].sort());
 for(const view of dailyViews)for(const tab of view.tabs)assert.equal(viewFor(tab.id).id,view.id);
 assert.equal(ids.some(id=>['documents','activity','privacy'].includes(id)),false);
 const source=readFileSync(new URL('../components/mosaic-dashboard.tsx',import.meta.url),'utf8');
 assert.match(source,/dailyViews.map/);assert.match(source,/activeView.tabs.map/);assert.match(source,/selectSection\(tab.id\)/);
});
test('power requires same origin and exact unexpired desktop cookie; credentials cannot be supplied by the browser',async()=>{
 let calls=0;const fake=async()=>{calls++;return Response.json({slots});};
 for(const headers of [{origin:'https://evil.invalid'},{authorization:'Bearer ignored'},{'sec-fetch-site':'cross-site'},{host:'evil.invalid'}])assert.equal((await handle(req({op:'resources'},headers),fake)).status,403);
 for(const headers of [{cookie:''},{cookie:`mosaic_desktop=${'c'.repeat(64)}`}])assert.equal((await handle(req({op:'resources'},headers),fake)).status,401);
 const expires=process.env.MOSAIC_NATIVE_SESSION_EXPIRES;process.env.MOSAIC_NATIVE_SESSION_EXPIRES='0';assert.equal((await handle(req({op:'resources'}),fake)).status,401);process.env.MOSAIC_NATIVE_SESSION_EXPIRES=expires;
 process.env.MOSAIC_NATIVE_MODE='fixture';assert.equal((await handle(req({op:'resources'}),fake)).status,401);process.env.MOSAIC_NATIVE_MODE='real';
 assert.equal(calls,0);
});
test('power proxy rejects arbitrary operations, URLs, options, and nonboolean flags before fetch',async()=>{
 let calls=0;const fake=async()=>{calls++;return Response.json({});};
 for(const body of [{op:'act'},{op:'toString'},{op:'resources',url:'http://evil.invalid'},{op:'boot',warm_heavy:'true'},{op:'sleep',include_pinned:1},{op:'shutdown',include_pinned:true},{op:'resources',warm_heavy:true}])assert.equal((await handle(req(body),fake)).status,400);
 assert.equal(calls,0);
});
test('resources forwards server credentials to the fixed endpoint and releases only typed telemetry',async()=>{
 const response=await handle(req({op:'resources'}),async(url,options)=>{
  assert.equal(url,'http://127.0.0.1:8000/health/resources');assert.equal(options.method,'GET');assert.equal(options.headers.Authorization,`Bearer ${token}`);assert.equal(options.cache,'no-store');assert.equal(options.redirect,'error');
  return Response.json({slots,secret:token,url:'http://evil.invalid'});
 });
 assert.equal(response.status,200);assert.equal(response.headers.get('cache-control'),'no-store');
 const body=await response.text();assert.equal(body.includes(token),false);assert.equal(body.includes('evil.invalid'),false);assert.deepEqual(JSON.parse(body),{slots:decodeSlots(slots)});
});
test('boot, sleep, shutdown use closed payloads and projected lifecycle receipts',async()=>{
 const receipts={boot:{status:'ready',slot_a:slots.slot_a,slot_b:{model:null,state:'not_requested'},memory_pressure:'normal',deferred_reason:null},sleep:{status:'sleeping',include_pinned:false,evicted_models:[],warnings:[]},shutdown:{status:'shutdown_requested',sqlite_checkpointed:true,workers_reaped:true,evicted_models:[],warnings:[]}};
 for(const op of ['boot','sleep','shutdown']){
  const response=await handle(req({op}),async(url,options)=>{assert.equal(url,`http://127.0.0.1:8000/power/${op}`);assert.equal(options.method,'POST');assert.deepEqual(JSON.parse(options.body),op==='boot'?{warm_heavy:false}:op==='sleep'?{include_pinned:false}:{});return Response.json({...receipts[op],debug:token});});
  assert.equal(response.status,200);assert.equal((await response.text()).includes(token),false);
 }
});
test('failures and malformed backend replies never relay raw server bodies',async()=>{
 for(const fake of [async()=>Response.json({detail:token},{status:503}),async()=>Response.json({slots:{...slots,slot_a:{model:token,state:'pinned'}}}),async()=>{throw Error(token);}]){
  const response=await handle(req({op:'resources'}),fake);assert.ok(response.status>=400);assert.equal((await response.text()).includes(token),false);
 }
});
test('badge labels preserve pinned, idle and unknown states and show pressure defense only when measured',()=>{
 const labels=badgeLabels(decodeSlots(slots));assert.match(labels.a,/qwen3:1.7b · pinned/);assert.equal(labels.b,'Slot B · Idle · 0 GB');assert.match(labels.ram,/2.0 GiB/);
 assert.match(badgeLabels({...slots,slot_b:{model:null,state:'unknown'}}).b,/Unknown · unknown/);
 assert.match(badgeLabels({...slots,slot_b:{model:'qwen3.5:9b',state:'active'}}).b,/qwen3.5:9b · active/);
 for(const level of ['warning','critical'])assert.match(pressureMessage(level),/Slot B heavy loads are deferred/);
 for(const level of ['normal','unknown'])assert.equal(pressureMessage(level),null);
 assert.throws(()=>decodeSlots({...slots,estimated_mosaic_ram_bytes:-1}));
 const source=readFileSync(new URL('../components/brain-status.tsx',import.meta.url),'utf8');
 assert.match(source,/if\(!ready\)/);assert.match(source,/document.hidden/);assert.match(source,/controller\?\.abort/);assert.match(source,/role="alert"/);
 assert.doesNotMatch(source,/MOSAIC_API_TOKEN|Authorization|console\./);
});
test('explicit warm/include-pinned options survive validation without broadening payloads',async()=>{
 for(const [op,flag] of [['boot','warm_heavy'],['sleep','include_pinned']]){
  await handle(req({op,[flag]:true}),async(url,options)=>{assert.deepEqual(JSON.parse(options.body),{[flag]:true});return Response.json({});});
 }
});
test('oversized and corrupt receipts fail as protocol errors; aborts have a safe category',async()=>{
 for(const response of [Response.json({padding:'x'.repeat(270000)}),new Response('invalid json')]){
  const result=await handle(req({op:'resources'}),async()=>response);assert.equal(result.status,502);assert.deepEqual(await result.json(),{error:'protocol'});
 }
 const controller=new AbortController();const request=new Request(req({op:'resources'}),{signal:controller.signal});controller.abort();
 const result=await handle(request,async(_,options)=>{options.signal.throwIfAborted();return Response.json({slots});});
 assert.equal(result.status,503);assert.deepEqual(await result.json(),{error:'cancelled_or_timeout'});
});
test('shutdown operation alias is exact and cannot carry other fields or paths',async()=>{
 let calls=0;
 const fake=async(url,options)=>{calls++;assert.equal(url,'http://127.0.0.1:8000/power/shutdown');assert.deepEqual(JSON.parse(options.body),{});return Response.json({status:'shutdown_requested',sqlite_checkpointed:true,workers_reaped:true,evicted_models:[],warnings:[]});};
 assert.equal((await handle(req({operation:'shutdown'}),fake)).status,200);
 for(const body of [{operation:'boot'},{operation:'shutdown',op:'boot'},{operation:'shutdown',url:'arbitrary'}])assert.equal((await handle(req(body),fake)).status,400);
 assert.equal(calls,1);
});
