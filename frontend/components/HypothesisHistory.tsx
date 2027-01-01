import PairedCheck from './PairedCheck';
import {useState} from 'react';
import type {HypothesisVersion} from '@/types/novelty';
import {researchApi} from '@/lib/research-api';

export default function HypothesisHistory({runId,readOnly,onEvidence}:{runId:string;readOnly:boolean;onEvidence:(id:string,source:string)=>void}) {
 const [items,setItems]=useState<HypothesisVersion[]|null>(null);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState(false);
 async function load(){
  setBusy(true);setError(false);setItems(null);
  try{setItems((await researchApi.hypothesisHistory(runId)).items);}
  catch{setError(true);}
  finally{setBusy(false);}
 }
 return <details>
  <summary>Test plan history</summary>
  <p>Last 50 project revisions. Load observations to review results and next steps. Refresh comparisons before reuse.</p>
  <button type="button" disabled={busy} onClick={()=>void load()}>Load saved plans</button>
  {error&&<p role="alert">Could not load saved plans.</p>}
  {items?.length===0&&<p>No saved plans.</p>}
  {items?.map(({revision,plan,title,passage,review,saved_at,stale})=><article key={revision}>
   <h4>#{revision} · {plan.proposal.method} vs {plan.comparator}</h4>
   <p>{new Date(saved_at).toLocaleString()} · {plan.reason}</p>
   {stale&&<strong>Sources changed since this revision.</strong>}
   <p>{plan.dataset} · {plan.conditions}</p>
   <p>{plan.template ? (plan.template==='paired-median-v1'?'Planned median':'Planned mean') + ' of paired improvements' : 'Legacy plan · statistic not recorded in advance'}</p>
   {plan.binding&&<p>Bound data · {plan.binding.dataset_id.slice(0,12)} · {plan.binding.proposed} vs {plan.binding.baseline}</p>}
   <p>{plan.metric} · at least {plan.margin} units {plan.direction}</p>
   <p>{title} · p. {passage.page} · {review}</p>
   <blockquote>{passage.quote}</blockquote>
   <a download={`plan-${revision}.json`} href={'data:application/json;charset=utf-8,'+encodeURIComponent(JSON.stringify({revision,plan,title,passage,review,saved_at},null,2))}>Download revision {revision}</a>
   <PairedCheck onEvidence={onEvidence} runId={runId} revision={revision} plan={plan} locked={readOnly||!!stale}/>
  </article>)}
 </details>;
}
