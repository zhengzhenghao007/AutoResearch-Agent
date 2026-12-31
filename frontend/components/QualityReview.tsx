'use client';
import {useState} from 'react';
import type {PaperEvidence} from '@/types/research';

const verdicts=['support','partial','contradiction','unrelated','unclear'];
type Item={uid:string;question:string;subquestions:string[];source_id:string;page:number;quote:string;
 reviewer:string|null;reason:string|null;verdict:string|null};
type Packet={rubric_version:number;corpus_sha256:string;snapshot_hash:string;items:Item[]};
const hash=(s:unknown)=>typeof s==='string'&&/^[a-f0-9]{64}$/.test(s);
function valid(p:Packet){
 return p.rubric_version===1&&hash(p.snapshot_hash)&&hash(p.corpus_sha256)&&Array.isArray(p.items)&&
 p.items.length>0&&new Set(p.items.map(i=>i.uid)).size===p.items.length&&p.items.every(i=>
 hash(i.uid)&&[i.question,i.source_id,i.quote].every(v=>typeof v==='string'&&v.trim())&&
 Array.isArray(i.subquestions)&&i.subquestions.every(q=>typeof q==='string')&&Number.isInteger(i.page)&&i.page>0&&
 [i.reason,i.reviewer].every(v=>v===null||typeof v==='string')&&(i.verdict===null||verdicts.includes(i.verdict)));
}
const complete=(i:Item)=>Boolean(i.verdict&&i.reason?.trim()&&i.reviewer?.trim());
const normalize=(s:string)=>s.replace(/\s+/g,' ').trim();

export default function QualityReview({papers}:{papers:PaperEvidence[]}){
 const [packet,setPacket]=useState<Packet|null>(null);
 const [index,setIndex]=useState(0);
 const [pair,setPair]=useState<string|null>(null);
 const [disputes,setDisputes]=useState<string[]|null>(null);
 const [error,setError]=useState('');
 const [busy,setBusy]=useState(false);
 const [dirty,setDirty]=useState(false);
 const items=packet?.items??[];
 const queue=disputes?items.filter(i=>disputes.includes(i.uid)):items;
 const item=queue[index];
 const paper=papers.find(p=>p.document.source.id===item?.source_id);
 const page=paper?.document.pages.find(p=>p.number===item?.page);
 const reviewed=queue.filter(complete).length;
 const invalid=items.some(i=>i.verdict&&!complete(i));
 async function read(file:File,audit=false){
  if(!audit&&dirty&&!window.confirm('Replace unexported reviews?'))return;
  setBusy(true);
  try{
   if(file.size>20*1024*1024)throw Error();
   const text=await new Promise<string>((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(String(reader.result));
    reader.onerror=()=>reject(reader.error);
    reader.readAsText(file);
   });
   const data=JSON.parse(text);
   if(audit){
    const rows:{uid:string;status:string}[]=data.audit;
    if(!Array.isArray(rows)||rows.length!==items.length||rows.some((r,i)=>r.uid!==items[i].uid||
      !['disputed','agreed','pending','resolved'].includes(r.status)))throw Error();
    if(data.review_pair!==undefined && (!hash(data.review_pair)||data.snapshot_hash!==packet?.snapshot_hash))throw Error();
    setPair(data.review_pair??null);
    setDisputes(rows.filter(r=>r.status==='disputed').map(r=>r.uid));
   }else{
    if(!valid(data))throw Error();
    setPair(null);setPacket(data);setDirty(false);setDisputes(null);
   }
   setIndex(0);setError('');
  }catch{setError('Invalid or mismatched JSON. Use a P6 packet or matching audit under 20 MB.');}
  finally{setBusy(false);}
 }
 function edit(change:Partial<Item>){
  if(!packet)return;
  setPacket({...packet,items:items.map(i=>i.uid===item.uid?{...i,...change}:i)});
  setDirty(true);
 }
 function download(){
  const url=URL.createObjectURL(new Blob([JSON.stringify(pair?{...packet,review_pair:pair}:packet,null,2)],{type:'application/json'}));
  const a=document.createElement('a');a.href=url;a.download=disputes?'decision.json':'review.json';a.click();
  setTimeout(()=>URL.revokeObjectURL?.(url),1000);setDirty(false);
 }
 return <details className="quality-review"><summary>Blind evidence review</summary>
 <p className="research-meta">Open a P6 blind packet. Files stay in this tab. Export before leaving the project or refreshing.</p>
 <fieldset disabled={busy}>
 <label>Review packet<input type="file" accept=".json" onChange={e=>{
  const f=e.target.files?.[0];e.target.value='';if(f)void read(f);
 }}/></label>
 {error&&<p role="alert">{error}</p>}
 {packet&&<>
 {!items.some(i=>i.verdict)&&<label>Dispute audit (optional, use a blank packet)<input type="file" accept=".json" onChange={e=>{
  const f=e.target.files?.[0];e.target.value='';if(f)void read(f,true);
 }}/></label>}
 <p role="status">{reviewed} of {queue.length} reviewed · {disputes?'Disputes':'All quotations'}</p>
 {item?<><progress value={reviewed} max={queue.length}/>
 <div className="quality-nav"><button type="button" disabled={!index} onClick={()=>setIndex(index-1)}>Previous</button>
 <span>{index+1} / {queue.length}</span>
 <button type="button" disabled={index+1>=queue.length} onClick={()=>setIndex(index+1)}>Next</button>
 <button type="button" disabled={reviewed===queue.length} onClick={()=>{
  const n=queue.findIndex((i,j)=>j>index&&!complete(i));setIndex(n<0?queue.findIndex(i=>!complete(i)):n);
 }}>Next pending</button></div>
 <h4>{item.question}</h4>
 {item.subquestions.map((q,i)=><p key={i}>{q}</p>)}
 <blockquote className="research-evidence">{item.quote}<footer>{paper?.document.source.title??item.source_id} · p. {item.page}</footer></blockquote>
 {page&&normalize(page.text).includes(normalize(item.quote))?
 <details><summary>Check source page</summary><p>{page.text}</p></details>:
 <p>Source page unavailable or quotation mismatch. Check the original before judging.</p>}
 <label>Reviewer<input value={item.reviewer??''} onChange={e=>edit({reviewer:e.target.value||null})}/></label>
 <label>Verdict<select value={item.verdict??''} onChange={e=>edit({verdict:e.target.value||null})}>
 <option value="">Pending</option>{verdicts.map(v=><option key={v}>{v}</option>)}</select></label>
 <label>Reason<textarea value={item.reason??''} onChange={e=>edit({reason:e.target.value||null})}/></label>
 {invalid&&<p>Every verdict needs a reviewer and reason. Check pending items.</p>}
 <button type="button" disabled={invalid} onClick={download}>Export review</button>
 {dirty&&<span> · Unexported changes</span>}</>:<p>No disputes to adjudicate.</p>}
 </>}
 </fieldset></details>;
}
