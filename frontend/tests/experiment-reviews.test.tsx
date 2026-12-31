import {render,screen,fireEvent,waitFor} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import ExperimentReviews from '@/components/ExperimentReviews';
import {researchApi} from '@/lib/research-api';

vi.mock('@/lib/research-api',()=>({researchApi:{experimentReviews:vi.fn(),importExperimentReview:vi.fn()}}));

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
