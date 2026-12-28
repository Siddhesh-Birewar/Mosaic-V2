'use client';
import {useEffect,useRef,useState} from 'react';
import {badgeLabels,decodeSlots,pressureMessage,type Slots} from '../lib/power/status';
export function BrainStatus({ready}:{ready:boolean}) {
  const [slots,setSlots]=useState<Slots|null>(null), [message,setMessage]=useState(''), [busy,setBusy]=useState(false), [refresh,setRefresh]=useState(0);
  const action=useRef<AbortController|null>(null);
  useEffect(()=>()=>action.current?.abort(),[]);
  useEffect(()=>{
    if(!ready){setSlots(null);setMessage('Brain status unavailable · connect a personal desktop session');action.current?.abort();return;}
    let disposed=false, timer:ReturnType<typeof setTimeout>|undefined;
    let controller:AbortController|null=null;
    async function poll(){
      if(disposed||document.hidden||busy)return;
      const current=new AbortController();controller=current;
      try {
        const response=await fetch('/api/power/operation',{method:'POST',cache:'no-store',headers:{'Content-Type':'application/json','X-Mosaic-Client':'i02'},body:JSON.stringify({op:'resources'}),signal:current.signal});
        if(!response.ok)throw Error('unavailable');
        const value=decodeSlots((await response.json()).slots);
        if(!disposed&&!current.signal.aborted){setSlots(value);setMessage('');timer=setTimeout(poll,10000);}
      }catch{if(!disposed&&!current.signal.aborted){setSlots(null);setMessage('Brain status unavailable · refresh to reconnect');}}
    }
    function visibility(){if(timer)clearTimeout(timer);controller?.abort();if(!document.hidden)void poll();}
    document.addEventListener('visibilitychange',visibility);void poll();
    return()=>{disposed=true;if(timer)clearTimeout(timer);controller?.abort();document.removeEventListener('visibilitychange',visibility);};
  },[ready,refresh,busy]);
  async function operate(op:'boot'|'sleep'){
    if(!ready||busy)return;
    setBusy(true);const controller=new AbortController();action.current=controller;
    try{
      const response=await fetch('/api/power/operation',{method:'POST',cache:'no-store',headers:{'Content-Type':'application/json','X-Mosaic-Client':'i02'},body:JSON.stringify({op}),signal:controller.signal});
      if(!response.ok)throw Error('unavailable');
      const result=await response.json();
      setMessage(result.status==='failed'?'Brain boot deferred or unavailable':result.deferred_reason?'Fast brain ready · heavy load deferred':op==='boot'?'Brain ready':'Heavy slot released · Slot A retained');
    }catch{if(!controller.signal.aborted)setMessage('Brain operation unavailable · refresh status before retrying');}
    finally{if(action.current===controller){action.current=null;setBusy(false);}}
  }
  const labels=slots?badgeLabels(slots):null, warning=slots?pressureMessage(slots.memory_pressure):null;
  return <div className="brain-status" aria-label="Brain and RAM status">
    <div className="brain-status-summary" role="status">{labels?<><span>{labels.a}</span><span>{labels.b}</span><span>{labels.ram}</span></>:<span>Brain & RAM · unavailable</span>}</div>
    <div className="brain-status-actions"><button className="feature-button" disabled={!ready||busy} onClick={()=>void operate('boot')}>Boot Brain</button><button className="feature-button" disabled={!ready||busy} onClick={()=>void operate('sleep')}>Sleep Brain</button><button className="feature-button" disabled={!ready||busy} onClick={()=>setRefresh(n=>n+1)}>Refresh</button></div>
    {message&&<span className="feature-muted" role="status">{message}</span>}
    {warning&&<div className="brain-pressure" role="alert">{warning}</div>}
  </div>;
}
