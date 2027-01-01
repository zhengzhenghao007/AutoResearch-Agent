import {beforeEach,expect,test,vi} from 'vitest';
import {act,render,screen,waitFor} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ResearchTasks from '@/components/ResearchTasks';
import {researchApi} from '@/lib/research-api';
import type {ResearchTask} from '@/types/research-tasks';
vi.mock('@/lib/research-api',()=>({researchApi:{lessons:vi.fn(),saveLesson:vi.fn(),withdrawLesson:vi.fn(),researchTasks:vi.fn(),taskDecision:vi.fn(),previewReplan:vi.fn(),applyReplan:vi.fn(),createResearchTask:vi.fn(),researchTask:vi.fn(),nextResearchTask:vi.fn(),cancelResearchTask:vi.fn(),increaseResearchTaskBudget:vi.fn(),researchTaskReport:vi.fn()}}));
const task:ResearchTask={id:'a'.repeat(32),run_id:'b'.repeat(32),question:'How do missing inputs affect coverage?',source_sha256:'hash',created_at:'2026-10-28',updated_at:'2026-10-28',status:'ready',stop_reason:null,budget:{max_steps:20,max_seconds:60,max_evidence:30},usage:{steps:0,seconds:0,evidence:0,input_tokens:0,output_tokens:0,cost_usd:0},subquestions:[{id:'q1',question:'What fails with missing inputs?',requirements:['Find source quotations']}],steps:[{id:'s1',question_id:'q1',title:'Inspect source evidence',tool:'retrieve',depends_on:[],status:'pending',attempts:0,input_sha256:'hash',result:null}],events:[]};
beforeEach(()=>{vi.resetAllMocks();vi.mocked(researchApi.researchTasks).mockResolvedValue({items:[task]});vi.mocked(researchApi.researchTask).mockResolvedValue(task);});

test('read-only readers can download working notes in both formats',async()=>{
 const clicks:string[]=[];
 const click=vi.spyOn(HTMLAnchorElement.prototype,'click').mockImplementation(function(this:HTMLAnchorElement){clicks.push(this.download);});
 vi.stubGlobal('URL',Object.assign(URL,{createObjectURL:vi.fn(()=> 'blob:report'),revokeObjectURL:vi.fn()}));
 vi.mocked(researchApi.researchTaskReport).mockResolvedValue(new Blob(['working notes']));
 render(<ResearchTasks runId={task.run_id} topic={task.question} readOnly/>);
 await userEvent.click(await screen.findByRole('button',{name:'Download task report (Markdown)'}));
 await screen.findByRole('status');
 await userEvent.click(screen.getByRole('button',{name:'Download task report (JSON)'}));
 await waitFor(()=>expect(clicks).toEqual([`research-task-${task.id}.md`,`research-task-${task.id}.json`]));
 expect(screen.getByRole('status')).toHaveTextContent('Working notes downloaded');
 click.mockRestore();
});

test('export errors permit retry without changing execution state',async()=>{
 vi.mocked(researchApi.researchTaskReport).mockRejectedValue(new Error('Export unavailable'));
 render(<ResearchTasks runId={task.run_id} topic={task.question}/>);
 await userEvent.click(await screen.findByRole('button',{name:'Download task report (JSON)'}));
 expect(await screen.findByRole('alert')).toHaveTextContent('Export unavailable');
 expect(screen.getByRole('button',{name:'Run next step'})).toBeEnabled();
 expect(screen.getByRole('button',{name:'Download task report (JSON)'})).toBeEnabled();
});

