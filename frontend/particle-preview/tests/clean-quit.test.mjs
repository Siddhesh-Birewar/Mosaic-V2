import assert from 'node:assert/strict';
import {test} from 'node:test';
import {requestCleanQuit} from '../lib/native-lifecycle.ts';
import {finishShutdown} from '../lib/power/shutdown.ts';
import {brainSnapshot,updateBrain,subscribeBrain} from '../lib/power/lifecycle.ts';
import {brainVisualState} from '../lib/orb/brain-lifecycle.ts';
import {shutdownReceipt} from '../lib/power/receipt.ts';
import {desktopAction} from '../lib/chat/desktop-action.ts';
const receipt={status:'shutdown_requested',sqlite_checkpointed:true,workers_reaped:true,evicted_models:[],warnings:[]};
test('shutdown receipt invokes only fixed clean-quit IPC; missing and failed bridges are safe',async()=>{
 let calls=[];const bridge={invoke:async name=>{calls.push(name);}};
 assert.equal(await requestCleanQuit(bridge),'native_quit_requested');
 assert.deepEqual(calls,['request_clean_quit']);
 assert.equal(await requestCleanQuit(null),'browser_only');
 assert.equal(await requestCleanQuit({invoke:async()=>{throw Error('private debug');}}),'native_quit_failed');
});
test('only a complete typed receipt initiates quit; repeated pending receipts share one invocation',async()=>{
 let calls=0;const bridge={invoke:async name=>{assert.equal(name,'request_clean_quit');calls++;}};
 for(const r of [{status:'shutdown_requested'},{...receipt,workers_reaped:false},{...receipt,sqlite_checkpointed:false},{...receipt,warnings:['model_eviction_unverified']}]){
  assert.match(await finishShutdown(r,bridge),/remains open/);
 }
 assert.equal(calls,0);
 const first=finishShutdown(receipt,bridge),second=finishShutdown(receipt,bridge);
 assert.equal(first,second);assert.equal(brainSnapshot().operation,'shutdown');await first;assert.equal(calls,1);
 assert.match(await finishShutdown(receipt,null),/browser cannot close/);
 assert.equal(brainSnapshot().operation,null);
 assert.equal(shutdownReceipt({...receipt,warnings:['unbounded private text']}),null);
});
test('five orb lifecycle states preserve unknown residency and prioritize shutdown and active boot',()=>{
 const slots={slot_a:{model:'qwen3:1.7b',state:'unloaded'},slot_b:{model:null,state:'unloaded'},memory_pressure:'normal',estimated_mosaic_ram_bytes:0};
 assert.equal(brainVisualState({slots:null,operation:null}),null);
 assert.equal(brainVisualState({slots,operation:null}),'idle_zero_gb');
 assert.equal(brainVisualState({slots:null,operation:'boot'}),'booting_brain');
 assert.equal(brainVisualState({slots,operation:'shutdown'}),'shutting_down');
 assert.equal(brainVisualState({slots:{...slots,slot_a:{...slots.slot_a,state:'pinned'}},operation:null}),'brain_ready');
 assert.equal(brainVisualState({slots:{...slots,slot_b:{model:'qwen3.5:9b',state:'active'}},operation:null}),'brain_ready');
 for(const memory_pressure of ['warning','critical'])assert.equal(brainVisualState({slots:{...slots,memory_pressure},operation:null}),'pressure_warning');
 assert.equal(brainVisualState({slots:{...slots,slot_a:{model:'qwen3:1.7b',state:'unknown'},slot_b:{model:null,state:'unknown'}},operation:null}),null);
});
test('shared lifecycle listeners reuse telemetry and dispose without timers',()=>{
 let calls=0;const dispose=subscribeBrain(()=>calls++);updateBrain({operation:'boot'});assert.equal(calls,1);dispose();updateBrain({operation:null});assert.equal(calls,1);
});
test('desktop action consumes existing shutdown receipt without calling power/shutdown again',async()=>{
 const oldFetch=globalThis.fetch,oldWindow=globalThis.window;let requests=0,invokes=0;
 globalThis.window={__TAURI_INTERNALS__:{invoke:async name=>{assert.equal(name,'request_clean_quit');invokes++;}}};
 globalThis.fetch=async url=>{assert.equal(url,'/api/desktop/action');requests++;return Response.json({handled:true,status:'completed',conversation_id:'00000000-0000-4000-8000-000000000001',reply:'Cleanup requested.',lifecycle:receipt});};
 try {await desktopAction('synthetic',{op:'submit',text:'MOSAIC, quit yourself'});assert.equal(requests,1);assert.equal(invokes,1);}
 finally {globalThis.fetch=oldFetch;globalThis.window=oldWindow;updateBrain({operation:null});}
});
