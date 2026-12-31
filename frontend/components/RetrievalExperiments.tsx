'use client';

import {useEffect,useState} from 'react';
import {researchApi} from '@/lib/research-api';
import type {RetrievalAttempt} from '@/types/retrieval-experiment';

const active = (row:RetrievalAttempt) => ['running','cancelling'].includes(row.status);
const percent = (n:number) => (100*n).toFixed(1);

export default function RetrievalExperiments({runId,readOnly}:{runId:string;readOnly:boolean}) {
 const [open,setOpen]=useState(false);
 const [rows,setRows]=useState<RetrievalAttempt[]>([]);
 const [version,refresh]=useState(0);
 const [repeats,setRepeats]=useState(1);
 const [project,setProject]=useState(false);
 const [question,setQuestion]=useState('');
 const [terms,setTerms]=useState('');
 const keywords=terms.split(',').map(term=>term.trim());
 const invalid=project && (!question.trim() || keywords.length>6 ||
   keywords.some(k=>!/^[a-zA-Z]{1,64}$/.test(k)) ||
   new Set(keywords.map(k=>k.toLowerCase())).size!==keywords.length);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const [loadError,setLoadError]=useState('');

 useEffect(()=>{
   if(!open || busy) return;
   let stopped=false;
   let timer:ReturnType<typeof setTimeout>;
   async function load(){
     try {
       const {items}=await researchApi.retrievalHistory(runId);
       if(stopped) return;
       setRows(items);
       setLoadError('');
       if(items.some(active)) timer=setTimeout(load,1500);
     } catch(e) {
       if(!stopped) setLoadError(String(e));
     }
   }
   void load();
   return ()=>{stopped=true;clearTimeout(timer);};
 },[runId,open,version,busy]);

 async function submit(action:()=>Promise<unknown>){
   setBusy(true);
   setError('');
   try {await action();}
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
 const disabled=readOnly || busy || rows.some(active);
 return <details className="research-advanced" onToggle={e=>setOpen(e.currentTarget.open)}>
   <summary>Retrieval experiments</summary>
   <label>Corpus <select disabled={disabled} value={project?'project':'demo'} onChange={e=>setProject(e.target.value==='project')}>
     <option value="demo">Demo · 3 papers, 5 questions</option>
     <option value="project">Saved project evidence</option>
   </select></label>
   {project && <fieldset disabled={disabled}>
     <legend>Freeze saved evidence for one comparison</legend>
     <label>Research question <input value={question} maxLength={2000} onChange={e=>setQuestion(e.target.value)}/></label>
     <label>Keywords <input value={terms} maxLength={400} placeholder="missing, imputation" onChange={e=>setTerms(e.target.value)}/></label>
     <p>Enter 1–6 distinct English words separated by commas. Each word guides retrieval and counts as one coverage criterion.</p>
   </fieldset>}
   <p>Keyword coverage does not establish scientific validity. Project papers and observations stay unchanged.</p>
   <div className="task-actions">
     <label>Repeats <select disabled={disabled} value={repeats} onChange={e=>setRepeats(Number(e.target.value))}>
       {[1,2,3,4,5].map(n=><option key={n}>{n}</option>)}
     </select></label>
     <button type="button" disabled={disabled || invalid} onClick={()=>submit(()=>researchApi.startRetrieval(runId,project?{repeats,question:question.trim(),keywords}:{repeats}))}>Start comparison</button>
     <button type="button" onClick={()=>refresh(v=>v+1)}>Refresh history</button>
   </div>
   {(error || loadError) && <p role="alert">{error || loadError}</p>}
   {rows.map(row=><article key={row.id}>
     <h4>{row.id.slice(0,8)} · {row.status}</h4>
     <p>{row.case ? row.case.question+' · '+row.case.subquestions.join(', ') : 'Demo'} {row.corpus && ' · Corpus '+row.corpus.slice(0,12)}</p>
     {row.status==='inputs_changed' && <p>Evidence, configuration, code or environment changed. Start a new comparison to establish a new baseline.</p>}
     {row.raw_sha256 && ['completed','reproduced'].includes(row.status) &&
       <button type="button" disabled={busy} onClick={()=>submit(()=>download(row.id))}>Download blind review</button>}
     <p>{new Date(row.started*1000).toLocaleString()} · Repeats {row.repeats}{row.parent && ' · Replay of '+row.parent.slice(0,8)}</p>
     {row.status==='running' && <button type="button" disabled={readOnly || busy} onClick={()=>submit(()=>researchApi.cancelRetrieval(runId,row.id))}>Cancel</button>}
     {['completed','reproduced'].includes(row.status) && <button type="button" disabled={disabled} onClick={()=>submit(()=>researchApi.startRetrieval(runId,{parent:row.id}))}>Replay</button>}
     {!!row.pairs?.length && <details><summary>Paired keyword coverage</summary>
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
 </details>;
}
