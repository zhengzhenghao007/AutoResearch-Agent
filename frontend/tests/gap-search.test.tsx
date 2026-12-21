import {expect,test,vi} from 'vitest';
import {render,screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import GapSearch from '@/components/GapSearch';
import {researchApi} from '@/lib/research-api';
vi.mock('@/lib/research-api',()=>({researchApi:{supplement:vi.fn()}}));

test('requires deliberate consent and previews saved candidates',async()=>{
 vi.mocked(researchApi.supplement).mockResolvedValue({id:'b',run_id:'r',created_at:'now',scope:'Metadata',
  request:{query:'coverage',sources:['crossref'],limit:5},sources:[{source:'crossref',status:'success',hits:[],started_at:'',finished_at:'',error:null}],
  groups:[{key:'k',records:[{source:'crossref',source_id:'x',title:'Coverage paper',rank:1,doi:null,doi_status:'missing',authors:[],url:'',pdf_url:'',year:null}]}]});
 render(<GapSearch runId="r" taskId="t" snapshot="hash" query="coverage" disabled={false}/>);
 const submit=screen.getByRole('button',{name:'Search selected databases'});
 expect(submit).toBeDisabled();
 await userEvent.click(screen.getByLabelText('Crossref'));
 expect(submit).toBeDisabled();
 expect(researchApi.supplement).not.toHaveBeenCalled();
 await userEvent.click(screen.getByLabelText(/Send this query/));
 await userEvent.click(submit);
 expect(await screen.findByText('Coverage paper')).toBeInTheDocument();
 expect(researchApi.supplement).toHaveBeenCalledExactlyOnceWith('r','t','hash','coverage',['crossref']);
 expect(submit).toBeDisabled();
});
