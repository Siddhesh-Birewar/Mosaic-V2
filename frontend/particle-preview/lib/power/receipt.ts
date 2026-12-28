export type ShutdownReceipt={status:'shutdown_requested';sqlite_checkpointed:boolean;workers_reaped:boolean;evicted_models:string[];warnings:string[]};
export function shutdownReceipt(value:unknown):ShutdownReceipt|null {
  if(!value||typeof value!=='object'||Array.isArray(value))return null;
  const r=value as Record<string,unknown>;
  if(r.status!=='shutdown_requested'||typeof r.sqlite_checkpointed!=='boolean'||typeof r.workers_reaped!=='boolean'||!Array.isArray(r.evicted_models)||r.evicted_models.length>64||r.evicted_models.some(v=>typeof v!=='string'||!/^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,199}$/.test(v))||!Array.isArray(r.warnings)||r.warnings.length>64||r.warnings.some(v=>typeof v!=='string'||!/^[_a-z]{1,80}$/.test(v)))return null;
  return {status:'shutdown_requested',sqlite_checkpointed:r.sqlite_checkpointed,workers_reaped:r.workers_reaped,evicted_models:r.evicted_models as string[],warnings:r.warnings as string[]};
}
