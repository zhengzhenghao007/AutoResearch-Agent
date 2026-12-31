'use client';

import {useState} from 'react';
import {researchApi} from '@/lib/research-api';
import type {ExperimentReview,ReviewComparison} from '@/types/retrieval-experiment';

const rate=(n:number|null)=>n===null?'N/A':(100*n).toFixed(1)+'%';

export default function ExperimentReviews({runId,attempt,readOnly,onScore}:{
  runId:string;attempt:string;readOnly:boolean;onScore?:(revision:string)=>Promise<void>;
}){
 const [history,setHistory]=useState<ExperimentReview[]>([]);
 const [selected,setSelected]=useState('');
 const [second,setSecond]=useState('');
 const [comparison,setComparison]=useState<ReviewComparison|null>(null);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const [loaded,setLoaded]=useState(false);
 const originals=history.filter(item=>!item.merge);
 const disputes=comparison?.audit.filter(r=>r.status==='disputed')??[];
 const current=history.find(item=>item.id===selected)??history[0];

 async function perform(action:()=>Promise<void>){
   setBusy(true);
   setError('');
   try {await action();}
   catch(e){setError(String(e));}
   finally {setBusy(false);}
 }
 async function refresh(){
   const {items}=await researchApi.experimentReviews(runId,attempt);
   setSelected(previous=>previous || items[0]?.id || "");
   setHistory(items);
   setLoaded(true);
 }
 async function upload(file:File){
   if(file.size>20*1024*1024) throw Error('Select a JSON file up to 20 MiB.');
   const packet=JSON.parse(await file.text());
   const {id}=await researchApi.importExperimentReview(runId,attempt,packet);
   setSelected(id);setSecond('');setComparison(null);
   await refresh();
 }
 async function merge(first:string,file?:File){
   if(file && file.size>20*1024*1024) throw Error('Select a decision file up to 20 MiB.');
   const decision=file?JSON.parse(await file.text()):null;
   const {id}=await researchApi.mergeReviews(runId,attempt,first,second,decision);
   setComparison(null);
   setSecond('');
   setSelected(id);
   await refresh();
 }
 function exportAudit(){
   const url=URL.createObjectURL(new Blob([JSON.stringify(comparison)],{type:'application/json'}));
   const link=document.createElement('a');
   link.href=url;
   link.download='disputes-'+attempt+'.json';
   link.click();
   setTimeout(()=>URL.revokeObjectURL(url),1000);
 }
 async function download(id:string){
   const blob=await researchApi.savedExperimentReview(runId,attempt,id);
   const link=document.createElement('a');
   const url=URL.createObjectURL(blob);
   link.href=url;
   link.download='review-'+id+'.json';
   link.click();
   setTimeout(()=>URL.revokeObjectURL(url),1000);
 }
 return <details onToggle={e=>{if(e.currentTarget.open && !busy) void perform(refresh);}}>
   <summary>{onScore?'Shared pool reviews':'Human reviews'}</summary>
   <p>Import the review exported from Reading &amp; Evidence. Reviewer names, reasons and quotations are saved with the selected experiment or pair. Identical files reuse the existing version.</p>
   <label>Import reviewed JSON<input type="file" accept=".json" disabled={busy || readOnly} onChange={e=>{
     const file=e.target.files?.[0];
     e.target.value='';
     if(file) void perform(()=>upload(file));
   }}/></label>
   {error && <p role="alert">{error}</p>}
   {busy && <p role="status">Working…</p>}
   {loaded && !current && !busy && <p>No saved reviews.</p>}
   {current && <>
     <label>Review version <select disabled={busy} value={current.id} onChange={e=>{setSelected(e.target.value);setSecond('');setComparison(null);}}>
       {history.map(item=><option key={item.id} value={item.id}>{new Date(item.created*1000).toLocaleString()} · {item.id.slice(0,8)}{item.merge?' · Merged':''}</option>)}
     </select></label>
     <button type="button" disabled={busy} onClick={()=>perform(()=>download(current.id))}>Download saved review</button>
     {onScore && <button type="button" disabled={busy||readOnly} onClick={()=>perform(()=>onScore(current.id))}>Score and save comparison</button>}
     {current.merge ? <p>Merged {current.merge.first.slice(0,8)} + {current.merge.second.slice(0,8)} · {current.merge.agreed} agreed · {current.merge.resolved} resolved · {current.merge.pending} pending</p>
      : originals.length>1 && <fieldset disabled={busy}>
       <legend>Independent review</legend>
       <label>Compare with <select value={second} onChange={e=>{setSecond(e.target.value);setComparison(null);}}>
         <option value="">Choose another version</option>
         {originals.filter(item=>item.id!==current.id).map(item=><option key={item.id} value={item.id}>{new Date(item.created*1000).toLocaleString()} · {item.id.slice(0,8)}</option>)}
       </select></label>
       <button type="button" disabled={!second} onClick={()=>perform(async()=>{
         setComparison(await researchApi.compareReviews(runId,attempt,current.id,second));
       })}>Compare reviews</button>
       {comparison && <>
         <p>{comparison.audit.filter(r=>r.status==='agreed').length} agreed · {disputes.length} disputed · {comparison.audit.filter(r=>r.status==='pending').length} pending</p>
         {disputes.length ? <>
           <ul>{disputes.map(r=><li key={r.uid}>Disputed item {r.uid.slice(0,12)}</li>)}</ul>
           <button type="button" onClick={exportAudit}>Download dispute audit</button>
           <p>In Reading &amp; Evidence, open {onScore?'the shared blind pool':'the blank blind review'} and this audit. A third reviewer must decide every dispute. Keep the same version order here.</p>
           <label>Import decision and save merge<input type="file" accept=".json" disabled={readOnly} onChange={e=>{
             const file=e.target.files?.[0];e.target.value='';
             if(file) void perform(()=>merge(current.id,file));
           }}/></label>
         </> : <button type="button" disabled={readOnly || !comparison.audit.some(r=>r.status==='agreed')} onClick={()=>perform(()=>merge(current.id))}>Save merged review</button>}
       </>}
     </fieldset>}
     <p>{current.reviewed} of {current.total} unique review items labeled · Snapshot {current.snapshot_hash.slice(0,12)}</p>
     <p>Coverage includes unclear verdicts. Strict support excludes unclear and unreviewed items. N/A means no eligible items.</p>
     <div style={{overflowX:'auto'}}><table>
       <thead><tr><th>Question</th><th>Repeat</th><th>Method</th><th>Reviewed</th><th>Unclear</th><th>Coverage</th><th>Strict support</th></tr></thead>
       <tbody>{current.rows.map(r=><tr key={[r.version,r.case_id,r.repeat,r.method].join(':')}>
         <td>{r.version && r.version+' · '}{r.case_id}</td><td>{r.repeat}</td><td>{r.method}</td><td>{r.reviewed}/{r.unique}</td>
         <td>{r.unclear}</td><td>{rate(r.coverage)}</td><td>{rate(r.strict_support)}</td>
       </tr>)}</tbody>
     </table></div>
   </>}
 </details>;
}