test('export arriving after a record switch does not download',async()=>{
 let resolve!:(value:Blob)=>void;
 vi.mocked(researchApi.researchTaskReport).mockReturnValue(new Promise(r=>{resolve=r;}));
 const click=vi.spyOn(HTMLAnchorElement.prototype,'click').mockImplementation(()=>{});
 const view=render(<ResearchTasks runId={task.run_id} topic={task.question}/>);
 await userEvent.click(await screen.findByRole('button',{name:'Download task report (JSON)'}));
 vi.mocked(researchApi.researchTasks).mockResolvedValue({items:[]});
 view.rerender(<ResearchTasks runId={'c'.repeat(32)} topic="New record"/>);
 await screen.findByText('No research tasks yet.');
 await act(async()=>resolve(new Blob(['old report'])));
 expect(click).not.toHaveBeenCalled();
 click.mockRestore();
});
test('loads durable plans without automatically executing and respects read-only mode',async()=>{
 render(<ResearchTasks runId={task.run_id} topic={task.question} readOnly/>);
 await screen.findByText('What fails with missing inputs?');
 expect(researchApi.nextResearchTask).not.toHaveBeenCalled();
 expect(screen.getByRole('button',{name:'Run next step'})).toBeDisabled();
 expect(screen.getByRole('button',{name:'Create research plan'})).toBeDisabled();
});
test('executes one step and displays checkpoint result and missing evidence',async()=>{
 vi.mocked(researchApi.nextResearchTask).mockResolvedValue({...task,status:'incomplete',stop_reason:'No matching source evidence',usage:{...task.usage,steps:1},steps:[{...task.steps[0],status:'completed',result:{evidence_ids:[],gaps:['No coverage evidence'],summary:'No supported answer'}}]});
 render(<ResearchTasks runId={task.run_id} topic={task.question}/>);
 await screen.findByText('What fails with missing inputs?');
 await userEvent.click(screen.getByRole('button',{name:'Run next step'}));
 await screen.findByText('No matching source evidence');
 expect(researchApi.nextResearchTask).toHaveBeenCalledTimes(1);
 expect(screen.getByRole('button',{name:'Run next step'})).toBeDisabled();
 await userEvent.click(screen.getByText('Inspect source evidence'));
 expect(screen.getByText('No coverage evidence')).toBeVisible();
});
test('failed calls preserve the plan and require refresh before uncertain retry',async()=>{
 vi.mocked(researchApi.nextResearchTask).mockRejectedValue(new Error('Connection lost'));
 render(<ResearchTasks runId={task.run_id} topic={task.question}/>);
 await screen.findByText('What fails with missing inputs?');
 await userEvent.click(screen.getByRole('button',{name:'Run next step'}));
 expect(await screen.findByRole('alert')).toHaveTextContent('Connection lost');
 expect(screen.getByRole('button',{name:'Run next step'})).toBeDisabled();
 await userEvent.click(screen.getByRole('button',{name:'Refresh task'}));
 await waitFor(()=>expect(screen.getByRole('button',{name:'Run next step'})).toBeEnabled());
});
test('late response from a previous record cannot replace the next record task',async()=>{
 let resolve!:(v:ResearchTask)=>void;
 vi.mocked(researchApi.nextResearchTask).mockReturnValue(new Promise(r=>{resolve=r;}));
 const view=render(<ResearchTasks runId={task.run_id} topic={task.question}/>);
 await screen.findByText('What fails with missing inputs?');
 await userEvent.click(screen.getByRole('button',{name:'Run next step'}));
 vi.mocked(researchApi.researchTasks).mockResolvedValue({items:[]});
 view.rerender(<ResearchTasks runId={'c'.repeat(32)} topic="New topic"/>);
 await screen.findByText('No research tasks yet.');
 await act(async()=>resolve({...task,status:'completed'}));
 expect(screen.queryByText('What fails with missing inputs?')).not.toBeInTheDocument();
});

test('evidence navigation rechecks source binding and blocks stale completed results',async()=>{
 const completed={...task,status:'completed' as const,steps:[{...task.steps[0],status:'completed' as const,result:{evidence_ids:['ev1'],gaps:[],summary:'Retrieved evidence'}}]};
 vi.mocked(researchApi.researchTasks).mockResolvedValue({items:[completed]});
 vi.mocked(researchApi.researchTask).mockResolvedValue({...completed,status:'stale',stop_reason:'Saved sources changed'});
 const inspect=vi.fn();render(<ResearchTasks runId={task.run_id} topic={task.question} onEvidence={inspect}/>);
 await screen.findByText('What fails with missing inputs?');
 await userEvent.click(screen.getByText('Inspect source evidence'));
 await userEvent.click(screen.getByRole('button',{name:'Inspect evidence ev1'}));
 await screen.findByText('Saved sources changed');
 expect(inspect).not.toHaveBeenCalled();
 expect(screen.getByRole('button',{name:'Inspect evidence ev1'})).toBeDisabled();
});

