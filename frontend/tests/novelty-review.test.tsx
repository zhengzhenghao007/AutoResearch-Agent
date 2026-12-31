import {test,expect,vi} from 'vitest';
import {render,screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import NoveltyReview from '@/components/NoveltyReview';
import {researchApi} from '@/lib/research-api';
vi.mock('@/lib/research-api',()=>({researchApi:{noveltyReview:vi.fn()}}));

test('opens matching evidence and clears results after edits',async()=>{
 const open=vi.fn();
 vi.mocked(researchApi.noveltyReview).mockResolvedValue({run_id:'run',searched:1,excluded:[],partial:[],duplicates:0,total:1,status:'matches',papers:[{source_id:'s',title:'Study',fields:{method:{id:'e',quote:'A matching passage',page:2,terms:['test']},dataset:null}}]});
 render(<NoveltyReview runId="run" onEvidence={open}/>);
 await userEvent.click(screen.getByText('Find similar work'));
 await userEvent.type(screen.getByLabelText('Proposed method'),'test');
 await userEvent.click(screen.getByText('Search saved papers'));
 await userEvent.click(await screen.findByText('Inspect page 2'));
 expect(open).toHaveBeenCalledWith('e','s');
 expect(screen.getByText('No matching quotation')).toBeInTheDocument();
 await userEvent.type(screen.getByLabelText('Proposed method'),'s');
 expect(screen.queryByText('Study')).toBeNull();
});
