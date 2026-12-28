import { requestCleanQuit,type QuitBridge } from '../native-lifecycle.ts';
import {shutdownReceipt} from './receipt.ts';
import {updateBrain} from './lifecycle.ts';
let pending:Promise<string>|null=null;
/** Only a validated receipt can cross into the fixed, parameterless native bridge. */
export function finishShutdown(value:unknown,bridge?:QuitBridge|null):Promise<string> {
  const receipt=shutdownReceipt(value);
  if(!receipt){updateBrain({operation:null});return Promise.resolve('Shutdown receipt could not be verified. MOSAIC remains open.');}
  if(!receipt.sqlite_checkpointed||!receipt.workers_reaped||receipt.warnings.length){updateBrain({operation:null});return Promise.resolve('Cleanup is incomplete. MOSAIC remains open; review shutdown before retrying.');}
  if(pending)return pending;
  updateBrain({operation:'shutdown'});
  pending=(async()=>{
    // Allow the existing render loop to present the securing-state notice first.
    await new Promise<void>(resolve=>setTimeout(resolve,60));
    const outcome=await requestCleanQuit(bridge);
    if(outcome!=='native_quit_requested')updateBrain({operation:null,slots:null});
    return outcome==='native_quit_requested'?'Securing state & releasing RAM…':outcome==='browser_only'?'Backend cleanup completed. This browser cannot close the native app; close it manually.':'Backend cleanup completed, but native exit could not be confirmed. Quit MOSAIC manually.';
  })().finally(()=>{pending=null;});
  return pending;
}