test('budget exhausted task continues only after an explicit increase',async()=>{
 const exhausted={...task,status:'budget_exhausted' as const,usage:{...task.usage,steps:20}};
 vi.mocked(researchApi.researchTasks).mockResolvedValue({items:[exhausted]});
 vi.mocked(researchApi.increaseResearchTaskBudget).mockResolvedValue({...exhausted,status:'paused',budget:{...task.budget,max_steps:25}});
 render(<ResearchTasks runId={task.run_id} topic={task.question}/>);
 await screen.findByText('What fails with missing inputs?');
 expect(screen.getByRole('button',{name:'Run next step'})).toBeDisabled();
 await userEvent.clear(screen.getByLabelText('Maximum step attempts'));
 await userEvent.type(screen.getByLabelText('Maximum step attempts'),'25');
 await userEvent.click(screen.getByRole('button',{name:'Increase task limits'}));
 expect(researchApi.increaseResearchTaskBudget).toHaveBeenCalledWith(task.run_id,task.id,{...task.budget,max_steps:25},'budget_exhausted:20/20:60:30/0:0:0');
 expect(screen.getByRole('button',{name:'Run next step'})).toBeEnabled();
 expect(screen.getByText('20 / 25 attempts')).toBeVisible();
});


test('shows workflow output with evidence links and withholds stale artifacts',async()=>{
 const entry={...task,mode:'research' as const,steps:[{...task.steps[0],status:'completed' as const,result:{summary:'Quality checked',gaps:[],evidence_ids:[],artifacts:[{kind:'hypothesis' as const,title:'Measurement drift',text:'Repeat under a held-out setting.',evidence_ids:['ref-1'],source_ids:['paper-1'],status:'proposal' as const}]}}]};
 vi.mocked(researchApi.researchTasks).mockResolvedValue({items:[entry]});
 const mounted=render(<ResearchTasks runId={task.run_id} topic={task.question}/>);
 await screen.findByText('Measurement drift');
 expect(screen.getByText(/View artifact evidence/)).toBeInTheDocument();
 mounted.unmount();
 vi.mocked(researchApi.researchTasks).mockResolvedValue({items:[{...entry,status:'stale'}]});
 render(<ResearchTasks runId={task.run_id} topic={task.question}/>);
 await screen.findByText('What fails with missing inputs?');
 expect(screen.queryByText('Measurement drift')).not.toBeInTheDocument();
});

test('guided execution checks policy before each checkpoint and stops on gaps',async()=>{
 const d={run_id:task.run_id,task_id:task.id,step_id:'s1',action:'run_step' as const,reason:'Retrieve',remaining_steps:20,remaining_seconds:60,remaining_evidence:30,gaps:[],queries:[]};
 vi.mocked(researchApi.taskDecision).mockResolvedValueOnce(d).mockResolvedValueOnce({...d,step_id:null,action:'suggest_search',reason:'No verified evidence',queries:['missing inputs']});
 vi.mocked(researchApi.nextResearchTask).mockResolvedValue({...task,status:'paused'});
 render(<ResearchTasks runId={task.run_id} topic={task.question}/>);
 await userEvent.click(await screen.findByRole('button',{name:'Follow offline suggestions'}));
 expect(await screen.findByText('No verified evidence')).toBeInTheDocument();
 expect(screen.getByText('missing inputs')).toBeInTheDocument();
 expect(researchApi.nextResearchTask).toHaveBeenCalledExactlyOnceWith(task.run_id,task.id,'s1','ready:0/20:60:30/0:0:0');
});

test('shows shared plan limits and pause reason',async()=>{
 vi.mocked(researchApi.researchTasks).mockResolvedValue({items:[{...task,no_progress_rounds:2,other_usage:{steps:4,seconds:2,evidence:3}}]});
 render(<ResearchTasks runId={task.run_id} topic={task.question}/>);
 expect(await screen.findByText('4 / 20 attempts')).toBeInTheDocument();
 expect(screen.getByText(/Guidance paused/)).toBeInTheDocument();
});

test('previews changed sources before creating a linked plan',async()=>{
 vi.mocked(researchApi.previewReplan).mockResolvedValue({token:'token',questions:['New match'],unresolved:['Still missing'],invalidated:['Earlier finding'],reason:'Check sources'});
 vi.mocked(researchApi.applyReplan).mockResolvedValue({...task,id:'child',parent_task_id:task.id});
 render(<ResearchTasks runId={task.run_id} topic={task.question}/>);
 await userEvent.click(await screen.findByText('Preview updated evidence plan'));
 expect(await screen.findByText('Still missing')).toBeInTheDocument();
 expect(screen.getByText('Earlier finding')).toBeInTheDocument();
 expect(researchApi.applyReplan).not.toHaveBeenCalled();
 await userEvent.click(screen.getByText('Create linked evidence plan'));
 expect(researchApi.applyReplan).toHaveBeenCalledWith(task.run_id,task.id,'token');
});

