import type { Slots } from './status';
export type BrainLifecycle = { slots: Slots|null; operation: 'boot'|'sleep'|'shutdown'|null };
let snapshot:BrainLifecycle={slots:null,operation:null};
const listeners=new Set<()=>void>();
export const brainSnapshot=()=>snapshot;
export const subscribeBrain=(listener:()=>void)=>{listeners.add(listener);return()=>{listeners.delete(listener);};};
export function updateBrain(patch:Partial<BrainLifecycle>){snapshot={...snapshot,...patch};for(const listener of listeners)listener();}
