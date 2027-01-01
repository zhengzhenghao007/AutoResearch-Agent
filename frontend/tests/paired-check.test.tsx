import {test,expect,vi} from 'vitest';
import {render,screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {researchApi} from '@/lib/research-api';
import PairedCheck from '@/components/PairedCheck';

vi.mock('@/lib/research-api',()=>({researchApi:{
 createFeedbackTask:vi.fn(async()=>({run_id:'r',question:'Review assumptions',status:'ready',usage:{steps:0},budget:{max_steps:2}})),
 planFeedback:vi.fn(async(run_id:string,revision:number)=>({run_id,revision,action:'bind',references:[],reason:'Bind inputs'})),
 saveHypothesis:vi.fn(async()=>({revision:8})),replayPairs:vi.fn(),experiments:vi.fn(async()=>({datasets:[{title:'trial',dataset_id:'d',sample_count:2,columns:[{name:'new',unit:'ms'},{name:'old',unit:'ms'}]}]})),
 pairedHistory:vi.fn(async()=>({items:[]})),
 checkPairs:vi.fn(async()=>({id:'x',status:'met',pairing:{dataset_id:'d',proposed:'new',baseline:'old'},gain:'2',unit:'ms'}))
}}));
const plan={proposal:{method:'model'},snapshot:'s',source_id:'a',evidence_id:'e',comparator:'standard',dataset:'trial',
 conditions:'same split',metric:'latency',direction:'lower' as const,margin:2,reason:'initial'};

test('paired observations require explicit confirmation after mapping changes',async()=>{
 const user=userEvent.setup();
 render(<PairedCheck runId="r" revision={2} plan={plan} locked={false}/>);
 await user.click(screen.getByText('Paired observation check'));
 await user.click(screen.getByText('Load observations and checks'));
 await user.selectOptions(await screen.findByLabelText('Observation dataset'),'d');
 await user.selectOptions(screen.getByLabelText('Proposed column'),'new');
 await user.selectOptions(screen.getByLabelText('Baseline column'),'old');
 const confirm=screen.getByRole('checkbox');
 await user.click(confirm);
 await user.selectOptions(screen.getByLabelText('Baseline column'),'new');
 expect(confirm).not.toBeChecked();
 expect(screen.getByText('Calculate and replay')).toBeDisabled();
 await user.selectOptions(screen.getByLabelText('Baseline column'),'old');
 await user.click(confirm);
 await user.selectOptions(screen.getByLabelText('Improvement statistic'),'paired-median-v1');
 expect(confirm).not.toBeChecked();
 await user.click(confirm);
 await user.click(screen.getByText('Calculate and replay'));
 expect(await screen.findByText('Threshold met')).toBeTruthy();
 expect(researchApi.checkPairs).toHaveBeenCalledWith('r',2,{template:'paired-median-v1',dataset_id:'d',baseline:'old',proposed:'new',confirmed:true});
 expect(confirm).not.toBeChecked();
});

test('historical replay uses the saved check ID and warns about changed observations',async()=>{
 const user=userEvent.setup();
 const original={id:'original',started:'2027-01-01',pairing:{dataset_id:'d',proposed:'new',baseline:'old',confirmed:true},
  status:'met' as const,samples:2,unit:'ms',snapshot_sha256:'digest',reproduced:true};
 vi.mocked(researchApi.pairedHistory).mockResolvedValueOnce({items:[original]});
 vi.mocked(researchApi.replayPairs).mockResolvedValueOnce({...original,id:'next',replay_of:'original',live_data_changed:true});
 render(<PairedCheck runId="r" revision={2} plan={plan} locked={false}/>);
 await user.click(screen.getByText('Paired observation check'));
 await user.click(screen.getByText('Load observations and checks'));
 await user.click(await screen.findByText('Replay archived inputs'));
 expect(researchApi.replayPairs).toHaveBeenCalledWith('r',2,'original');
 expect(await screen.findByText(/Current observations differ/)).toBeTruthy();
 expect(screen.getAllByText('Replay archived inputs')).toHaveLength(1);
});

test('failure recovery only restores the mapping and requires fresh confirmation',async()=>{
 vi.clearAllMocks();
 const user=userEvent.setup();
 vi.mocked(researchApi.pairedHistory).mockResolvedValueOnce({items:[{
  id:'failed',started:'2027-01-01',pairing:{dataset_id:'d',proposed:'new',baseline:'old',confirmed:true},
  status:'timeout',failed_stage:'verification',samples:2,unit:'ms',
  limits:{cpu_seconds:3,wall_seconds:10,memory_bytes:268435456,platform:'win32'}
 }]});
 render(<PairedCheck runId="r" revision={2} plan={plan} locked={false}/>);
 await user.click(screen.getByText('Paired observation check'));
 await user.click(screen.getByText('Load observations and checks'));
 await user.click(await screen.findByText('Restore columns for review'));
 expect(screen.getByText(/Stopped during verification/)).toBeTruthy();
 expect(screen.getByLabelText('Baseline column')).toHaveValue('old');
 expect(screen.getByRole('checkbox')).not.toBeChecked();
 expect(screen.getByText('Calculate and replay')).toBeDisabled();
 expect(researchApi.checkPairs).not.toHaveBeenCalled();
});

test('a saved median plan locks execution to that statistic',async()=>{
 const user=userEvent.setup();
 render(<PairedCheck runId="r" revision={5} plan={{...plan,template:'paired-median-v1'}} locked={false}/>);
 await user.click(screen.getByText('Paired observation check'));
 await user.click(screen.getByText('Load observations and checks'));
 const control=await screen.findByLabelText('Improvement statistic');
 expect(control).toBeDisabled();
 expect(control).toHaveValue('paired-median-v1');
 await user.selectOptions(screen.getByLabelText('Observation dataset'),'d');
 await user.selectOptions(screen.getByLabelText('Proposed column'),'new');
 await user.selectOptions(screen.getByLabelText('Baseline column'),'old');
 await user.click(screen.getByRole('checkbox'));
 await user.click(screen.getByText('Calculate and replay'));
 expect(researchApi.checkPairs).toHaveBeenCalledWith('r',5,expect.objectContaining({template:'paired-median-v1'}));
});

test('binds a new revision without running, then locks the paired columns',async()=>{
 vi.clearAllMocks();
 const user=userEvent.setup();
 const binding={dataset_id:'d',proposed:'new',baseline:'old'};
 const first=render(<PairedCheck runId="r" revision={7} plan={plan} locked={false}/>);
 await user.click(screen.getByText('Paired observation check'));
 await user.click(screen.getByText('Load observations and checks'));
 await user.selectOptions(await screen.findByLabelText('Observation dataset'),'d');
 await user.selectOptions(screen.getByLabelText('Proposed column'),'new');
 await user.selectOptions(screen.getByLabelText('Baseline column'),'old');
 await user.click(screen.getByRole('checkbox'));
 await user.click(screen.getByText('Save bound revision'));
 expect(await screen.findByText(/Saved revision #8/)).toBeTruthy();
 expect(researchApi.saveHypothesis).toHaveBeenCalledWith('r',expect.objectContaining({binding,template:'paired-mean-v1'}));
 expect(researchApi.checkPairs).not.toHaveBeenCalled();
 first.unmount();
 render(<PairedCheck runId="r" revision={8} plan={{...plan,template:'paired-mean-v1',binding}} locked={false}/>);
 await user.click(screen.getByText('Paired observation check'));
 await user.click(screen.getByText('Load observations and checks'));
 expect(await screen.findByLabelText('Observation dataset')).toBeDisabled();
 expect(screen.getByLabelText('Proposed column')).toHaveValue('new');
 expect(screen.getByLabelText('Proposed column')).toBeDisabled();
 expect(screen.getByLabelText('Baseline column')).toBeDisabled();
 expect(screen.getByText('Calculate and replay')).toBeDisabled();
});

test('feedback opens contrary evidence without starting another experiment',async()=>{
 vi.clearAllMocks();
 const open=vi.fn();
 vi.mocked(researchApi.planFeedback).mockResolvedValueOnce({run_id:'r',revision:5,action:'review',check_id:'check',
  reason:'Review contrary evidence',scientific_validation:'not_assessed',
  references:[{field:'method',verdict:'counterexample',note:'Prior work',source_id:'s',evidence_id:'e',saved_at:'today'}]});
 render(<PairedCheck runId="r" revision={5} plan={plan} locked onEvidence={open}/>);
 await userEvent.click(screen.getByText('Paired observation check'));
 await userEvent.click(screen.getByText('Load observations and checks'));
 await userEvent.click(await screen.findByText('Inspect source'));
 expect(open).toHaveBeenCalledWith('e','s');
 expect(researchApi.checkPairs).not.toHaveBeenCalled();
});

test('only explicit confirmation creates a bounded follow-up',async()=>{
 vi.clearAllMocks();
 const user=userEvent.setup();
 vi.mocked(researchApi.planFeedback).mockResolvedValueOnce({run_id:'r',revision:5,action:'revise',check_id:'check',
  reason:'Inspect assumptions',scientific_validation:'not_assessed',references:[],
  followup:{token:'current',questions:['Check limitations'],source_sha256:'hash',budget:{max_steps:4,max_seconds:30,max_evidence:6}}});
 render(<PairedCheck runId="r" revision={5} plan={plan} locked={false}/>);
 await user.click(screen.getByText('Paired observation check'));
 await user.click(screen.getByText('Load observations and checks'));
 await user.selectOptions(await screen.findByLabelText('Step limit'),'2');
 expect(researchApi.createFeedbackTask).not.toHaveBeenCalled();
 const confirm=screen.getByText('Confirm and create local task');
 await user.click(confirm);
 expect(researchApi.createFeedbackTask).toHaveBeenCalledWith('r',5,'current',2);
 expect(await screen.findByText(/Linked task: Review assumptions/)).toBeTruthy();
 expect(confirm).toBeDisabled();
 expect(researchApi.checkPairs).not.toHaveBeenCalled();
});

test('linked review distinguishes checked quotes from unfinished questions',async()=>{
 const open=vi.fn();
 vi.mocked(researchApi.planFeedback).mockResolvedValueOnce({run_id:'r',revision:5,action:'revise',check_id:'check',
  reason:'Inspect assumptions',scientific_validation:'not_assessed',references:[],
  followup:{token:'current',questions:['Check limitations'],source_sha256:'hash',budget:{max_steps:4,max_seconds:30,max_evidence:6}},
  linked_review:{task_id:'t',status:'budget_exhausted',remaining_steps:0,action:'increase_budget',reason:'Review limits',
   stop_reason:'Budget spent',gaps:['Missing comparison'],questions:[
    {question:'Limits',checked:true,references:[{id:'e',source_id:'s',page:3,quote:'Example'}]},
    {question:'Comparison',checked:false,references:[]}]}});
 render(<PairedCheck runId="r" revision={5} plan={plan} locked={false} onEvidence={open}/>);
 await userEvent.click(screen.getByText('Paired observation check'));
 await userEvent.click(screen.getByText('Load observations and checks'));
 await userEvent.click(await screen.findByText('Inspect page 3'));
 expect(open).toHaveBeenCalledWith('e','s');
 expect(screen.getByText('Source check pending')).toBeTruthy();
 expect(screen.getByText('Gap · Missing comparison')).toBeTruthy();
 expect(screen.queryByText('Confirm and create local task')).toBeNull();
});
