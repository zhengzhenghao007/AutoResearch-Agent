'use client';
import {useState} from 'react';
import type {Dimension,Proposal,NoveltyReport} from '@/types/novelty';
import {researchApi} from '@/lib/research-api';

const labels:Record<Dimension,string>={problem:'Research problem',method:'Proposed method',dataset:'Dataset',metric:'Evaluation metric',conditions:'Application conditions'};
const dimensions=Object.keys(labels) as Dimension[];

export default function NoveltyReview({runId,onEvidence}:{runId:string;onEvidence:(id:string,source:string)=>void}){
 const [proposal,setProposal]=useState<Proposal>({});
 const [report,setReport]=useState<NoveltyReport|null>(null);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 async function search(){
  setReport(null);setError('');setBusy(true);
  try{
   const result=await researchApi.noveltyReview(runId,proposal);
   if(result.run_id!==runId)throw Error('Report belongs to another project.');
   setReport(result);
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
   <button type="button" disabled={!Object.values(proposal).some(v=>v.trim())} onClick={()=>void search()}>{busy?'Checking quotations…':'Search saved papers'}</button>
  </fieldset>
  {error&&<p role="alert">{error}</p>}
  {report&&<>
   <p role="status">{report.status==='insufficient'?'No usable evidence to search.':report.status==='no_match'?'No matching terms in the available quotations.':`Showing ${report.papers.length} of ${report.total} matching papers.`} Novelty remains unverified.</p>
   <p className="research-meta">{report.searched} searched · {report.excluded.length} excluded · {report.partial.length} truncated or OCR · {report.duplicates} duplicates grouped</p>
   {report.papers.map(p=><article key={p.source_id}>
    <h4>{p.title}</h4>
    {report.partial.includes(p.source_id)&&<p>Partial or OCR text. Check the original PDF.</p>}
    {dimensions.filter(k=>k in p.fields).map(k=>{
     const hit=p.fields[k];
     return <div key={k}><strong>{labels[k]}</strong>
      {hit?<blockquote className="research-evidence"><p>{hit.quote}</p>
       <footer>Shared terms · {hit.terms.join(', ')} <button type="button" onClick={()=>onEvidence(hit.id,p.source_id)}>Inspect page {hit.page}</button></footer>
      </blockquote>:<p>No matching quotation</p>}
     </div>;
    })}
   </article>)}
  </>}
 </details>;
}
