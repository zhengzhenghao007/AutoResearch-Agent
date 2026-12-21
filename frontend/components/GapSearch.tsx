'use client';
import {useRef,useState} from 'react';
import {researchApi} from '@/lib/research-api';
import type {SearchBatch,SearchProvider} from '@/types/metadata-search';

const providers:Record<SearchProvider,string>={
 arxiv:'arXiv',crossref:'Crossref',openalex:'OpenAlex',semantic_scholar:'Semantic Scholar'
};
type Props={runId:string;taskId:string;snapshot:string;query:string;disabled:boolean};

export default function GapSearch({runId,taskId,snapshot,query,disabled}:Props){
 const [sources,setSources]=useState<SearchProvider[]>([]);
 const [approved,setApproved]=useState(false);
 const [batch,setBatch]=useState<SearchBatch|null>(null);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const lock=useRef(false);
 async function send(){
  if(disabled||!approved||!sources.length||lock.current)return;
  lock.current=true;setBusy(true);setApproved(false);setError('');setBatch(null);
  try{
   const result=await researchApi.supplement(runId,taskId,snapshot,query,sources);
   if(result.run_id!==runId||result.request.query!==query||
      [...result.request.sources].sort().join()!==[...sources].sort().join()){
    throw new Error('The response does not match this search.');
   }
   setBatch(result);
  }catch(e){setError(e instanceof Error?e.message:'Check saved searches before retrying.');}
  finally{setBusy(false);lock.current=false;}
 }
 const length=Array.from(query).length;
 return <li><strong>{query}</strong>
 {length<2||length>500?<p>Replan with a question of 2–500 characters to search externally.</p>:
 <fieldset disabled={disabled||busy} className="research-fieldset">
  <legend>Optional external search</legend>
  <p>Up to five results per database. Four database calls shared across this plan and its replans. Failed calls count.</p>
  <div className="task-actions">{(Object.keys(providers) as SearchProvider[]).map(source=>
   <label key={source}><input type="checkbox" checked={sources.includes(source)} onChange={e=>{
    setSources(e.target.checked?[...sources,source]:sources.filter(s=>s!==source));
    setApproved(false);setBatch(null);setError('');
   }}/>{providers[source]}</label>)}</div>
  <label><input type="checkbox" disabled={!sources.length} checked={approved} onChange={e=>setApproved(e.target.checked)}/>
   Send this query once to the selected databases and save results in this project</label>
  <button type="button" disabled={!approved||!sources.length} onClick={()=>void send()}>Search selected databases</button>
 </fieldset>}
 {busy&&<p role="status">Looking up metadata…</p>}
 {error&&<p role="alert">{error}</p>}
 {batch&&<div>
  {batch.sources.map(s=><p key={s.source}>{providers[s.source]} · {s.status} · {s.hits.length} results {s.error}</p>)}
  <p>{batch.groups.length} candidate groups · metadata only</p>
  <ol>{batch.groups.map(g=><li key={g.key}><span>{g.records[0].title}</span>
   <small> · {g.records.map(r=>providers[r.source]).join(', ')}</small></li>)}</ol>
  <p>In Library, open Search across literature databases → Load saved searches to inspect records and select available PDFs. Import and verify sources before replanning.</p>
 </div>}
 </li>;
}
