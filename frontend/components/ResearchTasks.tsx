'use client';
import {useEffect,useRef,useState} from 'react';
import {researchApi} from '@/lib/research-api';
import type {ResearchTask,TaskBudget,TaskDecision} from '@/types/research-tasks';
import type {ResearchRun} from '@/types/research';
import './research-tasks.css';
import TaskLessons from './TaskLessons';
import GapSearch from './GapSearch';
import ResearchReasoning from './ResearchReasoning';

type Props={runId:string;topic:string;papers?:ResearchRun['papers'];readOnly?:boolean;onEvidence?:(id:string)=>void};
const defaults:TaskBudget={max_steps:20,max_seconds:60,max_evidence:30};
const checkpoint=(task:ResearchTask)=>task.status+":"+task.usage.steps+"/"+
 [task.budget.max_steps,task.budget.max_seconds,task.budget.max_evidence].join(":")+"/"+
 [task.other_usage?.steps??0,task.other_usage?.seconds??0,task.other_usage?.evidence??0].join(":");
const resumable=(task:ResearchTask)=>['ready','paused','running'].includes(task.status);
const errorText=(error:unknown)=>error instanceof Error?error.message:'Task request failed';
export default function ResearchTasks(props:Props){return <TaskPanel key={props.runId} {...props}/>;}
function TaskPanel({runId,topic,papers=[],readOnly=false,onEvidence}:Props){
 const [items,setItems]=useState<ResearchTask[]>([]),[task,setTask]=useState<ResearchTask|null>(null);
 const [question,setQuestion]=useState(topic),[questions,setQuestions]=useState('');
 const [preview,setPreview]=useState<Awaited<ReturnType<typeof researchApi.previewReplan>>|null>(null);
 const [advice,setAdvice]=useState<TaskDecision|null>(null);
 const [mode,setMode]=useState<'evidence'|'research'>('evidence');
 const [budget,setBudget]=useState<TaskBudget>(defaults);
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[uncertain,setUncertain]=useState(false),[notice,setNotice]=useState('');
 const active=useRef(true),lock=useRef(false),continuing=useRef(false);
 function accept(value:ResearchTask){
  if(value.run_id!==runId)throw new Error('Task belongs to another research record.');
  if(!active.current)return;
  setNotice('');setPreview(null);setAdvice(null);setTask(value);setBudget(value.budget);setItems(values=>[value,...values.filter(t=>t.id!==value.id)]);
 }
 useEffect(()=>{
  active.current=true;
  researchApi.researchTasks(runId).then(value=>{
   if(!active.current)return;
   if(value.items.some(t=>t.run_id!==runId))throw new Error('Task history does not match this record.');
   setItems(value.items);setTask(value.items[0]??null);if(value.items[0])setBudget(value.items[0].budget);
  }).catch(e=>{if(active.current)setError(errorText(e));});
  return()=>{active.current=false;continuing.current=false;};
 },[runId]);
 async function action(operation:()=>Promise<ResearchTask>,write=true){
  if(lock.current||(write&&(readOnly||uncertain)))return;
  lock.current=true;setBusy(true);setError('');setNotice('');
  try{accept(await operation());if(active.current)setUncertain(false);}
  catch(e){if(active.current){setError(errorText(e));setUncertain(true);}}
  finally{lock.current=false;if(active.current)setBusy(false);}
 }
 async function refresh(){
  if(lock.current)return;

  lock.current=true;setBusy(true);
  try{const value=await researchApi.researchTasks(runId);if(active.current){if(value.items.some(t=>t.run_id!==runId))throw new Error('Task history does not match this record.');setItems(value.items);const selected=value.items.find(t=>t.id===task?.id)??value.items[0];if(selected)accept(selected);else setTask(null);setError('');setUncertain(false);}}
  catch(e){if(active.current)setError(errorText(e));}
  finally{lock.current=false;if(active.current)setBusy(false);}
 }
 async function showPreview(){
  if(!task||lock.current)return;
  lock.current=true;setBusy(true);setError("");setPreview(null);
  try{
   const result=await researchApi.previewReplan(runId,task.id);
   if(active.current)setPreview(result);
  }catch(e){if(active.current)setError(errorText(e));}
  finally{lock.current=false;if(active.current)setBusy(false);}
 }
 function pauseAfterStep(previous:ResearchTask,value:ResearchTask){
  if(value.usage.steps>previous.usage.steps+1){
   setNotice('Another attempt was recorded. Execution paused. Refresh the task before continuing.');
   return true;
  }
  const before=previous.budget,after=value.budget;
  const changes=[
   before.max_steps!==after.max_steps&&`attempts ${before.max_steps} → ${after.max_steps}`,
   before.max_seconds!==after.max_seconds&&`seconds ${before.max_seconds} → ${after.max_seconds}`,
   before.max_evidence!==after.max_evidence&&`evidence items ${before.max_evidence} → ${after.max_evidence}`,
  ].filter(Boolean);
  if(!changes.length)return false;
  setNotice('Shared limits changed ('+changes.join(', ')+'). No further steps requested. Review the limits before continuing.');
  return true;
 }
 async function guide(follow:boolean){
  if(!task||lock.current||uncertain||(follow&&readOnly))return;
  lock.current=true;continuing.current=follow;setBusy(true);setError('');setNotice('');setAdvice(null);
  let writing=false;
  try{
   let current:ResearchTask=task;
   for(let n=0;n<=200;n++){
    const d=await researchApi.taskDecision(runId,task.id);
    if(!active.current)return;
    if(d.run_id!==runId||d.task_id!==task.id)throw new Error('Suggestion belongs to a different task.');
    setAdvice(d);
    if(!continuing.current||d.action!=='run_step'||!d.step_id||n===200)break;
    writing=true;
    const value=await researchApi.nextResearchTask(runId,task.id,d.step_id,checkpoint(current));
    if(!active.current)return;
    if(value.id!==task.id)throw new Error('Checkpoint belongs to a different task.');
    accept(value);writing=false;
    if(pauseAfterStep(current,value))break;
    current=value;
    if(!continuing.current||value.status==='running')break;
   }
  }catch(e){if(active.current){setError(errorText(e));setAdvice(null);if(writing)setUncertain(true);}}
  finally{lock.current=false;continuing.current=false;if(active.current)setBusy(false);}
 }
 async function execute(all:boolean){
  if(!task||lock.current||readOnly||uncertain||!resumable(task))return;
  lock.current=true;continuing.current=all;setBusy(true);setError('');setNotice('');
  try{
   let current:ResearchTask=task;
   for(let n=0;n<200;n++){
    const value=await researchApi.nextResearchTask(runId,task.id,undefined,checkpoint(current));
    if(!active.current)return;
    if(value.id!==task.id)throw new Error('Task response does not match the selected task.');
    accept(value);
    if(pauseAfterStep(current,value))break;
    current=value;
    if(!all||!continuing.current||!resumable(value)||value.status==='running')break;
   }
  }catch(e){if(active.current){setError(errorText(e));setUncertain(true);}}
  finally{lock.current=false;continuing.current=false;if(active.current)setBusy(false);}
 }
 async function inspectEvidence(id:string){
  if(!task||!onEvidence)return;
  await action(async()=>{
   const current=await researchApi.researchTask(runId,task.id);
   if(current.id!==task.id||current.run_id!==runId)throw new Error('Task response does not match this record.');
   if(active.current&&current.status!=='stale'&&current.steps.some(step=>(step.result?.evidence_ids.includes(id)||step.result?.artifacts?.some(artifact=>artifact.evidence_ids.includes(id)))))onEvidence(id);
   return current;
  },false);
 }
 async function downloadReport(format:'json'|'markdown'){
  if(!task||lock.current)return;
  lock.current=true;setBusy(true);setError('');setNotice('');
  try{
   const blob=await researchApi.researchTaskReport(runId,task.id,format);
   if(!active.current)return;
   const url=URL.createObjectURL(blob);
   try{
    const link=document.createElement('a');link.href=url;
    link.download=`research-task-${task.id}.${format==='markdown'?'md':'json'}`;
    link.click();setNotice('Working notes downloaded. Scientific validation remains unassessed; check the report’s source status and gaps.');
   }finally{setTimeout(()=>URL.revokeObjectURL(url),1000);}
  }catch(e){if(active.current)setError(errorText(e));}
  finally{lock.current=false;if(active.current)setBusy(false);}
 }
 const validBudget=Number.isInteger(budget.max_steps)&&budget.max_steps>=1&&budget.max_steps<=200&&Number.isFinite(budget.max_seconds)&&budget.max_seconds>=1&&budget.max_seconds<=3600&&Number.isInteger(budget.max_evidence)&&budget.max_evidence>=1&&budget.max_evidence<=500;
 const subquestions=questions.split(/\r?\n/).map(s=>s.trim()).filter(Boolean);
 const locked=busy||readOnly||uncertain;
 function evidenceLabel(id:string){
  const paper=papers.find(p=>p.evidence.some(e=>e.id===id));
  const evidence=paper?.evidence.find(e=>e.id===id);
  return paper&&evidence?`${paper.document.source.title} · PDF page ${evidence.page}`:id;
 }
 function stepLabel(step:ResearchTask['steps'][number]){
  const labels:Record<string,string>={lexical_retrieve:'Find matching quotations',inspect_sources:'Check source pages'};
  return labels[step.tool]?step.title.replace(/^[^:]+:/,`${labels[step.tool]}:`):step.title;
 }
 return <section className="research-task-panel" aria-label="Research task execution">
  <header className="task-heading"><div><h3>Plan and follow the evidence</h3><p>Run a bounded research task against this record’s saved papers. Every completed step is saved. Choose evidence retrieval or a structured research workflow. Both use saved papers with no model calls or provider charges.</p></div><button disabled={busy} onClick={()=>void refresh()}>Refresh task</button></header>
  {error&&<p role="alert" className="research-error">{error}{uncertain?' Refresh the task before retrying; the last operation may have completed.':''}</p>}
  {notice&&<p role="status">{notice}</p>}
  <details className="task-compose" open={!task}><summary>New research plan</summary>
   <fieldset disabled={locked}><label>Research question<textarea maxLength={2000} value={question} onChange={e=>setQuestion(e.target.value)}/></label>
    <label>Workflow<select value={mode} onChange={e=>setMode(e.target.value as typeof mode)}><option value="evidence">Evidence retrieval</option><option value="research">Research: matrix, directions, review and quality checks</option></select></label>
    <label>Subquestions (optional, one per line)<textarea maxLength={6000} rows={3} value={questions} onChange={e=>setQuestions(e.target.value)} placeholder="Which assumptions are required?"/></label>
    <p className="research-meta">Up to 6 specific subquestions. Leave empty for an inspectable evidence plan derived from the question. Creating a plan does not execute it.</p>
    <button disabled={!question.trim()||subquestions.length>6||!validBudget||items.length>=20} onClick={()=>void action(()=>researchApi.createResearchTask(runId,{question:question.trim(),subquestions,budget,mode}))}>Create research plan</button>
   </fieldset>
  </details>
  <details className="task-settings"><summary>Task limits and budget</summary><fieldset className="task-budget" disabled={locked}><legend>Task limits</legend>
   <label>Maximum step attempts<input type="number" min={1} max={200} value={Number.isFinite(budget.max_steps)?budget.max_steps:''} onChange={e=>setBudget(b=>({...b,max_steps:e.target.valueAsNumber}))}/></label>
   <label>Maximum active seconds<input type="number" min={1} max={3600} value={Number.isFinite(budget.max_seconds)?budget.max_seconds:''} onChange={e=>setBudget(b=>({...b,max_seconds:e.target.valueAsNumber}))}/></label>
   <label>Maximum evidence items<input type="number" min={1} max={500} value={Number.isFinite(budget.max_evidence)?budget.max_evidence:''} onChange={e=>setBudget(b=>({...b,max_evidence:e.target.valueAsNumber}))}/></label>
   {task&&<button disabled={!validBudget||budget.max_steps<task.budget.max_steps||budget.max_seconds<task.budget.max_seconds||budget.max_evidence<task.budget.max_evidence} onClick={()=>void action(()=>researchApi.increaseResearchTaskBudget(runId,task.id,budget,checkpoint(task)))}>Increase task limits</button>}
  </fieldset></details>
  {!items.length&&<p>No research tasks yet.</p>}
  {items.length>0&&<label>Saved research tasks<select disabled={busy} value={task?.id??''} onChange={e=>{const next=items.find(t=>t.id===e.target.value);if(next){void action(()=>researchApi.researchTask(runId,next.id),false);}}}>{items.map(t=><option key={t.id} value={t.id}>{t.question} ({t.status.replaceAll('_',' ')})</option>)}</select></label>}
  {task&&<>
   <div className="execution-progress"><label>Overall progress <progress max={task.steps.length||1} value={task.steps.filter(step=>step.status==='completed').length}/></label><p>{task.steps.find(step=>step.status==='running')?.title??task.steps.find(step=>step.status==='pending')?.title??'All available steps finished'}</p></div>
   <p className="research-meta">Shared limits across this plan and its replans. Replanning keeps all usage. Use Increase task limits to change the shared budget.</p>
   {(task.no_progress_rounds??0)>=2&&<p className="research-notice">Guidance paused · two rounds added no verified quotations. Review gaps or add new sources before replanning.</p>}
   {task.status==='running'&&<p className="research-notice">Select Suggest next step to check whether the worker still holds this step. If the lease expired, review the limits before retrying one step.</p>}
   <div className="task-state"><strong>{task.status.replaceAll('_',' ')}</strong><span>{task.steps.filter(s=>s.status==='completed').length} / {task.steps.length} checkpoints</span><span>{task.usage.steps+(task.other_usage?.steps??0)} / {task.budget.max_steps} attempts</span><span>{(task.usage.seconds+(task.other_usage?.seconds??0)).toFixed(2)} / {task.budget.max_seconds}s</span><span>{task.usage.evidence+(task.other_usage?.evidence??0)} / {task.budget.max_evidence} evidence items</span></div>
   {task.other_usage&&task.other_usage.steps>0&&<p className="research-notice">
    Related plans used {task.other_usage.steps} attempts, {task.other_usage.seconds.toFixed(2)}s and {task.other_usage.evidence} evidence items.
    {' '}Shared attempts left: {Math.max(0,task.budget.max_steps-task.usage.steps-task.other_usage.steps)}.
   </p>}
   <div className="task-actions">
    <button disabled={busy||uncertain} onClick={()=>void guide(false)}>Suggest next step</button>
    <button disabled={locked||!resumable(task)} onClick={()=>void guide(true)}>Follow offline suggestions</button>
   </div>
   <TaskLessons key={task.run_id+task.id+task.status+task.source_sha256} task={task} locked={locked}/>
   {advice&&<aside className="research-notice" aria-label="Offline suggestion">
    <strong>{advice.action.replaceAll('_',' ')}</strong><p>{advice.reason}</p>
    <p>Remaining: {advice.remaining_steps} steps · {advice.remaining_seconds.toFixed(2)}s · {advice.remaining_evidence} quotations</p>
    {advice.queries.length>0&&<><p>Suggested searches · offline until approved</p><ul>{advice.queries.map(q=><GapSearch key={q} query={q} runId={runId} taskId={task.id} snapshot={task.source_sha256} disabled={locked}/>)}</ul></>}
    {advice.gaps.length>0&&<details><summary>Evidence gaps ({advice.gaps.length})</summary>{advice.gaps.map(g=><p key={g}>{g}</p>)}</details>}
   </aside>}
   <button type="button" disabled={busy||uncertain} onClick={()=>void showPreview()}>Preview updated evidence plan</button>
   {preview&&<aside className="research-notice">
    <p>{preview.reason}</p>
    {Boolean(preview.invalidated?.length)&&<><h4>Prior evidence needs verification</h4>
     <p>A source changed, was removed, or lacks a saved verification record.</p>
     <ul>{preview.invalidated?.map(q=><li key={q}>{q}</li>)}</ul></>}
    {preview.questions.length>0&&<><h4>Questions to recheck</h4><ul>{preview.questions.map(q=><li key={q}>{q}</li>)}</ul>
     <p>Uses the shared budget. Creating the plan does not run it.</p>
     <button type="button" disabled={locked} onClick={()=>void action(()=>researchApi.applyReplan(runId,task.id,preview.token))}>Create linked evidence plan</button></>}
    {preview.unresolved.length>0&&<><h4>Still missing evidence</h4><ul>{preview.unresolved.map(q=><li key={q}>{q}</li>)}</ul></>}
   </aside>}
   {task.stop_reason&&<p className="research-notice">{task.stop_reason}</p>}
   <button disabled={locked||!question.trim()||!validBudget||items.length>=20} onClick={()=>void action(()=>researchApi.createResearchTask(runId,{question:question.trim(),subquestions,budget,mode,parent_task_id:task.id}))}>Replan with current question</button>
   <div className="task-actions" aria-label="Research task reports"><button disabled={busy} onClick={()=>void downloadReport('markdown')}>Download task report (Markdown)</button><button disabled={busy} onClick={()=>void downloadReport('json')}>Download task report (JSON)</button></div>
   <p className="research-meta">Export working notes with quotations, source pages, gaps and budget usage. These are not approved manuscripts. Changed sources withhold quotations.</p>
   <div className="task-actions"><button disabled={locked||!resumable(task)} onClick={()=>void execute(false)}>Run next step</button><button disabled={locked||!resumable(task)||task.status==='running'} onClick={()=>void execute(true)}>Continue task</button>{busy&&<button onClick={()=>{continuing.current=false;setNotice('Will stop requesting steps after the current step is saved.');}}>Pause after this step</button>}<button disabled={locked||['cancelled','completed','incomplete','stale','failed'].includes(task.status)} onClick={()=>void action(()=>researchApi.cancelResearchTask(runId,task.id,checkpoint(task)))}>Cancel task</button></div>
   <div className="task-plan"><section><h4>Evidence questions</h4><ol>{task.subquestions.map(q=><li key={q.id}><strong>{q.question}</strong><ul>{q.requirements.map((r,i)=><li key={i}>{r}</li>)}</ul></li>)}</ol></section>
    <section><h4>Execution checkpoints</h4>{task.steps.map(step=><details key={step.id} className="task-step"><summary><span>{stepLabel(step)}</span><small>{step.status} · {step.attempts} attempts</small></summary><p className="research-meta">{step.depends_on.length?'Starts after its evidence search checkpoint.':'Runs against the saved source snapshot.'}</p>{step.result?<><p>{step.result.summary}</p>{step.result.gaps.length>0&&<ul className="task-gaps">{step.result.gaps.map((gap,i)=><li key={i}>{gap}</li>)}</ul>}{task.status!=='stale'&&step.result.artifacts?.map((artifact,index)=><article key={index}><h5>{artifact.title}</h5><p className="research-meta">{artifact.kind} / {artifact.status.replaceAll('_',' ')}</p><p style={{whiteSpace:'pre-wrap'}}>{artifact.text}</p><p>Sources: {artifact.source_ids.map(id=>papers.find(p=>p.document.source.id===id)?.document.source.title??id).join(', ')||'None linked'}</p>{artifact.evidence_ids.map(id=><button key={id} disabled={busy||!onEvidence} onClick={()=>void inspectEvidence(id)}>View artifact evidence {evidenceLabel(id)}</button>)}</article>)}{step.result.evidence_ids.map(id=><button key={id} disabled={busy||!onEvidence||task.status==='stale'} onClick={()=>void inspectEvidence(id)}>Inspect evidence {evidenceLabel(id)}</button>)}</>:<p>No committed result yet.</p>}</details>)}</section></div>
   <details className="task-events"><summary>Execution history and source binding</summary><p>Source snapshot: <code>{task.source_sha256}</code></p><p>Model input tokens: {task.usage.input_tokens}; output tokens: {task.usage.output_tokens}; provider cost: ${task.usage.cost_usd.toFixed(2)}. Source linkage does not establish scientific validity.</p><ol>{task.events.map((event,i)=><li key={i}><time>{event.at}</time> {event.message}</li>)}</ol></details>
  </>}
 <ResearchReasoning runId={runId} topic={topic} readOnly={readOnly} onEvidence={onEvidence}/>
 </section>;
}
