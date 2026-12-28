export type Slot = { model: string | null; state: string };
export type Slots = { slot_a: Slot; slot_b: Slot; memory_pressure: 'normal'|'warning'|'critical'|'unknown'; estimated_mosaic_ram_bytes: number };
const record = (value: unknown): Record<string, unknown> => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw Error('protocol');
  return value as Record<string, unknown>;
};
export function decodeSlot(value: unknown): Slot {
  const r = record(value);
  if (r.model !== null && (typeof r.model !== 'string' || !/^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,199}$/.test(r.model))) throw Error('protocol');
  if (!['pinned','resident','unloaded','unknown','active','ready','unavailable','not_requested','deferred'].includes(String(r.state))) throw Error('protocol');
  return {model:r.model as string|null,state:r.state as string};
}
export function decodeSlots(value: unknown): Slots {
  const r = record(value);
  if (!['normal','warning','critical','unknown'].includes(String(r.memory_pressure)) || typeof r.estimated_mosaic_ram_bytes !== 'number' || !Number.isSafeInteger(r.estimated_mosaic_ram_bytes) || r.estimated_mosaic_ram_bytes < 0) throw Error('protocol');
  return {slot_a:decodeSlot(r.slot_a),slot_b:decodeSlot(r.slot_b),memory_pressure:r.memory_pressure as Slots['memory_pressure'],estimated_mosaic_ram_bytes:r.estimated_mosaic_ram_bytes};
}
export function pressureMessage(pressure: Slots['memory_pressure']): string | null {
  return pressure === 'warning' || pressure === 'critical' ? `macOS memory pressure is ${pressure}. Slot B heavy loads are deferred to protect macOS.` : null;
}
export function badgeLabels(slots: Slots) {
  return {a:`Slot A · ${slots.slot_a.model ?? 'Unknown'} · ${slots.slot_a.state}`,
    b:slots.slot_b.state==='unloaded' && slots.slot_b.model===null ? 'Slot B · Idle · 0 GB' : `Slot B · ${slots.slot_b.model ?? 'Unknown'} · ${slots.slot_b.state}`,
    ram:`Estimated MOSAIC RAM · ${(slots.estimated_mosaic_ram_bytes/1024**3).toFixed(1)} GiB`};
}
