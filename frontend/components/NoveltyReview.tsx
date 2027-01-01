'use client';
import HypothesisHistory from './HypothesisHistory';
import HypothesisDraft from './HypothesisDraft';
import PriorWorkSearch from './PriorWorkSearch';
import {useState} from 'react';
import type {Dimension,Proposal,NoveltyReport,ComparisonNote,SavedNote} from '@/types/novelty';
import {researchApi} from '@/lib/research-api';

const labels:Record<Dimension,string>={problem:'Research problem',method:'Proposed method',dataset:'Dataset',metric:'Evaluation metric',conditions:'Application conditions'};
const dimensions=Object.keys(labels) as Dimension[];

export default function NoveltyReview({runId,onEvidence,readOnly=false}:{readOnly?:boolean;runId:string;onEvidence:(id:string,source:string)=>void}){
 const [proposal,setProposal]=useState<Proposal>({});
 const [report,setReport]=useState<NoveltyReport|null>(null);
 const [aliases,setAliases]=useState('');
 const [notes,setNotes]=useState<SavedNote[]>([]);
 const [loaded,setLoaded]=useState(false);
 const query={...proposal,aliases:aliases.split(/\r?\n/).map(a=>a.trim()).filter(Boolean)};
 async function history(){
  setBusy(true);setError('');setNotes([]);setLoaded(false);
  try{setNotes((await researchApi.noveltyNotes(runId)).items);setLoaded(true);}
  catch(e){setError(e instanceof Error?e.message:'Unable to load history.');}
  finally{setBusy(false);}
 }
 const [outdated,setOutdated]=useState(false);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 async function search(){
  setReport(null);setError('');setBusy(true);
  try{
   const result=await researchApi.noveltyReview(runId,query);
   if(result.run_id!==runId)throw Error('Report belongs to another project.');
   setReport(result);setOutdated(false);
  }catch(e){setError(e instanceof Error?e.message:'Local search failed.');}
  finally{setBusy(false);}
 }
 return <details className="quality-review"><summary>Find similar work</summary>
  <p>Compare your proposal with extracted quotations from all saved papers. Shared terms guide reading. They cannot establish originality or equivalent methods.</p>
  <fieldset disabled={busy}>
   <div style={{display:'grid',gap:'0.8rem',gridTemplateColumns:'repeat(auto-fit,minmax(min(100%, 15rem),1fr))'}}>
   {dimensions.map(k=><label key={k}>{labels[k]}<input maxLength={500} value={proposal[k]??''} onChange={e=>{
    setProposal({...proposal,[k]:e.target.value});setReport(null);setError('');
   }}/></label>)}</div>
   <label>Method aliases (one per line)<textarea value={aliases} onChange={e=>{setAliases(e.target.value);setReport(null);setError('');}}/></label>
   <button type="button" disabled={!dimensions.some(k=>proposal[k]?.trim())} onClick={()=>void search()}>{busy?'Checking quotations…':'Search saved papers'}</button>
  </fieldset>
  <button type="button" disabled={busy} onClick={()=>void history()}>Load comparison history</button>
  <HypothesisHistory onEvidence={onEvidence} readOnly={readOnly} key={runId} runId={runId}/>
  <PriorWorkSearch key={report?.snapshot??"idle"} runId={runId} snapshot={report?.snapshot} initial={proposal.method||proposal.problem||""} readOnly={readOnly}/>
  {loaded&&<details open><summary>Recent comparisons ({notes.length})</summary>
   {notes.map((n,i)=><article key={i}><h4>{n.title} · {n.verdict}</h4>
    <p>{n.saved_at} · {labels[n.field]} · {n.proposal[n.field]}</p>
    <blockquote>{n.passage.quote}</blockquote><p>{n.note}</p>
    {n.stale?<strong>Sources changed · historical only</strong>:<button type="button" onClick={()=>onEvidence(n.evidence_id,n.source_id)}>Open saved page {n.passage.page}</button>}
   </article>)}
  </details>}
  {error&&<p role="alert">{error}</p>}
  {report&&<>
   <p role="status">{report.status==='insufficient'?'No usable evidence to search.':report.status==='no_match'?'No matching terms in the available quotations.':`Showing ${report.papers.length} of ${report.total} matching papers.`} Novelty remains unverified.</p>
   <p className="research-meta">{report.searched} searched · {report.excluded.length} excluded · {report.partial.length} truncated or OCR · {report.duplicates} duplicates grouped</p>
   {outdated?<p role="status">Comparison saved. <button type="button" onClick={()=>void search()}>Refresh research gaps</button></p>:
    report.gaps&&<GapSummary report={report} onEvidence={onEvidence}/>}
   {!outdated&&<HypothesisDraft proposal={query} readOnly={readOnly} report={report} onEvidence={onEvidence}/> }
   {report.papers.map(p=><article key={p.source_id}>
    <h4>{p.title}</h4>
    {report.partial.includes(p.source_id)&&<p>Partial or OCR text. Check the original PDF.</p>}
    {dimensions.filter(k=>k in p.fields).map(k=>{
     const hit=p.fields[k];
     return <div key={k}><strong>{labels[k]}</strong>
      {hit?<blockquote className="research-evidence"><p>{hit.quote}</p>
       <footer>Matched {hit.matched_query} · Shared terms · {hit.terms.join(', ')} <button type="button" onClick={()=>onEvidence(hit.id,p.source_id)}>Inspect page {hit.page}</button></footer>
       {!readOnly&&<Annotation onSaved={()=>setOutdated(true)} runId={runId} data={{snapshot:report.snapshot,proposal:query,field:k,evidence_id:hit.id,source_id:p.source_id}}/>}
      </blockquote>:<p>No matching quotation</p>}
     </div>;
    })}
   </article>)}
  </>}
 </details>;
}

