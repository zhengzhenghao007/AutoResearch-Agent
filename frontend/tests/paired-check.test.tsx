import {test,expect,vi} from 'vitest';
import {render,screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {researchApi} from '@/lib/research-api';
import PairedCheck from '@/components/PairedCheck';

vi.mock('@/lib/research-api',()=>({researchApi:{
 replayPairs:vi.fn(),experiments:vi.fn(async()=>({datasets:[{title:'trial',dataset_id:'d',sample_count:2,columns:[{name:'new',unit:'ms'},{name:'old',unit:'ms'}]}]})),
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
