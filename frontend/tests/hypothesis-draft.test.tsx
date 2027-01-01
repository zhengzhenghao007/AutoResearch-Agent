import {expect,test,vi} from 'vitest';
import {render,screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {researchApi} from '@/lib/research-api';
vi.mock('@/lib/research-api',()=>({researchApi:{saveHypothesis:vi.fn()}}));
import HypothesisDraft from '@/components/HypothesisDraft';
import type {Gap,NoveltyReport} from '@/types/novelty';

const gap:Gap={proposed:'New method',matched:1,status:'hypothesis',direction:'Test',
 references:[{source_id:'s',evidence_id:'e',verdict:'difference',saved_at:'now',note:'Different loss'}]};
const report:NoveltyReport={run_id:'r',snapshot:'version',status:'matches',searched:1,excluded:[],partial:[],duplicates:0,total:1,
 papers:[{source_id:'s',title:'Study',fields:{method:{id:'e',page:4,quote:'Old method',terms:[]}}}],gaps:{method:gap}};

test('reviewed difference requires a distinct comparator and positive threshold',async()=>{
 const user=userEvent.setup();
 render(<HypothesisDraft proposal={{method:'New method'}} report={report} onEvidence={vi.fn()}/>);
 await user.click(screen.getByText('Design a falsifiable test'));
 for(const [label,value] of [['Test dataset','Set A'],['Matched conditions','Same split'],['Metric and units','Latency ms'],['Baseline method','Old method']]){
  await user.type(screen.getByLabelText(label),value);
 }
 await user.selectOptions(screen.getByLabelText('Better scores are'),'lower');
 const margin=screen.getByLabelText('Minimum absolute improvement');
 await user.type(margin,'0');
 expect(screen.queryByRole('link')).toBeNull();
 await user.clear(margin);
 await user.type(margin,'2');
 await user.selectOptions(screen.getByLabelText('Planned statistic'),'paired-median-v1');
 vi.mocked(researchApi.saveHypothesis).mockRejectedValueOnce(new Error('Sources changed'));
 await user.type(screen.getByLabelText('Revision reason'),'Check latency');
 await user.click(screen.getByText('Save test plan'));
 expect(await screen.findByText('Sources changed')).toBeTruthy();
 expect(researchApi.saveHypothesis).toHaveBeenCalledWith('r',expect.objectContaining({template:'paired-median-v1',margin:2,direction:'lower',evidence_id:'e'}));
 const link=screen.getByRole('link');
 expect(decodeURIComponent(link.getAttribute('href')!)).toContain('Median of paired improvements');
 expect(decodeURIComponent(link.getAttribute('href')!)).toContain('baseline score minus proposed score');
 expect(screen.getByText(/below 2 fails/)).toBeTruthy();
 await user.selectOptions(screen.getByLabelText('Better scores are'),'higher');
 expect(screen.getByText(/proposed score minus baseline score/)).toBeTruthy();
 await user.clear(screen.getByLabelText('Baseline method'));
 await user.type(screen.getByLabelText('Baseline method'),'New method');
 expect(screen.queryByRole('link')).toBeNull();
});

test.each(['counterexample','conflict'] as const)('blocks on %s in another field',async status=>{
 const open=vi.fn();
 render(<HypothesisDraft report={{...report,gaps:{method:gap,dataset:{...gap,status}}}} onEvidence={open}/>);
 expect(screen.queryByText('Design a falsifiable test')).toBeNull();
 await userEvent.click(screen.getByText('Inspect cited evidence'));
 expect(open).toHaveBeenCalledWith('e','s');
 await userEvent.click(screen.getByText('Drop this draft'));
 expect(screen.queryByText('Inspect cited evidence')).toBeNull();
});

test.each(['overlap','uncertain','needs_review','insufficient','no_match'] as const)('no prediction for %s',status=>{
 render(<HypothesisDraft report={{...report,gaps:{method:{...gap,status}}}} onEvidence={vi.fn()}/>);
 expect(screen.queryByText('Design a falsifiable test')).toBeNull();
 if(status==='overlap') expect(screen.getByText(/replication/)).toBeTruthy();
});
