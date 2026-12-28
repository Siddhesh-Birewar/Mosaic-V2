import { configuration } from '../../../../lib/integration/server.ts';
import { desktopAuthorized } from '../../../../lib/integration/desktop-session.ts';
import { boundary, headers, jsonBody } from '../../../../lib/chat/session.ts';
import { decodeSlot, decodeSlots } from '../../../../lib/power/status.ts';
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';
const fail = (error: string, status = 400) => Response.json({error},{status,headers});
const paths = {resources:'/health/resources',boot:'/power/boot',sleep:'/power/sleep',shutdown:'/power/shutdown'} as const;
function receipt(op: string, value: unknown) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw Error('protocol');
  const r = value as Record<string,unknown>;
  if (op === 'resources') return {slots:decodeSlots(r.slots)};
  if (op === 'boot') {
    if (!['ready','failed'].includes(String(r.status)) || !['normal','warning','critical','unknown'].includes(String(r.memory_pressure)) || !(r.deferred_reason === null || typeof r.deferred_reason === 'string' && /^(resource_[a-z_]{1,80}|model_service_unavailable)$/.test(r.deferred_reason))) throw Error('protocol');
    return {status:r.status,slot_a:decodeSlot(r.slot_a),slot_b:decodeSlot(r.slot_b),memory_pressure:r.memory_pressure,deferred_reason:r.deferred_reason};
  }
  const names = (v:unknown) => {
    if (!Array.isArray(v) || v.length>64 || v.some(s=>typeof s!=='string' || !/^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,199}$/.test(s))) throw Error('protocol');
    return v as string[];
  };
  const warnings = names(r.warnings);
  if (warnings.some(w=>!/^[_a-z]{1,80}$/.test(w))) throw Error('protocol');
  if (op==='sleep' && r.status==='sleeping' && typeof r.include_pinned==='boolean') return {status:r.status,include_pinned:r.include_pinned,evicted_models:names(r.evicted_models),warnings};
  if (op==='shutdown' && r.status==='shutdown_requested' && typeof r.sqlite_checkpointed==='boolean' && typeof r.workers_reaped==='boolean') return {status:r.status,sqlite_checkpointed:r.sqlite_checkpointed,workers_reaped:r.workers_reaped,evicted_models:names(r.evicted_models),warnings};
  throw Error('protocol');
}
export async function handle(request:Request, fetcher:typeof fetch=fetch):Promise<Response> {
  let config;
  try {config=configuration();} catch {return fail('configuration',503);}
  if (request.method!=='POST' || !boundary(request,config)) return fail('forbidden',403);
  if (!desktopAuthorized(request)) return fail('desktop_locked',401);
  if (!config.token) return fail('configuration',503);
  let body:Record<string,unknown>;
  try {body=await jsonBody(request,512);} catch {return fail('invalid_body');}
  if ('operation' in body) {
    if(body.operation!=='shutdown'||Object.keys(body).length!==1)return fail('invalid_request');
    body={op:'shutdown'};
  }
  if (typeof body.op!=='string' || !Object.hasOwn(paths,body.op)) return fail('invalid_request');
  const op=body.op as keyof typeof paths;
  const option=op==='boot'?'warm_heavy':op==='sleep'?'include_pinned':null;
  if (Object.keys(body).some(k=>k!=='op' && k!==option) || option && body[option]!==undefined && typeof body[option]!=='boolean') return fail('invalid_request');
  const signal=AbortSignal.any([request.signal,AbortSignal.timeout(op==='resources'?5000:60000)]);
  try {
    const upstream=await fetcher(config.backend+paths[op],{method:op==='resources'?'GET':'POST',cache:'no-store',redirect:'error',signal,
      headers:{Authorization:`Bearer ${config.token}`,'Content-Type':'application/json'},
      ...(op==='resources'?{}:{body:JSON.stringify(option?{[option]:body[option]??false}:{})})});
    if (!upstream.ok) return fail(upstream.status===429?'resource_deferred':upstream.status===401||upstream.status===403?'permission_denied':'power_unavailable',upstream.status===429?429:503);
    if (!upstream.body) return fail('protocol',502);
    const reader=upstream.body.getReader(); let length=0; const chunks:Uint8Array[]=[];
    try {while(true){const part=await reader.read();if(part.done)break;length+=part.value.byteLength;if(length>256*1024)return fail('protocol',502);chunks.push(part.value);}}
    finally {await reader.cancel().catch(()=>{});reader.releaseLock();}
    const raw=Buffer.concat(chunks).toString('utf8');
    // Drop unknown fields and refuse accidental credential echo, even in otherwise typed strings.
    let result;
    try {result=receipt(op,JSON.parse(raw));} catch {return fail('protocol',502);}
    if (JSON.stringify(result).includes(config.token)) return fail('protocol',502);
    return Response.json(result,{headers});
  } catch {return fail(signal.aborted?'cancelled_or_timeout':'power_unavailable',503);}
}
export async function POST(request:Request){return handle(request);}
