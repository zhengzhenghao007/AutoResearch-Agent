'use client';
import {useState} from 'react';

const metrics={coverage:'Review coverage',strict_support:'Strict support',recall_at_6:'Recall@6'};
const columns=['baseline','executor','paired_delta'] as const;
type Stat={mean:number|null;questions:number;observations:number};
type Report={rubric_version:number;snapshot_hash:string;summary:Record<keyof typeof metrics,Record<typeof columns[number],Stat>>};
const keys=Object.keys(metrics) as (keyof typeof metrics)[];
function validate(report:Report){
 if(report.rubric_version!==1||typeof report.snapshot_hash!=='string'||!/^[a-f0-9]{64}$/.test(report.snapshot_hash))return false;
 return keys.every(k=>columns.every(c=>{
  const {mean,questions,observations}=report.summary[k][c];
  if(!Number.isSafeInteger(questions)||!Number.isSafeInteger(observations)||observations<questions)return false;
  return mean===null?questions===0&&observations===0:
   questions>0&&Number.isFinite(mean)&&mean<=(1+1e-12)&&mean>=(c==='paired_delta'?-1:0);
 }));
}
function value(mean:number|null,delta:boolean){
 if(mean===null)return 'Unavailable';
 return (delta&&mean>0?'+':'')+(100*mean).toFixed(1)+(delta?' pp':'%');
}
export default function QualityReport(){
 const [report,setReport]=useState<Report|null>(null);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState(false);
 function load(file:File){
  setReport(null);setError(false);
  if(file.size>20*1024*1024){setError(true);return;}
  setBusy(true);
  const reader=new FileReader();
  reader.onload=()=>{
   try{
    const data=JSON.parse(String(reader.result));
    if(!validate(data))throw Error();
    setReport(data);
   }catch{setError(true);}
  };
  reader.onerror=()=>setError(true);
  reader.onloadend=()=>setBusy(false);
  reader.readAsText(file);
 }
 return <details className="quality-review"><summary>Evidence quality report</summary>
  <p className="research-meta">Open the JSON output of the P6 score command. This local report is independent of the current manuscript.</p>
  <label>Score JSON<input type="file" disabled={busy} accept=".json" onChange={e=>{
   const file=e.target.files?.[0];e.target.value='';if(file)load(file);
  }}/></label>
  {error&&<p role="alert">Invalid score report. Choose a P6 version 1 score JSON under 20 MB.</p>}
  {report&&<>
   <p>Imported snapshot · <code>{report.snapshot_hash}</code></p>
   <div style={{overflowX:'auto'}}><table className="quality-scores">
    <caption>Question-weighted means · valid questions / trials</caption>
    <thead><tr><th>Metric</th><th>Baseline</th><th>Executor</th><th>Paired change</th></tr></thead>
    <tbody>{keys.map(k=><tr key={k}><th scope="row">{metrics[k]}</th>{columns.map(c=>{
     const stat=report.summary[k][c];
     return <td key={c}><strong>{value(stat.mean,c==='paired_delta')}</strong>
      <small>{stat.questions} / {stat.observations}</small></td>;
    })}</tr>)}</tbody>
   </table></div>
   <p className="research-meta">Paired changes use matching trials in percentage points (pp). Strict support needs decided reviews, and its paired change requires full review coverage. Recall needs a gold evidence set. Unavailable means no eligible observations.</p>
  </>}
 </details>;
}
