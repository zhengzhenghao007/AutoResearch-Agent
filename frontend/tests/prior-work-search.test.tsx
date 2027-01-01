import {expect,test,vi} from 'vitest';
import {render,screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import PriorWorkSearch from '@/components/PriorWorkSearch';
import {researchApi} from '@/lib/research-api';
vi.mock('@/lib/research-api',()=>({researchApi:{searchPriorWork:vi.fn(),priorWorkHistory:vi.fn()}}));

test('edits revoke approval and empty results stay distinct from failures',async()=>{
 const user=userEvent.setup();
 vi.mocked(researchApi.searchPriorWork).mockResolvedValue({stale:false,novelty:'unverified',
  outcomes:{arxiv:'empty',crossref:'failed'},batch:{id:'b',run_id:'r',created_at:'now',request:{query:'term2',sources:['arxiv','crossref'],limit:5},sources:[],groups:[],scope:'test'}});
 render(<PriorWorkSearch runId="r" snapshot="s" initial="term" readOnly={false}/>);
 await user.click(screen.getByText('External prior-work search'));
 await user.click(screen.getByLabelText('arXiv'));
 await user.click(screen.getByLabelText('Crossref'));
 const consent=screen.getByLabelText(/Send only/);
 await user.click(consent);
 await user.type(screen.getByLabelText('External search terms'),'2');
 expect(consent).not.toBeChecked();
 expect(researchApi.searchPriorWork).not.toHaveBeenCalled();
 await user.click(consent);
 await user.click(screen.getByText('Run external search'));
 expect(await screen.findByText(/arXiv · No results/)).toBeInTheDocument();
 expect(screen.getByText(/Crossref · Failed/)).toBeInTheDocument();
 expect(consent).not.toBeChecked();
 expect(researchApi.searchPriorWork).toHaveBeenCalledWith('r','s','term2',['arxiv','crossref']);
});

test('suggesting contrary terms resets consent without sending a request',async()=>{
 vi.clearAllMocks();
 const user=userEvent.setup();
 render(<PriorWorkSearch runId="r" snapshot="s" initial="Method A" readOnly={false}/>);
 await user.click(screen.getByText('External prior-work search'));
 await user.click(screen.getByLabelText('arXiv'));
 const consent=screen.getByLabelText(/Send only/);
 await user.click(consent);
 await user.click(screen.getByText('Suggest counterexample search'));
 expect(consent).not.toBeChecked();
 expect(screen.getByLabelText('External search terms')).toHaveValue('Method A limitations failure cases');
 expect(researchApi.searchPriorWork).not.toHaveBeenCalled();
});