test('review and withdraw a project lesson without automatically recalling notes',async()=>{
 const user=userEvent.setup();
 const done={...task,status:'incomplete' as const};
 vi.mocked(researchApi.researchTasks).mockResolvedValue({items:[done]});
 vi.mocked(researchApi.researchTask).mockResolvedValue(done);
 const review={advice:'Verify groups',conditions:'Sparse',reviewer:'Ada',failure:'Missing data',days:30,approved:true};
 const saved={...review,id:'note',task_id:task.id,question:task.question,outcome:'incomplete',source_sha256:'hash',created_at:'2027-01-01',expires_at:'2027-02-01'};
 vi.mocked(researchApi.saveLesson).mockResolvedValue(saved);
 vi.mocked(researchApi.lessons).mockResolvedValueOnce([saved]).mockResolvedValueOnce([]);
 render(<ResearchTasks runId={task.run_id} topic={task.question}/>);
 await user.click(await screen.findByText('Project lessons'));
 expect(researchApi.lessons).not.toHaveBeenCalled();
 await user.type(screen.getByLabelText('What should change next time?'),review.advice);
 await user.type(screen.getByLabelText('When does it apply?'),review.conditions);
 await user.type(screen.getByLabelText('Previous issue'),review.failure);
 await user.type(screen.getByLabelText('Reviewer'),review.reviewer);
 await user.click(screen.getByLabelText(/I reviewed this task/));
 await user.click(screen.getByText('Save reviewed lesson'));
 expect(researchApi.saveLesson).toHaveBeenCalledWith(task.run_id,task.id,review);
 await user.click(await screen.findByText('Withdraw lesson'));
 expect(researchApi.withdrawLesson).toHaveBeenCalledWith(task.run_id,task.id,'note');
 expect(await screen.findByText('No matching lessons.')).toBeTruthy();
});

test('a reader can explicitly recall a lesson without permission to change it',async()=>{
 vi.mocked(researchApi.researchTasks).mockResolvedValue({items:[{...task,status:'completed'}]});
 vi.mocked(researchApi.lessons).mockResolvedValue([{id:'l',task_id:'previous',question:task.question,
  outcome:'incomplete',source_sha256:'hash',created_at:'2027-01-01',expires_at:'2027-02-01',
  advice:'Inspect missing values',failure:'Missing data',conditions:'Sparse',reviewer:'Ada',days:30,approved:true}]);
 render(<ResearchTasks runId={task.run_id} topic={task.question} readOnly/>);
 await userEvent.click(await screen.findByText('Project lessons'));
 await userEvent.click(screen.getByText('Check saved lessons'));
 expect(await screen.findByText('Inspect missing values')).toBeTruthy();
 expect(screen.queryByText('Save reviewed lesson')).toBeNull();
 expect(screen.getByText('Withdraw lesson')).toBeDisabled();
});

