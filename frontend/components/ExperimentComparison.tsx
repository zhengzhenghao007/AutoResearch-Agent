'use client';

import ExperimentReviews from './ExperimentReviews';
import {useState} from 'react';
import {researchApi} from '@/lib/research-api';
import type {AttemptComparison,SavedComparison,RetrievalAttempt} from '@/types/retrieval-experiment';

const reasons={empty:'No quotations',unreviewed:'Review incomplete',unclear:'All verdicts unclear'};
const percent=(value:number)=>(100*value).toFixed(2);

function save(blob:Blob,name:string){
 const url=URL.createObjectURL(blob);
 const link=document.createElement('a');
 link.href=url;
 link.download=name;
 link.click();
 setTimeout(()=>URL.revokeObjectURL(url),1000);
}

export default function ExperimentComparison({runId,attempts,readOnly=false}:{runId:string;attempts:RetrievalAttempt[];readOnly?:boolean}){
 const eligible=attempts.filter(a=>a.raw_sha256 && ['completed','reproduced'].includes(a.status));
 if(eligible.length<2) return null;
 return <Compare key={eligible.map(a=>a.id).join(':')} runId={runId} readOnly={readOnly} attempts={eligible}/>;
}

function Compare({runId,attempts,readOnly=false}:{runId:string;attempts:RetrievalAttempt[];readOnly?:boolean}){
 const [baseline,setBaseline]=useState(attempts[1].id);
 const [candidate,setCandidate]=useState(attempts[0].id);
 const [drop,setDrop]=useState('0');
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const [savedHere,setSavedHere]=useState<SavedComparison[]>([]);
 const [result,setResult]=useState<AttemptComparison|null>(null);
 const invalid=baseline===candidate || !drop.trim() || !Number.isFinite(+drop) || +drop<0 || +drop>100;
 const name=baseline.slice(0,8)+'-'+candidate.slice(0,8)+'.json';
 function clear(){
   setError('');
   setResult(null);
 }
 async function scoreRevision(revision:string){
   clear();
   setBusy(true);
   try{
     const saved=await researchApi.saveComparison(runId,baseline,candidate,revision,Number(drop)/100);
     setSavedHere(rows=>[saved,...rows.filter(r=>r.id!==saved.id)]);
     setResult(saved);
   }finally{setBusy(false);}
 }
 async function run(file?:File){
   clear();
   setBusy(true);
   try{
     if(!file){
       save(await researchApi.comparisonPool(runId,baseline,candidate),'pool-'+name);
       return;
     }
     if(file.size>20*1024*1024) throw Error('Choose a reviewed JSON file up to 20 MiB.');
     const packet=JSON.parse(await file.text());
     setResult(await researchApi.compareAttempts(runId,baseline,candidate,packet,Number(drop)/100));
   }catch(e){setError(String(e));}
   finally{setBusy(false);}
 }
 const options=attempts.map(a=><option key={a.id} value={a.id}>
   {a.id.slice(0,8)} · {new Date(a.started*1000).toLocaleString()} · {a.cases?.length||a.case?'Project':'Demo'} · {a.repeats} repeats
 </option>);
 return <details className="research-advanced">
   <summary>Compare experiment quality</summary>
   <p>Choose two runs with the same corpus, questions and repeats. Review the shared pool in Reading &amp; Evidence, then upload the exported review here. Score reviewed pool previews a file. To retain reviews and reports, import the file under Shared pool reviews and score the selected version.</p>
   <fieldset disabled={busy}>
     <legend>Agent strict support</legend>
     <label>Reference run <select value={baseline} onChange={e=>{clear();setBaseline(e.target.value);}}>{options}</select></label>
     <label>Candidate run <select value={candidate} onChange={e=>{clear();setCandidate(e.target.value);}}>{options}</select></label>
     <label>Allowed drop (pp) <input type="number" min="0" max="100" step="any" value={drop} onChange={e=>{clear();setDrop(e.target.value);}}/></label>
     {invalid && <p>Select different runs and a tolerance of 0–100 percentage points.</p>}
     <button type="button" disabled={invalid} onClick={()=>run()}>Download shared blind pool</button>
     <label>Score reviewed pool<input type="file" accept=".json" disabled={invalid} onChange={e=>{
       const file=e.target.files?.[0];e.target.value='';
       if(file) void run(file);
     }}/></label>
   </fieldset>
   {busy && <p role="status">Checking experiment inputs…</p>}
   {!invalid && <>
     <ExperimentReviews key={baseline+candidate} runId={runId} attempt={'pool-'+baseline+'-'+candidate}
       readOnly={readOnly||busy} onScore={scoreRevision}/>
     <SavedReports key={'history-'+baseline+candidate} runId={runId} baseline={baseline} candidate={candidate}
       latest={savedHere.filter(r=>r.baseline===baseline && r.candidate===candidate)}/>
   </>}
   {error && <p role="alert">{error}</p>}
   {result && <>
     {result.status==='insufficient'?<>
       <p>Insufficient evidence for comparison</p>
       <ul>{result.missing.map(m=><li key={[m.version,m.case_id,m.repeat].join(':')}>
         {m.version==='old'?'Reference':'Candidate'} · {m.case_id} · Repeat {m.repeat} · {reasons[m.reason]} ({m.reviewed}/{m.unique} reviewed)
       </li>)}</ul>
     </>:<>
       <p>{result.status==='regression'?'Regression beyond tolerance':'Within tolerance'} · Reference {percent(result.before)}% · Candidate {percent(result.after)}% · Change {percent(result.delta)} pp</p>
       <p>Repeats are averaged within each question, then questions receive equal weight. Unclear verdicts are excluded from strict support.</p>
     </>}
     <button type="button" onClick={()=>save(new Blob([JSON.stringify(result,null,2)],{type:'application/json'}),'comparison-'+name)}>Download comparison report</button>
   </>}
 </details>;
}

function SavedReports({runId,baseline,candidate,latest}:{
 runId:string;baseline:string;candidate:string;latest:SavedComparison[];
}){
 const [items,setItems]=useState<SavedComparison[]|null>(null);
 const [error,setError]=useState('');
 async function load(){
   setError('');
   try{setItems((await researchApi.comparisonHistory(runId,baseline,candidate)).items);}
   catch(e){setError(String(e));}
 }
 const reports=items || latest.length ? [...latest.filter(r=>!items?.some(i=>i.id===r.id)),...(items??[])] : null;
 return <details onToggle={event=>{if(event.currentTarget.open) void load();}}>
   <summary>Saved comparisons</summary>
   <p>Reference {baseline.slice(0,8)} · Candidate {candidate.slice(0,8)}</p>
   {error && <p role="alert">{error}</p>}
   {reports?.length===0 && <p>No saved reports for this direction.</p>}
   {reports?.map(r=><article key={r.id}>
     <p>{new Date(r.created*1000).toLocaleString()} · Review {r.revision.slice(0,8)} · Threshold {percent(r.allowed_drop)} pp</p>
     <p>{r.status==='insufficient'?'Insufficient evidence · '+r.missing.length+' missing rows':
       (r.status==='pass'?'Within threshold':'Regression')+' · '+percent(r.before)+'% → '+percent(r.after)+'%'}</p>
     <button type="button" onClick={()=>save(new Blob([JSON.stringify(r,null,2)],{type:'application/json'}),'comparison-'+r.id+'.json')}>Download saved report</button>
   </article>)}
 </details>;
}
