'use client';
import WorkspaceSettings from './WorkspaceSettings';
import MetadataSearch from './MetadataSearch';
import ResearchJobs from './ResearchJobs';
import ProjectHeader from './ProjectHeader';
import {projectName} from '@/lib/project-name';
import SemanticReview from './SemanticReview';
import ManuscriptDraft from './ManuscriptDraft';
import ManuscriptEditor from './ManuscriptEditor';
import RetrievalExperiments from './RetrievalExperiments';
import Experiments from './Experiments';
import CategoryRevisions from './CategoryRevisions';
import ClaimReview from './ClaimReview';
import ScreeningReport from './ScreeningReport';

import { useCallback, useEffect, useRef, useState } from 'react';
import { researchApi } from '@/lib/research-api';
import type { ResearchHistory, ResearchRun } from '@/types/research';
import { sourcePdf } from './EvidenceViewer';
import NoveltyReview from './NoveltyReview';
import QualityReport from './QualityReport';
import QualityReview from './QualityReview';
import ReadingDesk from './ReadingDesk';
import ResearchOverview from './ResearchOverview';
import ResearchTasks from './ResearchTasks';
import ResearchMaterials from './ResearchMaterials';
import ComparisonTable from './ComparisonTable';
import ResearchExports from './ResearchExports';
import SourceDuplicateClues from './SourceDuplicateClues';
import CandidateScreening from './CandidateScreening';
import SourceIdentities from './SourceIdentities';
import './research.css';
import './workbench.css';

const message = (error: unknown) => error instanceof Error ? error.message : 'The request failed. Check the record state before continuing.';
function urlStage(){const value=new URL(window.location.href).searchParams.get('stage');return value&&['library','reading','compare','materials','writing','tasks'].includes(value)?value:'library';}
function historyIndex():number|null {const index=window.history.state?.researchIndex;return Number.isSafeInteger(index)?index:null;}
function setUrl(id?: string,stage='library',replace=false) { const url=new URL(window.location.href); if(id) url.searchParams.set('run',id); else url.searchParams.delete('run'); if(id&&stage!=='library')url.searchParams.set('stage',stage);else url.searchParams.delete('stage'); url.hash=''; const index=(historyIndex()??0)+(replace?0:1);window.history[replace?'replaceState':'pushState']({...window.history.state,researchIndex:index},'',url);return index; }