test('refresh discovers a linked task without switching the selected plan',async()=>{
 const user=userEvent.setup();
 render(<ResearchTasks runId={task.run_id} topic={task.question}/>);
 await screen.findByText('What fails with missing inputs?');
 const linked={...task,id:'c'.repeat(32),question:'Plan #2 · revise'};
 vi.mocked(researchApi.researchTasks).mockResolvedValueOnce({items:[linked,task]});
 await user.click(screen.getByRole('button',{name:'Refresh task'}));
 expect(await screen.findByRole('option',{name:/Plan #2/})).toBeTruthy();
 expect(screen.getByLabelText('Saved research tasks')).toHaveValue(task.id);
});

test('expired lease stops guided execution until a manual single step',async()=>{
 const running:ResearchTask={...task,status:'running'};
 vi.mocked(researchApi.researchTasks).mockResolvedValue({items:[running]});
 vi.mocked(researchApi.researchTask).mockResolvedValue(running);
 vi.mocked(researchApi.taskDecision).mockResolvedValue({run_id:task.run_id,task_id:task.id,
  action:'review',reason:'The step lease expired.',step_id:null,remaining_steps:2,remaining_seconds:20,
  remaining_evidence:3,gaps:[],queries:[]});
 vi.mocked(researchApi.nextResearchTask).mockResolvedValue({...task,status:'paused'});
 render(<ResearchTasks runId={task.run_id} topic={task.question}/>);
 expect(await screen.findByRole('button',{name:'Continue task'})).toBeDisabled();
 await userEvent.click(screen.getByRole('button',{name:'Follow offline suggestions'}));
 await screen.findByText('The step lease expired.');
 expect(researchApi.nextResearchTask).not.toHaveBeenCalled();
 await userEvent.click(screen.getByRole('button',{name:'Run next step'}));
 expect(researchApi.nextResearchTask).toHaveBeenCalledExactlyOnceWith(task.run_id,task.id,undefined,'running:0/20:60:30/0:0:0');
});

test('continuous execution uses the latest checkpoint and stops after another window retries',async()=>{
 const paused:ResearchTask={...task,status:'paused',usage:{...task.usage,steps:1}};
 vi.mocked(researchApi.nextResearchTask).mockResolvedValueOnce(paused)
  .mockResolvedValueOnce({...paused,usage:{...task.usage,steps:3}});
 render(<ResearchTasks runId={task.run_id} topic={task.question}/>);
 await userEvent.click(await screen.findByRole('button',{name:'Continue task'}));
 expect(await screen.findByText(/Another attempt was recorded/)).toBeTruthy();
 expect(vi.mocked(researchApi.nextResearchTask).mock.calls).toEqual([
  [task.run_id,task.id,undefined,'ready:0/20:60:30/0:0:0'],[task.run_id,task.id,undefined,'paused:1/20:60:30/0:0:0']]);
});

test('sends unrounded related usage while showing remaining attempts',async()=>{
 const shared={...task,other_usage:{steps:3,seconds:1.23456,evidence:2}};
 vi.mocked(researchApi.researchTasks).mockResolvedValue({items:[shared]});
 vi.mocked(researchApi.cancelResearchTask).mockResolvedValue({...shared,status:'cancelled'});
 render(<ResearchTasks runId={task.run_id} topic={task.question}/>);
 expect(await screen.findByText(/Related plans used 3 attempts/)).toHaveTextContent('Shared attempts left: 17');
 await userEvent.click(screen.getByRole('button',{name:'Cancel task'}));
 expect(researchApi.cancelResearchTask).toHaveBeenCalledWith(task.run_id,task.id,'ready:0/20:60:30/3:1.23456:2');
});

test.each([
 ['Continue task','max_steps',25,'attempts 20 → 25'],
 ['Follow offline suggestions','max_seconds',90,'seconds 60 → 90'],
 ['Continue task','max_evidence',40,'evidence items 30 → 40'],
] as const)('pauses %s when %s changes during a step',async(label,key,limit,change)=>{
 const guided=label==='Follow offline suggestions';
 vi.mocked(researchApi.taskDecision).mockResolvedValueOnce({run_id:task.run_id,task_id:task.id,step_id:'s1',
  action:'run_step',reason:'Retrieve',remaining_steps:20,remaining_seconds:60,remaining_evidence:30,gaps:[],queries:[]});
 const saved:ResearchTask={...task,status:'paused',usage:{...task.usage,steps:1},
  budget:{...task.budget,[key]:limit}};
 vi.mocked(researchApi.nextResearchTask).mockResolvedValueOnce(saved).mockResolvedValueOnce({...saved,status:'completed'});
 render(<ResearchTasks runId={task.run_id} topic={task.question}/>);
 await userEvent.click(await screen.findByRole('button',{name:label}));
 expect(await screen.findByText(/Shared limits changed/)).toHaveTextContent(change);
 expect(researchApi.nextResearchTask).toHaveBeenCalledTimes(1);
 expect(researchApi.taskDecision).toHaveBeenCalledTimes(guided?1:0);
 await userEvent.click(screen.getByRole('button',{name:'Run next step'}));
 const b=saved.budget;
 expect(researchApi.nextResearchTask).toHaveBeenLastCalledWith(task.run_id,task.id,undefined,
  `paused:1/${b.max_steps}:${b.max_seconds}:${b.max_evidence}/0:0:0`);
 expect(screen.queryByText(/Shared limits changed/)).toBeNull();
});
