'use client';

import ReplayDifferences from './ReplayDifferences';
import ReportArchive from './ReportArchive';
import ExperimentComparison from './ExperimentComparison';
import ExperimentReviews from './ExperimentReviews';
import {useEffect,useRef,useState} from 'react';
import {researchApi} from '@/lib/research-api';
import type {RetrievalAttempt} from '@/types/retrieval-experiment';

const active = (row:RetrievalAttempt) => ['running','cancelling'].includes(row.status);
const percent = (n:number) => (100*n).toFixed(1);

export default function RetrievalExperiments({runId,readOnly}:{runId:string;readOnly:boolean}) {
 const [open,setOpen]=useState(false);
 const [rows,setRows]=useState<RetrievalAttempt[]>([]);
 const [filter,setFilter]=useState<{status?:string;baseline?:string;candidate?:string}>({});
 const [before,setBefore]=useState<number>();
 const [cursor,setCursor]=useState<number|null>(null);
 const [running,setRunning]=useState(false);
 const [loading,setLoading]=useState(false);
 const [version,refresh]=useState(0);
 const historyHeading=useRef<HTMLHeadingElement>(null);
 function changeFilter(next:typeof filter){
   setRows([]);
   setCursor(null);
   setBefore(undefined);
   setFilter(next);
   setLoading(true);
   setError('');
   setLoadError('');
 }
 const [repeats,setRepeats]=useState(1);
 const [project,setProject]=useState(false);
 const [drafts,setDrafts]=useState([{question:'',queries:'',terms:''}]);
 function edit(index:number,patch:Partial<typeof drafts[number]>){
   setDrafts(items=>items.map((item,i)=>i===index?{...item,...patch}:item));
 }
 const questions=drafts.map(d=>({
   question:d.question.trim(),
   subquestions:d.queries.split('\n').map(q=>q.trim()).filter(Boolean),
   keywords:d.terms.split(',').map(term=>term.trim())
 }));
 const distinct=(items:string[])=>new Set(items.map(k=>k.toLowerCase())).size===items.length;
 const invalid=project && (!distinct(questions.map(q=>q.question)) ||
   questions.some(({question,subquestions,keywords})=>!question || keywords.length>6 ||
     keywords.some(k=>!/^[a-zA-Z]{1,64}$/.test(k)) || !distinct(keywords) ||
     subquestions.length>6 || subquestions.some(q=>q.length>2000) || !distinct(subquestions)));
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const [loadError,setLoadError]=useState('');

 useEffect(()=>{
   if(!open || busy) return;
   let stopped=false;
   let timer:ReturnType<typeof setTimeout>;
   async function load(older=before){
     try {
       const page=await researchApi.retrievalHistory(runId,older?{...filter,before:older}:filter);
       const {items}=page;
       if(stopped) return;
       const hasActive=page.active??items.some(active);
       setRunning(hasActive);
       setRows(previous=>{
         if(older) return [...previous,...items.filter(row=>!previous.some(p=>p.id===row.id))];
         if(!before) return items;
         // Refresh the live first page without removing expanded history.
         const ids=new Set(items.map(row=>row.id));
         return [...items,...previous.filter(row=>!active(row)&&!ids.has(row.id))];
       });
       if(older || !before) setCursor(page.next_cursor??null);
       setLoadError('');
       if(hasActive || older) timer=setTimeout(()=>load(0),older?0:1500);
     } catch(e) {
       if(!stopped) setLoadError(String(e));
     } finally {
       if(!stopped) setLoading(false);
     }
   }
   void load();
   return ()=>{stopped=true;clearTimeout(timer);};
 },[runId,open,version,busy,filter,before]);

 async function submit(action:()=>Promise<unknown>,showLatest=false){
   setBusy(true);
   setError('');
   try {await action();if(showLatest) changeFilter({});}
   catch(e){setError(String(e));}
   finally {setBusy(false);refresh(v=>v+1);}
 }
 async function download(id:string){
   const blob=await researchApi.retrievalReview(runId,id);
   const url=URL.createObjectURL(blob);
   const link=document.createElement('a');
   link.href=url;
   link.download='blind-review-'+id+'.json';
   link.click();
   setTimeout(()=>URL.revokeObjectURL(url),1000);
 }
 const disabled=readOnly || busy || running;
 return <details className="research-advanced" onToggle={e=>{setOpen(e.currentTarget.open);setLoading(e.currentTarget.open);}}>
   <summary>Retrieval experiments</summary>
   <label>Corpus <select disabled={disabled} value={project?'project':'demo'} onChange={e=>setProject(e.target.value==='project')}>
     <option value="demo">Demo · 3 papers, 5 questions</option>
     <option value="project">Saved project evidence</option>
   </select></label>
   {project && <fieldset disabled={disabled}>
     <legend>Compare up to five questions on one snapshot</legend>
     <p>Use distinct questions. Enter up to six retrieval subquestions, one per line, or leave blank to search with the question itself. Only scoring uses the 1–6 distinct comma-separated English keywords.</p>
     {drafts.map((draft,i)=><fieldset key={i}>
       <legend>Question {i+1}</legend>
       <label>Research question <input value={draft.question} maxLength={2000} onChange={e=>edit(i,{question:e.target.value})}/></label>
       <label>Retrieval subquestions <textarea rows={2} value={draft.queries} onChange={e=>edit(i,{queries:e.target.value})}/></label>
       <label>Scoring keywords <input value={draft.terms} maxLength={400} placeholder="missing, imputation" onChange={e=>edit(i,{terms:e.target.value})}/></label>
       {drafts.length>1 && <button type="button" onClick={()=>setDrafts(items=>items.filter((_,j)=>j!==i))}>Remove question {i+1}</button>}
     </fieldset>)}
     <button type="button" disabled={drafts.length>=5} onClick={()=>setDrafts(items=>[...items,{question:'',queries:'',terms:''}])}>Add question</button>
   </fieldset>}
   <p>Keyword coverage does not establish scientific validity. Project papers and observations stay unchanged.</p>
   <div className="task-actions">
     <label>Repeats <select disabled={disabled} value={repeats} onChange={e=>setRepeats(Number(e.target.value))}>
       {[1,2,3,4,5].map(n=><option key={n}>{n}</option>)}
     </select></label>
     <button type="button" disabled={disabled || invalid} onClick={()=>submit(()=>researchApi.startRetrieval(runId,project?{repeats,questions}:{repeats}),true)}>Start comparison</button>
     <button type="button" onClick={()=>{setLoading(true);setBefore(undefined);refresh(v=>v+1);}}>Refresh history</button>
   </div>
   {(error || loadError) && <p role="alert">{error || loadError}</p>}
   <ReportArchive key={runId} runId={runId} onLocate={(baseline,candidate)=>{
     changeFilter({baseline,candidate});
     historyHeading.current?.focus();
   }}/>
   <h4 tabIndex={-1} ref={historyHeading}>{filter.baseline?'Original experiments':'Experiment history'}</h4>
   {filter.baseline ? <button type="button" onClick={()=>changeFilter({})}>Back to all experiments</button> :
     <label>Experiment status <select value={filter.status??''} onChange={e=>changeFilter(e.target.value?{status:e.target.value}:{})}>
       <option value="">All statuses</option>
       {['running','cancelling','completed','reproduced','inputs_changed','mismatch','cancelled','failed','timeout','interrupted'].map(status=>
         <option key={status} value={status}>{status.replace('_',' ')}</option>)}
     </select></label>}
   {loading && <p role="status">Loading experiment history…</p>}
   {running && !rows.some(active) && <button type="button" onClick={()=>changeFilter({})}>Show active experiment</button>}
   {!loading && !loadError && !rows.length && <p>No matching experiments.</p>}
   <ExperimentComparison readOnly={readOnly} runId={runId} attempts={rows}/>
   {rows.map(row=><article key={row.id}>
     <h4>{filter.baseline && (filter.baseline===row.id?'Reference · ':'Candidate · ')}{row.id.slice(0,8)} · {row.status}</h4>
     <p>{row.cases?.length ? 'Project evidence' : row.case ? row.case.question+' · '+row.case.subquestions.join(', ') : 'Demo'} {row.corpus && ' · Corpus '+row.corpus.slice(0,12)}</p>
     {!!row.cases?.length && <details><summary>Questions and scoring criteria ({row.cases.length})</summary>
       {row.cases.map(c=><section key={c.id}>
         <strong>{c.id} · {c.question}</strong>
         <p>Retrieval · {c.subquestions.join(' / ')}</p>
         <p>Scoring · {c.facets.map(f=>f.join(' or ')).join(', ')}</p>
       </section>)}
     </details>}
     {['inputs_changed','mismatch'].includes(row.status) && <ReplayDifferences runId={runId} attempt={row}/>}
     {row.raw_sha256 && ['completed','reproduced'].includes(row.status) &&
       <><button type="button" disabled={busy} onClick={()=>submit(()=>download(row.id))}>Download blind review</button>
       <ExperimentReviews runId={runId} attempt={row.id} readOnly={readOnly}/></>}
     <p>{new Date(row.started*1000).toLocaleString()} · Repeats {row.repeats}{row.parent && ' · Replay of '+row.parent.slice(0,8)}</p>
     {row.status==='running' && <button type="button" disabled={readOnly || busy} onClick={()=>submit(()=>researchApi.cancelRetrieval(runId,row.id))}>Cancel</button>}
     {['completed','reproduced'].includes(row.status) && <button type="button" disabled={disabled} onClick={()=>submit(()=>researchApi.startRetrieval(runId,{parent:row.id}),true)}>Replay</button>}
     {!!row.pairs?.length && <details open={filter.baseline?true:undefined}><summary>Paired keyword coverage</summary>
       <div style={{overflowX:'auto'}}><table>
         <thead><tr><th>Question</th><th>Repeat</th><th>Baseline</th><th>Agent</th><th>Change (pp)</th><th>Status</th></tr></thead>
         <tbody>{row.pairs.map(p=><tr key={p.case_id+':'+p.repeat}>
           <td>{p.case_id}</td><td>{p.repeat}</td>
           <td>{percent(p.baseline.metrics.lexical_facet_coverage)}%</td>
           <td>{percent(p.executor.metrics.lexical_facet_coverage)}%</td>
           <td>{percent(p.lexical_delta)}</td><td>{p.executor_status}</td>
         </tr>)}</tbody>
       </table></div>
     </details>}
   </article>)}
   {cursor!==null && <button type="button" disabled={loading||busy} onClick={()=>{setLoading(true);setBefore(cursor);refresh(v=>v+1);}}>Load older experiments</button>}
 </details>;
}