function Annotation({runId,data,onSaved}:{onSaved:()=>void;runId:string;data:Omit<ComparisonNote,'verdict'|'note'>}){
 const [verdict,setVerdict]=useState<ComparisonNote['verdict']>('uncertain');
 const [note,setNote]=useState('');
 const [message,setMessage]=useState('');
 const [saving,setSaving]=useState(false);
 async function save(){
  setSaving(true);setMessage('');
  try{
   await researchApi.saveNoveltyNote(runId,{...data,verdict,note:note.trim()});
   onSaved();setNote('');setMessage('Saved. Load comparison history to review.');
  }catch(e){setMessage(e instanceof Error?e.message:'Unable to save.');}
  finally{setSaving(false);}
 }
 return <details><summary>Annotate passage</summary>
  <fieldset disabled={saving}>
   <label>Assessment<select value={verdict} onChange={e=>setVerdict(e.target.value as ComparisonNote['verdict'])}>
    {['uncertain','overlap','difference','counterexample'].map(v=><option key={v}>{v}</option>)}
   </select></label>
   <label>Reason<textarea value={note} maxLength={2000} onChange={e=>{setNote(e.target.value);setMessage('');}}/></label>
   <button type="button" disabled={!note.trim()} onClick={()=>void save()}>Save comparison</button>
  </fieldset>
  {message&&<p role="status">{message}</p>}
 </details>;
}

const gapLabels={
 insufficient:'Insufficient evidence',no_match:'No local match',needs_review:'Awaiting assessment',
 uncertain:'Uncertain',overlap:'Reported overlap',hypothesis:'Difference to test',
 conflict:'Conflicting assessments',counterexample:'Reported counterexample'
};
function GapSummary({report,onEvidence}:{report:NoveltyReport;onEvidence:(id:string,source:string)=>void}){
 function download(){
  const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));
  const anchor=document.createElement('a');
  anchor.href=url;anchor.download='research-gaps.json';anchor.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
 }
 return <section aria-label="Research gaps">
  <h4>Research gaps and next steps</h4>
  <p className="research-meta">Based on the displayed local matches and saved assessments for this proposal. External metadata is excluded. A suggested difference still needs testing.</p>
  {dimensions.map(k=>{
   const gap=report.gaps?.[k];
   if(!gap)return null;
   return <article key={k}>
    <strong>{labels[k]} · {gapLabels[gap.status]}</strong>
    <p>{gap.proposed}</p><p>{gap.direction}</p>
    <small>{gap.matched} matching papers · {gap.references.length} saved assessments</small>
    {gap.references.map((ref,i)=>{
     const paper=report.papers.find(p=>p.source_id===ref.source_id);
     const hit=paper?.fields[k];
     if(!paper||!hit||hit.id!==ref.evidence_id)return null;
     return <div key={i}><p>{ref.verdict} · {ref.note}</p>
      <button type="button" onClick={()=>onEvidence(hit.id,paper.source_id)}>{paper.title} · p. {hit.page}</button></div>;
    })}
   </article>;
  })}
  <button type="button" onClick={download}>Download gap report (JSON)</button>
 </section>;
}
