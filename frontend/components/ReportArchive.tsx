'use client';

import {useState} from 'react';
import {researchApi} from '@/lib/research-api';
import type {ArchivedReport,ReviewDecision} from '@/types/retrieval-experiment';

function download(blob:Blob,name:string){
 const link=document.createElement('a');
 link.href=URL.createObjectURL(blob);
 link.download=name+'.json';
 link.click();
 setTimeout(()=>URL.revokeObjectURL(link.href),1000);
}

type ArchiveProps={runId:string;onLocate?:(baseline:string,candidate:string)=>void};

function ArchiveEntry({runId,entry,onLocate}:ArchiveProps & {entry:ArchivedReport}){
 const {report:r,merge}=entry;
 const scope='pool-'+r.baseline+'-'+r.candidate;
 const [decisions,setDecisions]=useState<ReviewDecision[]|null>(null);
 const [error,setError]=useState('');
 const [busy,setBusy]=useState(false);
 async function load(version?:string){
   setBusy(true);
   setError('');
   try{
     if(version) download(await researchApi.savedExperimentReview(runId,scope,version),'review-'+version);
     else setDecisions((await researchApi.reviewDecisions(runId,scope,r.revision)).items);
   }catch(e){setError(String(e));}
   finally{setBusy(false);}
 }
 return <article>
   <h4>{new Date(r.created*1000).toLocaleString()} · {merge?'Merged review':'Imported review'} · {r.id.slice(0,8)}</h4>
   <p>Reference {r.baseline.slice(0,8)} → Candidate {r.candidate.slice(0,8)} · Allowed drop {(100*r.allowed_drop).toFixed(2)} pp</p>
   <p>{r.status==='insufficient'?'Insufficient evidence · '+r.missing.length+' missing rows':
     (r.status==='pass'?'Within tolerance':'Regression')+' · Strict support '+(100*r.before).toFixed(2)+'% → '+(100*r.after).toFixed(2)+'%'}</p>
   {onLocate && <button type="button" onClick={()=>onLocate(r.baseline,r.candidate)}>View original experiments</button>}
   <button type="button" onClick={()=>download(new Blob([JSON.stringify(r,null,2)],{type:'application/json'}),'comparison-'+r.id)}>Download report</button>
   <button type="button" disabled={busy} onClick={()=>load(r.revision)}>Download review {r.revision.slice(0,8)}</button>
   {merge && <>
     <p>{merge.agreed} agreed · {merge.resolved} resolved · {merge.pending} pending</p>
     <button type="button" disabled={busy} onClick={()=>load(merge.first)}>First review {merge.first.slice(0,8)}</button>
     <button type="button" disabled={busy} onClick={()=>load(merge.second)}>Second review {merge.second.slice(0,8)}</button>
     {merge.resolved>0 && <button type="button" disabled={busy} aria-expanded={!!decisions}
       onClick={()=>decisions?setDecisions(null):load()}>{decisions?'Hide adjudications':'View adjudications'}</button>}
   </>}
   {error && <p role="alert">{error}</p>}
   {decisions?.map(item=><section key={item.uid}>
     <h5>{item.question}</h5>
     <p>{item.source_id} · Page {item.page}</p>
     <blockquote>{item.quote}</blockquote>
     {(['first','second','decision'] as const).map(role=><p key={role}>
       <strong>{role==='decision'?'Adjudicator':role==='first'?'First reviewer':'Second reviewer'} · {item[role].reviewer} · {item[role].verdict}</strong> {item[role].reason}
     </p>)}
   </section>)}
 </article>;
}

export default function ReportArchive({runId,onLocate}:ArchiveProps){
 const [entries,setEntries]=useState<ArchivedReport[]>([]);
 const [cursor,setCursor]=useState<number|null>(null);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 async function load(before?:number){
   setBusy(true);
   setError('');
   try{
     const page=await researchApi.reportIndex(runId,before);
     setEntries(rows=>before?[...rows,...page.items]:page.items);
     setCursor(page.next_cursor);
   }catch(e){setError(String(e));}
   finally{setBusy(false);}
 }
 return <details className="research-advanced" onToggle={e=>{if(e.currentTarget.open&&!busy)void load();}}>
   <summary>Project comparison reports</summary>
   <p>All saved comparisons, newest first. Review files and adjudications include reviewer names and reasons.</p>
   <button type="button" disabled={busy} onClick={()=>load()}>Refresh reports</button>
   {busy && <p role="status">Loading reports…</p>}
   {error && <p role="alert">{error}</p>}
   {!busy&&!error&&!entries.length && <p>No saved comparison reports.</p>}
   {entries.map(entry=><ArchiveEntry onLocate={onLocate} key={entry.report.id} runId={runId} entry={entry}/>)}
   {cursor!==null && <button type="button" disabled={busy} onClick={()=>load(cursor)}>Load older reports</button>}
 </details>;
}
