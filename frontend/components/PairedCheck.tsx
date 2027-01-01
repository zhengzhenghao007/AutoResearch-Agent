import {useState} from 'react';
import {researchApi} from '@/lib/research-api';
import type {ExperimentReport} from '@/types/experiments';
import type {HypothesisPlan,PlanFeedback,PairedResult,PairedTemplate} from '@/types/novelty';

type Props={onEvidence?:(id:string,source:string)=>void;runId:string;revision:number;plan:HypothesisPlan;locked:boolean};
const labels={worker_changed:'Worker changed',met:'Threshold met',not_met:'Threshold missed',unresolved:'Unresolved',failed:'Failed',timeout:'Timed out',mismatch:'Replay mismatch'};

export default function PairedCheck({runId,revision,plan,locked,onEvidence}:Props){
 const [steps,setSteps]=useState(4);
 const [taskNotice,setTaskNotice]=useState('');
 const [feedback,setFeedback]=useState<PlanFeedback|null>(null);
 const [unavailable,setUnavailable]=useState(false);
 const [sets,setSets]=useState<ExperimentReport['datasets']>([]);
 const [items,setItems]=useState<PairedResult[]|null>(null);
 const [id,setId]=useState('');
 const [a,setA]=useState('');
 const [b,setB]=useState('');
 const [template,setTemplate]=useState<PairedTemplate>(plan.template??'paired-mean-v1');
 const binding=plan.binding;
 const [notice,setNotice]=useState('');
 const [confirmed,setConfirmed]=useState(false);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const selected=sets.find(d=>d.dataset_id===id);
 const unit=selected?.columns.find(c=>c.name===a)?.unit;
 const valid=!!unit && a!==b && selected?.columns.find(c=>c.name===b)?.unit===unit;
 async function bind(){
  if(locked||busy||binding||!valid||!confirmed)return;
  setBusy(true);setConfirmed(false);setNotice('');setError('');
  try{
   const saved=await researchApi.saveHypothesis(runId,{...plan,template,
    reason:'Bind observations and columns from revision #'+revision,
    binding:{dataset_id:id,proposed:a,baseline:b}});
   setNotice('Saved revision #'+saved.revision+'. Reload saved plans and run that revision. This revision remains exploratory.');
  }catch(e){setError(e instanceof Error?e.message:'Check saved plans before retrying.');}
  finally{setBusy(false);}
 }
 async function createTask(){
  if(!feedback?.followup||busy||locked)return;
  setBusy(true);setError('');setTaskNotice('');
  try{
   const task=await researchApi.createFeedbackTask(runId,revision,feedback.followup.token,steps);
   if(task.run_id!==runId)throw Error('Unexpected project.');
   setTaskNotice('Linked task: '+task.question+' · '+task.status+' · '+task.usage.steps+'/'+task.budget.max_steps+' steps. Open Research assistant, refresh tasks and select this plan.');
  }catch(e){
   setFeedback(null);
   setError((e instanceof Error?e.message:'Could not confirm creation.')+' Reload checks before retrying.');
  }finally{setBusy(false);}
 }
 async function load(run:boolean,attempt?:string){
  if(busy || (attempt && locked) || (run && (locked||!confirmed||!valid)))return;
  setBusy(true);setConfirmed(false);setError('');setFeedback(null);setUnavailable(false);setTaskNotice('');
  try{
   if(attempt){
    const result=await researchApi.replayPairs(runId,revision,attempt);
    setItems([result,...(items??[])].slice(0,20));
   }else if(run){
    const result=await researchApi.checkPairs(runId,revision,{dataset_id:id,proposed:a,baseline:b,confirmed:true,template});
    setItems([result,...(items??[])].slice(0,20));
   }else{
    const [data,history]=await Promise.all([researchApi.experiments(runId),researchApi.pairedHistory(runId,revision)]);
    setSets(data.datasets.filter(d=>d.title.trim()===plan.dataset && (!binding||d.dataset_id===binding.dataset_id)));
    setItems(history.items);setId(binding?.dataset_id??'');setA(binding?.proposed??'');setB(binding?.baseline??'');
   }
   try{
    const next=await researchApi.planFeedback(runId,revision);
    if(next.run_id!==runId||next.revision!==revision)throw Error('Unexpected revision');
    setFeedback(next);
   }catch{setUnavailable(true);}
  }catch(e){setError(e instanceof Error?e.message:'Reload history before retrying.');}
  finally{setBusy(false);}
 }
 const options=selected?.columns.map(c=><option key={c.name} value={c.name}>{c.name} ({c.unit||'unknown unit'})</option>);
 return <details>
  <summary>Paired observation check</summary>
  <p>Compare existing measurements by sample ID. New plans use the statistic saved with the revision. It does not run either model or test statistical significance.</p>
  <button type="button" disabled={busy} onClick={()=>void load(false)}>Load observations and checks</button>
  {unavailable&&<p role="alert">Guidance unavailable. Reload checks to retry without running the experiment again.</p>}
  {feedback&&<section aria-label="Experiment feedback" className="research-notice">
   <strong>Next step · {feedback.action}</strong>
   <p>{feedback.reason}</p>
   {feedback.check_id&&<small>Latest original check · {feedback.check_id.slice(0,10)}</small>}
   {feedback.references.map((ref,i)=><p key={i}>{ref.field} · {ref.verdict} · {ref.note}{' '}
    {onEvidence&&<button type="button" onClick={()=>onEvidence(ref.evidence_id,ref.source_id)}>Inspect source</button>}
   </p>)}
   {feedback.linked_review&&<section aria-label="Linked evidence review">
    <strong>Local review · {feedback.linked_review.status} · {feedback.linked_review.remaining_steps} steps left</strong>
    <p>{feedback.linked_review.action} · {feedback.linked_review.reason}</p>
    {feedback.linked_review.stop_reason&&<p>{feedback.linked_review.stop_reason}</p>}
    <ol>{feedback.linked_review.questions.map(q=><li key={q.question}>
     {q.question}
     {!q.checked?<p>Source check pending</p>:!q.references.length?<p>No verified quotations</p>:
      q.references.map(ref=><blockquote key={ref.id}>{ref.quote}{' '}
       {onEvidence?<button type="button" onClick={()=>onEvidence(ref.id,ref.source_id)}>Inspect page {ref.page}</button>:
        <small>Page {ref.page}</small>}
      </blockquote>)}
    </li>)}</ol>
    {feedback.linked_review.gaps.map(gap=><p key={gap}>Gap · {gap}</p>)}
    <small>Check relevance manually. Reload observations and checks after running steps in Research assistant.</small>
   </section>}
   {feedback.followup&&!feedback.linked_review&&!locked&&<fieldset disabled={busy}>
    <legend>Local evidence review</legend>
    <ol>{feedback.followup.questions.map(q=><li key={q}>{q}</li>)}</ol>
    <p>Only saved papers are searched. Creating the plan runs no steps. Repeated requests reuse the existing task and its budget.</p>
    <label>Step limit<select value={steps} onChange={e=>setSteps(Number(e.target.value))}>
     {[1,2,3,4].map(n=><option key={n} value={n}>{n}</option>)}
    </select></label>
    <p>Up to {feedback.followup.budget.max_seconds} seconds and {feedback.followup.budget.max_evidence} quotations.</p>
    <button type="button" disabled={!!taskNotice} onClick={()=>void createTask()}>Confirm and create local task</button>
    {taskNotice&&<p role="status">{taskNotice}</p>}
   </fieldset>}
  </section>}
  {notice&&<p role="status">{notice}</p>}
  {error&&<p role="alert">{error}</p>}
  {items&&!locked&&(sets.length===0?<p>{binding?'The bound dataset is unavailable. Check its digest before running.':'Import observations in Data & figures with the exact title “'+plan.dataset+'”.'}</p>:
   <fieldset disabled={busy}>
    <label>Improvement statistic<select disabled={!!plan.template} value={template} onChange={e=>{setTemplate(e.target.value as PairedTemplate);setConfirmed(false);}}>
     <option value="paired-mean-v1">Mean of paired improvements</option>
     <option value="paired-median-v1">Median of paired improvements</option>
    </select></label>
    {plan.template?<p>Statistic fixed by revision {revision}. Save a new plan to change it.</p>:<p>Legacy plan. This selection is exploratory.</p>}
    <p>{binding?'Dataset and column order fixed by this revision.':'Exploratory mapping. Save a bound revision before running a planned comparison.'}</p>
    <label>Observation dataset<select disabled={!!binding} value={id} onChange={e=>{setId(e.target.value);setA('');setB('');setConfirmed(false);}}>
     <option value="">Select dataset</option>
     {sets.map(d=><option key={d.dataset_id} value={d.dataset_id}>{d.title} · {d.sample_count} samples · {d.dataset_id.slice(0,10)}</option>)}
    </select></label>
    {selected&&<>
     <p>Protocol: {selected.protocol||'Not recorded'}</p>
     <label>Proposed column<select disabled={!!binding} value={a} onChange={e=>{setA(e.target.value);setConfirmed(false);}}><option value="">Select column</option>{options}</select></label>
     <label>Baseline column<select disabled={!!binding} value={b} onChange={e=>{setB(e.target.value);setConfirmed(false);}}><option value="">Select column</option>{options}</select></label>
     {!valid&&<p>Select different columns with the same declared unit.</p>}
     <label><input type="checkbox" disabled={!valid} checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/> I verified the methods, metric, units and matching conditions for each pair.</label>
     {!binding&&<button type="button" disabled={!confirmed||!valid} onClick={()=>void bind()}>Save bound revision</button>}
     <button type="button" disabled={!confirmed||!valid} onClick={()=>void load(true)}>Calculate and replay</button>
    </>}
   </fieldset>)}
  {items?.map(r=><div key={r.id}>
   {r.replay_of&&<p>Archived replay of {r.replay_of.slice(0,10)} · historical inputs only</p>}
   {r.live_data_changed&&<p role="alert">Current observations differ or are missing. This result applies only to the archived data.</p>}
   {r.original_python&&r.python!==r.original_python&&<p>Python version changed from {r.original_python} to {r.python}.</p>}
   <strong>{labels[r.status]}</strong> · {r.pairing.template==='paired-median-v1'?'Median':'Mean'} · {new Date(r.started).toLocaleString()} · {r.samples} pairs · {r.id.slice(0,10)}
   <p>{r.registered_binding?'Bound dataset and columns':'Exploratory mapping'} · {r.registered_template?'Statistic fixed at plan revision':'No advance statistic recorded'}</p>
   <p>{r.pairing.proposed} vs {r.pairing.baseline} · {r.pairing.dataset_id.slice(0,10)}</p>
   {r.gain!==undefined&&<p> {r.proposed_mean!==undefined&&<>Means: {r.proposed_mean} vs {r.baseline_mean} · </>}Improvement: {r.gain} {r.unit} · Replay matched</p>}
   {r.limits&&<p>Per process · {r.limits.cpu_seconds}s CPU · {r.limits.wall_seconds}s elapsed · {r.limits.memory_bytes/1048576} MiB · {r.limits.platform}</p>}
   {r.failed_stage&&<p>Stopped during {r.failed_stage==='initial'?'initial calculation':'verification'}.</p>}
   {r.reason&&<p>{r.reason}</p>}
   {!locked&&!r.replay_of&&['failed','timeout','mismatch'].includes(r.status)&&sets.some(d=>d.dataset_id===r.pairing.dataset_id)&&
    <button type="button" disabled={busy} onClick={()=>{
      setTemplate(plan.template??r.pairing.template??'paired-mean-v1');setId(r.pairing.dataset_id);setA(r.pairing.proposed);setB(r.pairing.baseline);
      setConfirmed(false);setError('');
    }}>Restore columns for review</button>}
   {!locked&&!r.replay_of&&r.reproduced&&r.snapshot_sha256&&<button type="button" disabled={busy} onClick={()=>void load(false,r.id)}>Replay archived inputs</button>}
   <a download={`paired-${r.id}.json`} href={'data:application/json;charset=utf-8,'+encodeURIComponent(JSON.stringify(r,null,2))}>Download check</a>
  </div>)}
 </details>;
}
