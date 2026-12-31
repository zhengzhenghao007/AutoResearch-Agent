import {useState} from 'react';
import {researchApi} from '@/lib/research-api';
import type {EvidenceDiff,RetrievalAttempt,SelectionChange} from '@/types/retrieval-experiment';

const labels:Record<string,string>={
 corpus:'Evidence corpus',sources:'Source manifest',cases:'Questions or scoring criteria',
 config:'Experiment settings',code:'Code or requirements files',dependencies:'Installed dependencies',
 python:'Python version',platform:'Operating system or platform',other:'Other inputs',
 repeats:'Repeats',seconds:'Time limit',evidence_limit:'Evidence limit',template:'Template',
};
const pct=(n:number)=>(100*n).toFixed(1);

function MethodChange({method,change}:{method:string;change:SelectionChange}){
 const metrics=change.metrics?.filter(name=>name!=='lexical_facet_coverage');
 return <div>
   <strong>{method}</strong>
   {change.selection==='reordered' && <p>Evidence reordered</p>}
   {change.selection==='changed' && <p>Evidence selection · {change.added} added, {change.removed} removed</p>}
   {change.coverage && <p>Keyword coverage · {pct(change.coverage[0])}% → {pct(change.coverage[1])}%</p>}
   {!!metrics?.length && <p>Other changed metrics · {metrics.map(m=>m.replaceAll('_',' ')).join(', ')}</p>}
 </div>;
}

export default function ReplayDifferences({runId,attempt}:{runId:string;attempt:RetrievalAttempt}){
 const info=attempt.diagnostics;
 const dependencies=info?.dependencies;
 if(attempt.status==='inputs_changed') return <section>
   <h5>Inputs changed · Replay stopped before execution</h5>
   {!!info?.inputs?.length && <p>{info.inputs.map(k=>labels[k]??k).join(' · ')}</p>}
   {!!info?.settings?.length && <p>Changed settings · {info.settings.map(k=>labels[k]??k).join(', ')}</p>}
   {dependencies && <p>Dependencies · {dependencies.added} added, {dependencies.removed} removed, {dependencies.updated} version changes</p>}
   <p>Restore the original inputs to replay, or start a new comparison with the current inputs.</p>
 </section>;
 return <>
 <EvidenceChanges runId={runId} attempt={attempt.id}/>
 {info?.trials?.length ?
 <details open>
   <summary>Changed trials ({info.trials.length}) · Original → Replay</summary>
   {info.trials.map(t=><section key={t.case_id+':'+t.repeat}>
     <h5>{t.case_id} · Repeat {t.repeat}</h5>
     {t.presence && <p>Trial {t.presence}</p>}
     {t.status && <p>Agent status · {t.status.join(' → ')}</p>}
     {t.baseline && <MethodChange method="Baseline" change={t.baseline}/>}
     {t.executor && <MethodChange method="Agent" change={t.executor}/>}
     {t.delta && <p>Agent minus baseline · {pct(t.delta[0])} → {pct(t.delta[1])} pp</p>}
   </section>)}
 </details> : <p>Replay output differs. No saved per-trial summary is available.</p>}
 </>;
}

function EvidenceChanges({runId,attempt}:{runId:string;attempt:string}){
 const [report,setReport]=useState<EvidenceDiff|null>(null);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 async function inspect(){
   setBusy(true);
   setError('');
   try{setReport(await researchApi.evidenceDiff(runId,attempt));}
   catch(e){setError(String(e));}
   finally{setBusy(false);}
 }
 function download(data:EvidenceDiff){
   const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
   const link=document.createElement('a');
   link.href=url;
   link.download='evidence-diff-'+attempt+'.json';
   link.click();
   setTimeout(()=>URL.revokeObjectURL(url),1000);
 }
 return <section>
   <button type="button" disabled={busy} onClick={()=>report?setReport(null):inspect()}>
     {busy?'Checking snapshot…':report?'Hide evidence changes':'Inspect evidence changes'}
   </button>
   {error && <p role="alert">{error}</p>}
   {report && <>
     <button type="button" onClick={()=>download(report)}>Download evidence diff (JSON)</button>
     <p>Snapshot {report.corpus.slice(0,12)} · Original → Replay. The report includes quotations and surrounding text.</p>
     {!report.evidence.length && <p>Evidence selections and ranks are unchanged.</p>}
     {report.evidence.map((e,i)=><article key={i}>
       <h5>{report.cases.find(c=>c.id===e.case_id)?.question} · Repeat {e.repeat} · {e.method==='executor'?'Agent':'Baseline'}</h5>
       <p>{e.change} · Rank {e.before??'—'} → {e.after??'—'}</p>
       <p>{e.title} · Page {e.page}</p>
       <blockquote>{e.quote}</blockquote>
       <details><summary>Saved page context</summary>
         <p style={{whiteSpace:'pre-wrap'}}>{e.context}</p>
         <p>Source {e.source_id} · Evidence {e.id}</p>
       </details>
     </article>)}
   </>}
 </section>;
}
