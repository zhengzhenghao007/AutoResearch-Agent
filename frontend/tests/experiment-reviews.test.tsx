import {render,screen,fireEvent,waitFor} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import ExperimentReviews from '@/components/ExperimentReviews';
import {researchApi} from '@/lib/research-api';

vi.mock('@/lib/research-api',()=>({researchApi:{experimentReviews:vi.fn(),importExperimentReview:vi.fn(),compareReviews:vi.fn(),mergeReviews:vi.fn()}}));

it('loads history on demand, imports a version and distinguishes undefined support from zero',async()=>{
 const history=vi.mocked(researchApi.experimentReviews);
 history.mockResolvedValueOnce({items:[]}).mockResolvedValue({items:[{
   id:'v1',created:1,reviewed:1,total:2,snapshot_hash:'abc',
   rows:[{case_id:'q1',repeat:1,method:'executor',unique:2,reviewed:1,unclear:1,coverage:0.5,strict_support:null}]
 }]});
 vi.mocked(researchApi.importExperimentReview).mockResolvedValue({id:'v1'});
 render(<ExperimentReviews runId="p" attempt="a" readOnly={false}/>);
 expect(history).not.toHaveBeenCalled();
 fireEvent.click(screen.getByText('Human reviews'));
 await screen.findByText('No saved reviews.');
 fireEvent.change(screen.getByLabelText('Import reviewed JSON'),{target:{files:[{size:2,text:async()=>'{}'}]}});
 await waitFor(()=>expect(researchApi.importExperimentReview).toHaveBeenCalledWith('p','a',{}));
 expect(await screen.findByText('50.0%')).toBeTruthy();
 expect(screen.getByText('N/A')).toBeTruthy();
});

it('binds the decision to the selected pair and clears stale disputes',async()=>{
 const items=['first','second'].map(id=>({id,created:1,reviewed:1,total:2,snapshot_hash:'abc',rows:[]}));
 vi.mocked(researchApi.experimentReviews).mockResolvedValue({items});
 vi.mocked(researchApi.compareReviews).mockResolvedValue({
   review_pair:'pair',snapshot_hash:'abc',audit:[{uid:'unique',status:'disputed'}]
 });
 vi.mocked(researchApi.mergeReviews).mockResolvedValue({id:'merged'});
 render(<ExperimentReviews runId="p" attempt="a" readOnly={false}/>);
 fireEvent.click(screen.getByText('Human reviews'));
 fireEvent.change(await screen.findByLabelText('Compare with'),{target:{value:'second'}});
 fireEvent.click(screen.getByText('Compare reviews'));
 expect(await screen.findByText('Disputed item unique')).toBeTruthy();
 fireEvent.change(screen.getByLabelText('Import decision and save merge'),{target:{files:[
   {size:20,text:async()=>'{"review_pair":"pair"}'}
 ]}});
 await waitFor(()=>expect(researchApi.mergeReviews).toHaveBeenCalledWith('p','a','first','second',{review_pair:'pair'}));
 await waitFor(()=>expect(screen.queryByText('Disputed item unique')).toBeNull());
});
