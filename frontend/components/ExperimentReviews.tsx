'use client';

import {useState} from 'react';
import {researchApi} from '@/lib/research-api';
import type {ExperimentReview} from '@/types/retrieval-experiment';

const rate=(n:number|null)=>n===null?'N/A':(100*n).toFixed(1)+'%';

export default function ExperimentReviews({runId,attempt,readOnly}:{
  runId:string;attempt:string;readOnly:boolean;
}){
 const [history,setHistory]=useState<ExperimentReview[]>([]);
 const [selected,setSelected]=useState('');
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const [loaded,setLoaded]=useState(false);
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
   setHistory(items);
   setLoaded(true);
 }
 async function upload(file:File){
   if(file.size>20*1024*1024) throw Error('Select a JSON file up to 20 MiB.');
   const packet=JSON.parse(await file.text());
   const {id}=await researchApi.importExperimentReview(runId,attempt,packet);
   setSelected(id);
   await refresh();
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
   <summary>Human reviews</summary>
   <p>Import the review exported from Reading &amp; Evidence. Reviewer names, reasons and quotations are saved with this experiment. Identical files reuse the existing version.</p>
   <label>Import reviewed JSON<input type="file" accept=".json" disabled={busy || readOnly} onChange={e=>{
     const file=e.target.files?.[0];
     e.target.value='';
     if(file) void perform(()=>upload(file));
   }}/></label>
   {error && <p role="alert">{error}</p>}
   {busy && <p role="status">Working…</p>}
   {loaded && !current && !busy && <p>No saved reviews.</p>}
   {current && <>
     <label>Review version <select disabled={busy} value={current.id} onChange={e=>setSelected(e.target.value)}>
       {history.map(item=><option key={item.id} value={item.id}>{new Date(item.created*1000).toLocaleString()} · {item.id.slice(0,8)}</option>)}
     </select></label>
     <button type="button" disabled={busy} onClick={()=>perform(()=>download(current.id))}>Download saved review</button>
     <p>{current.reviewed} of {current.total} unique review items labeled · Snapshot {current.snapshot_hash.slice(0,12)}</p>
     <p>Coverage includes unclear verdicts. Strict support excludes unclear and unreviewed items. N/A means no eligible items.</p>
     <div style={{overflowX:'auto'}}><table>
       <thead><tr><th>Question</th><th>Repeat</th><th>Method</th><th>Reviewed</th><th>Unclear</th><th>Coverage</th><th>Strict support</th></tr></thead>
       <tbody>{current.rows.map(r=><tr key={[r.case_id,r.repeat,r.method].join(':')}>
         <td>{r.case_id}</td><td>{r.repeat}</td><td>{r.method}</td><td>{r.reviewed}/{r.unique}</td>
         <td>{r.unclear}</td><td>{rate(r.coverage)}</td><td>{rate(r.strict_support)}</td>
       </tr>)}</tbody>
     </table></div>
   </>}
 </details>;
}
