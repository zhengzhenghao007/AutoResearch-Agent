import {render,screen,fireEvent} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import ExperimentComparison from '@/components/ExperimentComparison';
import {researchApi} from '@/lib/research-api';

vi.mock('@/lib/research-api',()=>({researchApi:{compareAttempts:vi.fn(),experimentReviews:vi.fn(),saveComparison:vi.fn(),comparisonHistory:vi.fn()}}));

it('reports missing rows without a verdict and clears results when the tolerance changes',async()=>{
 const compare=vi.mocked(researchApi.compareAttempts);
 compare.mockResolvedValueOnce({status:'insufficient',delta:null,missing:[
   {version:'new',case_id:'project_1',repeat:2,reviewed:0,unique:0,reason:'empty'}
 ]}).mockResolvedValueOnce({status:'regression',before:1,after:0.8,delta:-0.2});
 const attempts=['new','old'].map(id=>({id,status:'completed',raw_sha256:'hash',parent:null,started:1,repeats:2}));
 render(<ExperimentComparison runId="project" attempts={attempts}/>);
 fireEvent.click(screen.getByText('Compare experiment quality'));
 const upload=()=>fireEvent.change(screen.getByLabelText('Score reviewed pool'),{
   target:{files:[{size:2,text:async()=>'{}'}]}
 });
 upload();
 expect(await screen.findByText(/No quotations/)).toBeTruthy();
 expect(screen.queryByText(/Regression/)).toBeNull();
 fireEvent.change(screen.getByLabelText('Allowed drop (pp)'),{target:{value:'5'}});
 expect(screen.queryByText(/No quotations/)).toBeNull();
 upload();
 expect(await screen.findByText(/Regression/)).toBeTruthy();
 expect(compare).toHaveBeenLastCalledWith('project','old','new',{},0.05);
});

it('saves a joint review with the selected direction and threshold',async()=>{
 const attempts=['new','old'].map(id=>({id,status:'completed',raw_sha256:'hash',parent:null,started:1,repeats:2}));
 const saved={id:'report',revision:'review',baseline:'old',candidate:'new',created:10,allowed_drop:0.05,
   status:'pass' as const,before:1,after:1,delta:0};
 vi.mocked(researchApi.experimentReviews).mockResolvedValue({items:[{
   id:'review',created:1,reviewed:2,total:2,snapshot_hash:'snapshot',rows:[]
 }]});
 vi.mocked(researchApi.saveComparison).mockResolvedValue(saved);
 vi.mocked(researchApi.comparisonHistory).mockResolvedValue({items:[saved]});
 render(<ExperimentComparison runId="project" attempts={attempts}/>);
 fireEvent.click(screen.getByText('Compare experiment quality'));
 fireEvent.change(screen.getByLabelText('Allowed drop (pp)'),{target:{value:'5'}});
 fireEvent.click(screen.getByText('Shared pool reviews'));
 fireEvent.click(await screen.findByText('Score and save comparison'));
 expect(await screen.findByText(/Within tolerance/)).toBeTruthy();
 expect(researchApi.saveComparison).toHaveBeenCalledWith('project','old','new','review',0.05);
 fireEvent.click(screen.getByText('Saved comparisons'));
 expect(await screen.findByText(/Threshold 5.00 pp/)).toBeTruthy();
});