export default function EvidenceWorkspace({jobsEnabled=false,readOnly=false,onLeaveBlockedChange}:{jobsEnabled?:boolean;readOnly?:boolean;onLeaveBlockedChange?:(value:boolean)=>void}) {
  const [jobsOpen,setJobsOpen]=useState(false);
  const [projectQuery,setProjectQuery]=useState('');
  const [stage,setStage]=useState('library');
  const [initialized,setInitialized]=useState(false);
  const stageRef=useRef('library');
  const activeHistoryIndex=useRef<number|null>(null);
  const currentUrlRun=useRef<string|null>(null);
  function navigateStage(value:string){stageRef.current=value;setStage(value);if(value==='writing')setWritingVisited(true);if(value==='tasks')setTasksOpen(true);const id=run?.id??currentUrlRun.current;if(id)activeHistoryIndex.current=setUrl(id,value);}
  const [focusEvidence,setFocusEvidence]=useState('');
  const [tasksOpen,setTasksOpen]=useState(false);
  const projectLock=useRef(false);
  const [projectDirty,setProjectDirty]=useState(false);
  const projectDirtyChange=useCallback((value:boolean)=>{projectLock.current=value;setProjectDirty(value);},[]);
  const [compareIds,setCompareIds]=useState<string[]>([]);
  const [focusSource,setFocusSource]=useState('');
  const [readingVisit,setReadingVisit]=useState(0);
  const [writingVisited,setWritingVisited]=useState(false);
  const [historyOpen,setHistoryOpen]=useState(false);
  function showEvidence(id:string,sourceId=''){setFocusEvidence(id);setFocusSource(sourceId);setReadingVisit(n=>n+1);navigateStage('reading');}
  const [run,setRun]=useState<ResearchRun|null>(null);
  const [revision,setRevision]=useState(0);
  const [screeningPending,setScreeningPending]=useState(false);
  const [manuscriptPending,setManuscriptPending]=useState(false);
  const manuscriptLock=useRef(false);
  const manuscriptBusy=useCallback((value:boolean)=>{manuscriptLock.current=value;setManuscriptPending(value);},[]);
  const materialsLock=useRef(false);
  const [materialsDirty,setMaterialsDirty]=useState(false);
  const materialDirtyChange=useCallback((value:boolean)=>{materialsLock.current=value;setMaterialsDirty(value);},[]);
  const [topic,setTopic]=useState(''); const [selection,setSelection]=useState<string[]>([]);
  const [file,setFile]=useState<File|null>(null); const fileInput=useRef<HTMLInputElement>(null);
  const [pending,setPending]=useState(''); const [loading,setLoading]=useState(false); const [error,setError]=useState('');
  const [history,setHistory]=useState<ResearchHistory|null>(null); const [page,setPage]=useState(1); const [historyBusy,setHistoryBusy]=useState(false); const [historyError,setHistoryError]=useState('');
  const generation=useRef(0); const historyGeneration=useRef(0); const mutation=useRef(false);
  const accept=useCallback((value: ResearchRun)=>{setRun(value);setRevision(current=>current+1);setSelection(value.selected_ids);setFile(null);if(fileInput.current)fileInput.current.value='';},[setRun,setRevision,setSelection,setFile]);
  const refreshHistory=useCallback(async (target: number)=>{
    const ticket=++historyGeneration.current;setHistoryBusy(true);setHistoryError('');
    try { const result=await researchApi.list(target);if(ticket===historyGeneration.current){setHistory(result);setPage(target);} }
    catch(error){if(ticket===historyGeneration.current)setHistoryError(message(error));}
    finally{if(ticket===historyGeneration.current)setHistoryBusy(false);}
  },[]);
  const open=useCallback(async(id: string|null)=>{
    setInitialized(true);const nextStage=id?urlStage():'library';stageRef.current=nextStage;
    activeHistoryIndex.current=historyIndex();
    currentUrlRun.current=id;setStage(nextStage);setFocusEvidence('');setWritingVisited(nextStage==='writing');setTasksOpen(nextStage==='tasks');
    const ticket=++generation.current;setError('');setRun(null);setSelection([]);setTopic('');setFile(null);if(fileInput.current)fileInput.current.value='';setLoading(Boolean(id));
    if(!id)return;
    if(!/^[a-f0-9]{32}$/.test(id)){setError('Invalid research record ID in the URL. Choose a record from history.');setLoading(false);return;}
    try {const value=await researchApi.get(id);if(ticket===generation.current)accept(value);}
    catch(error){if(ticket===generation.current)setError(message(error));}
    finally{if(ticket===generation.current)setLoading(false);}
  },[accept]);
  const invalidate=useCallback(()=>{generation.current++;historyGeneration.current++;},[]);
  useEffect(()=>{
    let active=true;
    const restore=()=>{
      const id=new URL(window.location.href).searchParams.get('run');
      if(id!==currentUrlRun.current){
        // A browser Back action bypasses disabled in-app record buttons.
        if(manuscriptLock.current||materialsLock.current||projectLock.current){
          const targetIndex=historyIndex();
          if(targetIndex!==null&&activeHistoryIndex.current!==null&&targetIndex!==activeHistoryIndex.current)window.history.go(activeHistoryIndex.current-targetIndex);
          else activeHistoryIndex.current=setUrl(currentUrlRun.current??undefined,stageRef.current);
          setError('Save or discard project, manuscript or material changes before leaving this record.');return;
        }
        void open(id);
      }else{activeHistoryIndex.current=historyIndex();setInitialized(true);const nextStage=id?urlStage():'library';stageRef.current=nextStage;setStage(nextStage);if(nextStage==='writing')setWritingVisited(true);if(nextStage==='tasks')setTasksOpen(true);}
    };
    queueMicrotask(()=>{if(active){if(historyIndex()===null)window.history.replaceState({...window.history.state,researchIndex:0},'',window.location.href);void open(new URL(window.location.href).searchParams.get('run'));void refreshHistory(1);}});
    window.addEventListener('popstate',restore);
    return()=>{active=false;invalidate();window.removeEventListener('popstate',restore);};
  },[open,refreshHistory,invalidate]);
  async function mutate(label: string,operation:()=>Promise<ResearchRun>) {
    if(materialsLock.current){setError('Save or discard your material draft in Data & figures before replacing record data.');return;}
    if(readOnly||manuscriptLock.current||mutation.current||loading)return;
    mutation.current=true;const ticket=++generation.current;setPending(label);setError('');
    try {const value=await operation();if(ticket===generation.current){accept(value);activeHistoryIndex.current=setUrl(value.id,stageRef.current);currentUrlRun.current=value.id;}void refreshHistory(page);}
    catch(error){if(ticket===generation.current)setError(message(error));}
    finally{mutation.current=false;setPending('');}
  }
  async function queueSearch() {
    if(readOnly||mutation.current||loading||!topic.trim())return;
    mutation.current=true;setPending('Submitting literature search…');setError('');
    try {await researchApi.submitJob({kind:'search',topic:topic.trim(),...(run?{run_id:run.id}:{})});setJobsOpen(true);}
    catch(error){setError(message(error));}
    finally{mutation.current=false;setPending('');}
  }
  async function recordAnnotation(operation: (id: string)=>Promise<ResearchRun>): Promise<boolean> {
    if(readOnly||manuscriptLock.current||mutation.current||loading||!run)return false;
    mutation.current=true;setScreeningPending(true);
    const ticket=++generation.current;
    const runId=run.id;
    // Serialize snapshot writes, but preserve unsaved topic, file and analysis selection.
    try {
      const value=await operation(runId);
      if(ticket!==generation.current)return false;
      if(value.id!==runId)throw new Error('The response belongs to another record. Reopen this record to check its state.');
      setRun(value);setRevision(current=>current+1);void refreshHistory(page);
      return true;
    } finally {mutation.current=false;setScreeningPending(false);}
  }
  const runBusy=Boolean(pending)||loading||screeningPending;
  const busy=runBusy||manuscriptPending;
  const leaveBlocked=busy||materialsDirty||projectDirty;
  useEffect(()=>{if(!projectDirty)return;const warn=(event:BeforeUnloadEvent)=>{event.preventDefault();event.returnValue='';};window.addEventListener('beforeunload',warn);return()=>window.removeEventListener('beforeunload',warn);},[projectDirty]);
  useEffect(()=>{onLeaveBlockedChange?.(leaveBlocked);return()=>onLeaveBlockedChange?.(false);},[leaveBlocked,onLeaveBlockedChange]);
  return <section className={`research-workspace workbench ${run?'has-project':'new-project'}`} aria-labelledby="research-title">
    <header className="research-header workbench-topbar"><h1 id="research-title">AutoResearch<span>Research workspace</span></h1>
      <label className="project-search"><span className="sr-only">Search projects on this page</span><input type="search" value={projectQuery} placeholder="Search projects…" onChange={event=>{setProjectQuery(event.target.value);setHistoryOpen(true);}}/></label>
      <WorkspaceSettings key={run?.id??'new'} runId={run?.id} onTasks={()=>navigateStage('tasks')}/>
    </header>
    <div className="research-layout"><aside className="research-history" aria-label="Research history">
      <button className="new-research" disabled={leaveBlocked} onClick={()=>{setUrl();void open(null);}}>New record</button>
      <button className="workbench-home" onClick={()=>navigateStage('library')}>Workbench</button>
      <nav className="workflow-nav" aria-label="Research workflow">{[['library','Library'],['reading','Reading & evidence'],['compare','Compare'],['materials','Data & figures'],['writing','Writing']].map(([id,label])=><button key={id} aria-current={stage===id?'page':undefined} aria-controls={`stage-${id}`} disabled={id!=='library'&&!run} onClick={()=>navigateStage(id)}>{label}</button>)}</nav>
      <button className="execution-entry" disabled={!run} aria-current={stage==='tasks'?'page':undefined} onClick={()=>navigateStage('tasks')}>Research assistant</button>
      <div className="research-row project-list-heading"><h2>My projects</h2><button className="history-toggle" aria-expanded={historyOpen} aria-controls="history-content" onClick={()=>setHistoryOpen(value=>!value)}>{historyOpen?'Hide records':'Show records'}</button><button className="history-refresh" disabled={historyBusy} onClick={()=>void refreshHistory(page)}>Refresh history</button></div>
      <div id="history-content" className="history-content" data-expanded={historyOpen}>
      {historyBusy && <p role="status">Loading history…</p>}{historyError && <p role="alert">{historyError}</p>}
      {history && history.items.length===0 && <p className="research-meta">No saved records on this page.</p>}
      {projectQuery&&<p className="research-meta">Filtering projects on page {page}.</p>}
      {projectQuery&&history&&!history.items.some(item=>(item.project_name||projectName(item)).toLowerCase().includes(projectQuery.toLowerCase()))&&<p className="research-meta">No matching projects on this page.</p>}
      <ul>{history?.items.filter(item=>(item.project_name||projectName(item)).toLowerCase().includes(projectQuery.toLowerCase())).map(item=><li key={item.id}><button disabled={leaveBlocked} aria-current={run?.id===item.id?'page':undefined} onClick={()=>{setUrl(item.id);void open(item.id);}}><strong>{item.project_name||projectName(item)}</strong><span>{item.paper_count} papers / {item.candidate_count} candidates</span><span>{item.source_support_passed?'Extracts matched to text':'Source checks pending'}</span></button></li>)}</ul>
      <nav aria-label="History pages" className="research-row"><button aria-label="Previous history page" disabled={historyBusy||page<=1} onClick={()=>void refreshHistory(page-1)}>Previous</button><span>Page {page}{history ? ` of ${Math.max(1,Math.ceil(history.total/history.page_size))}`:''}</span><button aria-label="Next history page" disabled={historyBusy||!history||page*history.page_size>=history.total} onClick={()=>void refreshHistory(page+1)}>Next</button></nav>
      </div>
    </aside><div className="research-main">

      {error&&<p role="alert" className="research-error">{error}</p>}
      {initialized&&!loading&&<ProjectHeader key={`${run?.id??'new'}:${run?.project_name??''}:${run?.research_goal??''}`} run={run} disabled={busy||readOnly} onDirtyChange={projectDirtyChange} onSave={async(name,goal)=>{
        if(run)return recordAnnotation(id=>researchApi.updateProject(id,{project_name:name,research_goal:goal,expected_project_name:run.project_name??null,expected_research_goal:run.research_goal??''}));
        if(readOnly||mutation.current)return false;
        mutation.current=true;setPending('Creating research space…');
        try{const value=await researchApi.create('',name,goal);accept(value);currentUrlRun.current=value.id;activeHistoryIndex.current=setUrl(value.id,stageRef.current);void refreshHistory(1);return true;}finally{mutation.current=false;setPending('');}
      }}/>}

      <div id="stage-library" hidden={stage!=='library'}>
      {run&&<details className="project-overview"><summary>Project overview and source checks</summary><ResearchOverview run={run} onStage={navigateStage} onSource={id=>showEvidence('',id)}/></details>}

      <div className="stage-intro"><h3>{run?'Grow your research library':'What would you like to research?'}</h3><p>{run?'Find literature, add a paper, or continue with your sources.':'Start with a question or a paper. Build your understanding from the evidence.'}</p></div>

      <fieldset disabled={readOnly} style={{border:0,padding:0,minWidth:0}}><form className="research-search" onSubmit={event=>{event.preventDefault();if(topic.trim()){if(jobsEnabled)void queueSearch();else void mutate('Finding papers…',()=>researchApi.search(topic.trim(),run?.id));}}}><label htmlFor="research-topic">Research topic</label><div className="research-row"><textarea rows={3} id="research-topic" maxLength={2000} value={topic} disabled={busy} onChange={e=>setTopic(e.target.value)} placeholder="Ask a research question, explore a topic, or find a paper…"/><button className="research-primary" disabled={busy||!topic.trim()}>Find papers</button><button type="button" disabled={busy||Boolean(run)} onClick={()=>void mutate('Creating offline record…',()=>researchApi.create())}>Create offline record</button></div><p className="research-meta">Search adds candidates to this project. Choose papers before analysis; a research goal is optional.</p></form>
      <form className="research-upload" onSubmit={event=>{event.preventDefault();if(file)void mutate('Adding PDF… Scanned pages use local OCR and may take several minutes. Please keep this page open.',()=>researchApi.upload(file,run?.id));}}><label htmlFor="research-pdf">PDF file</label><div className="research-row"><input ref={fileInput} id="research-pdf" type="file" accept=".pdf,application/pdf" disabled={busy} onChange={event=>setFile(event.target.files?.[0]??null)}/><button disabled={busy||!file}>Add PDF</button></div><p className="research-meta">{run?'Adds evidence to the current record. Use New record to start separately.':'Creates a record from a text or scanned PDF. Local OCR supports up to 20 image-only pages per upload.'}</p></form>
      </fieldset>{pending && <p role="status" className="research-notice">{pending} Keep this page open while the request completes.</p>}{loading && <p role="status">Opening research record…</p>}
      {jobsEnabled&&<details className="job-progress" open={jobsOpen} onToggle={event=>setJobsOpen(event.currentTarget.open)}><summary>Search and analysis progress</summary><ResearchJobs topic={topic} runId={run?.id} selectedIds={selection} blocked={leaveBlocked} readOnly={readOnly} onOpen={id=>{setUrl(id);void open(id);void refreshHistory(page);}}/></details>}
      {!run&&!loading&&!error&&<div className="research-shortcuts" aria-label="Research shortcuts"><button onClick={()=>document.getElementById('research-topic')?.focus()}>Find literature</button><button onClick={()=>fileInput.current?.click()}>Upload a paper</button></div>}
      {run && <>
        <MetadataSearch key={run.id} runId={run.id} disabled={readOnly||busy} onImport={id=>void mutate('Importing acquired PDF…',()=>researchApi.importAcquired(run.id,id))}/>
        {run.plan.length>0 && <details className="research-plan"><summary>Research plan</summary><ol>{run.plan.map((step,i)=><li key={i}>{step}</li>)}</ol></details>}
        <section aria-label="Candidate papers" hidden={run.candidates.length===0&&run.papers.length>0}><div className="research-row"><h3>Candidate papers</h3><span className="research-meta">{selection.length} selected</span></div>
          {run.candidates.length===0 ? <p className="research-empty">No candidate papers found. Try another topic or add a PDF.</p> : <ul className="research-candidates">{run.candidates.map(candidate=><li key={candidate.id}><label><input type="checkbox" aria-label={`Select ${candidate.title}`} disabled={busy} checked={selection.includes(candidate.id)} onChange={event=>setSelection(current=>event.target.checked?[...current,candidate.id]:current.filter(id=>id!==candidate.id))}/><strong>{candidate.title}</strong></label><p className="research-meta">{candidate.authors.join(', ')}</p>{candidate.summary && <p>{candidate.summary}</p>}{sourcePdf(candidate.pdf_url) && <a href={sourcePdf(candidate.pdf_url)!} target="_blank" rel="noopener noreferrer">Source PDF</a>}{<details className="candidate-review"><summary>Screening decision</summary><CandidateScreening key={`${run.id}:${candidate.id}`} candidate={candidate} events={(run.candidate_decisions??[]).filter(event=>event.candidate_id===candidate.id)} disabled={busy||readOnly} onRecord={(decision,reason)=>recordAnnotation(id=>researchApi.candidateDecision(id,{candidate_id:candidate.id,decision,reason}))}/></details>}</li>)}</ul>}
          {!jobsEnabled&&<button className="research-primary" disabled={busy||readOnly||selection.length===0} onClick={()=>void mutate('Analyzing selected papers…',()=>researchApi.analyze(run.id,selection))}>Analyze selected papers</button>}
        </section>
        {run.papers.length>0&&<section className="library-sources" aria-label="Imported papers"><h3>In this record</h3>{run.papers.map(p=><article key={p.document.source.id}><div><h4>{p.document.source.title}</h4><p className="research-meta">{p.document.pages.length}/{p.document.total_pages} pages · {p.evidence.length} quotations</p>{!!p.document.ocr_pages?.length&&<p className="research-notice">{p.document.ocr_pages.length} page(s) recognized with local OCR</p>}</div><button onClick={()=>showEvidence(p.evidence[0]?.id??'',p.document.source.id)}>Read paper</button></article>)}</section>}
        <details className="research-advanced"><summary>Library tools: references, duplicates and screening</summary>{!busy&&<><ResearchExports runId={run.id} revision={revision}/><SourceDuplicateClues runId={run.id} revision={revision}/><ScreeningReport runId={run.id} revision={revision}/></>}<fieldset disabled={readOnly} className="research-fieldset"><SourceIdentities key={run.id} run={run} revision={revision} busy={busy} onRecord={request=>recordAnnotation(id=>researchApi.sourceIdentity(id,request))}/></fieldset></details>
      </>}
      </div>
      {run&&<>
       <div id="stage-tasks" hidden={stage!=='tasks'}><h2>Research execution</h2><p className="research-meta">{run.research_goal||projectName(run)}</p>{tasksOpen&&<ResearchTasks key={`${run.id}:${run.research_goal??''}`} runId={run.id} topic={run.research_goal??''} papers={run.papers} readOnly={readOnly} onEvidence={id=>showEvidence(id)}/>}</div>
       <div id="stage-reading" hidden={stage!=='reading'}><QualityReport key={`scores:${run.id}`}/><QualityReview key={run.id} papers={run.papers}/><ReadingDesk key={`${run.id}:${readingVisit}`} run={run} focusEvidence={focusEvidence} focusSource={focusSource} onFocus={setFocusEvidence} readOnly={readOnly} onDirection={text=>{void recordAnnotation(id=>researchApi.updateProject(id,{project_name:projectName(run),research_goal:text,expected_project_name:run.project_name??null,expected_research_goal:run.research_goal??''})).catch(error=>setError(message(error)));}}/>
        <details className="research-advanced"><summary>Advanced review: source checks and claim categories</summary><p>{run.review.scope}</p>{run.review.issues.map((issue,i)=><p key={i}>{issue}</p>)}{!busy&&<ClaimReview runId={run.id} revision={revision}/>}<fieldset disabled={readOnly} className="research-fieldset"><SemanticReview key={`semantic:${run.id}`} run={run} revision={revision} blocked={busy}/><CategoryRevisions key={`categories:${run.id}`} run={run} busy={busy} onSave={(claim,category,reason)=>recordAnnotation(id=>researchApi.reviseCategory(id,claim,category,reason))}/></fieldset></details>
       </div>
       <div id="stage-compare" hidden={stage!=='compare'}><NoveltyReview readOnly={readOnly} key={`${run.id}:${revision}`} runId={run.id} onEvidence={showEvidence}/><ComparisonTable readOnly={readOnly} run={run} onEvidence={showEvidence} selectedIds={compareIds} onSelection={setCompareIds}/></div>
       <div id="stage-materials" hidden={stage!=='materials'}><h3>Data, figures and research records</h3><p className="research-meta">Keep original observations, saved tables, reproducible charts and experiment notes together in this research record.</p><RetrievalExperiments key={run.id} runId={run.id} readOnly={readOnly}/><details className="research-advanced" open={!(run.experiments?.length)}><summary>Import experiment data and inspect statistics</summary><fieldset disabled={readOnly} className="research-fieldset"><Experiments key={`experiments:${run.id}`} run={run} revision={revision} busy={busy} onImport={(file,format,metadata)=>recordAnnotation(id=>researchApi.importExperiment(id,file,format,metadata))}/></fieldset></details><ResearchMaterials key={`materials:${run.id}`} run={run} busy={busy} readOnly={readOnly} onDirtyChange={materialDirtyChange} onSave={request=>recordAnnotation(id=>researchApi.saveWorkspaceItem(id,request))}/></div>
       <div id="stage-writing" hidden={stage!=='writing'}><h3>Write with your sources open</h3><p className="research-meta">Keep references beside your manuscript. Insert source quotations, statistics and saved figures or tables into a chapter, then save a revision.</p><details className="research-advanced"><summary>Preview source material before starting</summary>{!busy&&<ManuscriptDraft runId={run.id} revision={revision}/>}</details>{writingVisited&&<ManuscriptEditor runId={run.id} run={run} readOnly={readOnly} revision={revision} blocked={runBusy} onBusyChange={manuscriptBusy}/>}</div>
      </>}

    </div></div>
  </section>;
}
