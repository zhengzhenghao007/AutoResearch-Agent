'use client';
import {useRef,useState} from 'react';
import {researchApi} from '@/lib/research-api';
import type {PriorWorkResult,SearchProvider} from '@/types/metadata-search';

const providers:Record<SearchProvider,string>={arxiv:'arXiv',crossref:'Crossref',openalex:'OpenAlex',semantic_scholar:'Semantic Scholar'};
const states={unknown:'Outcome unknown',empty:'No results',failed:'Failed',metadata_only:'Metadata only'};
type Props={runId:string;snapshot?:string;initial:string;readOnly:boolean};

export default function PriorWorkSearch({runId,snapshot,initial,readOnly}:Props){
 const [terms,setTerms]=useState(initial);
 const [sources,setSources]=useState<SearchProvider[]>([]);
 const [approved,setApproved]=useState(false);
 const [results,setResults]=useState<PriorWorkResult[]|null>(null);
 const [error,setError]=useState('');
 const [busy,setBusy]=useState(false);
 const lock=useRef(false);
 const valid=Boolean(snapshot&&!readOnly&&sources.length&&terms.trim().length>=2&&terms.length<=500);
 async function load(send:boolean){
  if(lock.current||(send&&(!approved||!valid||!snapshot)))return;
  lock.current=true;setBusy(true);setApproved(false);setError('');setResults(null);
  try{
   const items=send&&snapshot?[await researchApi.searchPriorWork(runId,snapshot,terms.trim(),sources)]:
    (await researchApi.priorWorkHistory(runId)).items;
   if(items.some(item=>item.batch.run_id!==runId))throw Error('Search belongs to another record.');
   setResults(items);
  }catch(e){setError(e instanceof Error?e.message:'Request failed. Check saved searches before retrying.');}
  finally{lock.current=false;setBusy(false);}
 }
 return <details className="quality-review"><summary>External prior-work search</summary>
  {!snapshot&&!readOnly&&<p>Search saved papers first to bind your query to the current sources.</p>}
  {snapshot&&!readOnly&&<fieldset disabled={busy}>
   {initial.trim()&&<button type="button" onClick={()=>{
     setTerms(initial.trim().slice(0,460)+' limitations failure cases');
     setApproved(false);setResults(null);setError('');
   }}>Suggest counterexample search</button>}
   <label>External search terms<input maxLength={500} value={terms} onChange={e=>{setTerms(e.target.value);setApproved(false);}}/></label>
   <div className="task-actions">{(Object.keys(providers) as SearchProvider[]).map(s=>
    <label key={s}><input type="checkbox" checked={sources.includes(s)} onChange={e=>{
     setSources(e.target.checked?[...sources,s]:sources.filter(x=>x!==s));setApproved(false);
    }}/>{providers[s]}</label>)}</div>
   <p>Up to five records per database. The project saves the search, including failed requests.</p>
   <label><input type="checkbox" disabled={!valid} checked={approved} onChange={e=>setApproved(e.target.checked)}/>Send only these terms to the selected databases once</label>
   <button type="button" disabled={!approved||!valid} onClick={()=>void load(true)}>Run external search</button>
  </fieldset>}
  <button type="button" disabled={busy} onClick={()=>void load(false)}>Load prior-work searches</button>
  {busy&&<p role="status">Loading results…</p>}
  {error&&<p role="alert">{error}</p>}
  {results?.length===0&&<p>No saved prior-work searches.</p>}
  {results?.map(({batch,outcomes,stale},i)=><details key={batch.id} open={i===0}>
   <summary>{batch.request.query} · {new Date(batch.created_at).toLocaleString()} · {batch.groups.length} candidate groups</summary>
   {stale&&<strong>Historical search · local sources changed</strong>}
   {batch.request.sources.map(s=>{
    const source=batch.sources.find(row=>row.source===s);
    return <p key={s}>{providers[s]} · {states[outcomes[s]??'unknown']} {source?.error}</p>;
   })}
   <p>Originality remains unverified. Check full texts before drawing conclusions.</p>
   {batch.groups.map(g=><article key={g.key}><h4>{g.records[0].title}</h4>
    {g.records.map((hit,n)=><p key={n}>{providers[hit.source]} · {hit.year??'Year unavailable'} · {hit.doi??'No DOI'} {' '}
     {/^https?:\/\//i.test(hit.url)&&<a href={hit.url} target="_blank" rel="noopener noreferrer">Open record</a>}</p>)}
   </article>)}
  </details>)}
 </details>;
}
