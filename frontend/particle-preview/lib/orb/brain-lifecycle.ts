import type { BrainLifecycle } from '../power/lifecycle.ts';
export type BrainVisualState='idle_zero_gb'|'booting_brain'|'brain_ready'|'pressure_warning'|'shutting_down';
export function brainVisualState({slots,operation}:BrainLifecycle):BrainVisualState|null {
  if(operation==='shutdown')return 'shutting_down';
  if(operation==='boot')return 'booting_brain';
  if(!slots)return null;
  if(slots.memory_pressure==='warning'||slots.memory_pressure==='critical')return 'pressure_warning';
  if(slots.slot_a.state==='unloaded'&&slots.slot_b.state==='unloaded')return 'idle_zero_gb';
  if(['pinned','resident'].includes(slots.slot_a.state)||['active','resident'].includes(slots.slot_b.state))return 'brain_ready';
  return null;
}
export const brainStateLabels:Record<BrainVisualState,string>={idle_zero_gb:'Brain unloaded · 0 GB model RAM',booting_brain:'Booting brain',brain_ready:'Brain ready',pressure_warning:'Memory pressure · heavy loads deferred',shutting_down:'Securing state & releasing RAM…'};
