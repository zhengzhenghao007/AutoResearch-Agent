import {test,expect,vi} from 'vitest';
import {render,screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import NoveltyReview from '@/components/NoveltyReview';
import {researchApi} from '@/lib/research-api';
vi.mock('@/lib/research-api',()=>({researchApi:{noveltyReview:vi.fn(),saveNoveltyNote:vi.fn(),noveltyNotes:vi.fn()}}));

test('opens matching evidence and clears results after edits',async()=>{
 const open=vi.fn();
 vi.mocked(researchApi.noveltyReview).mockResolvedValue({run_id:'run',snapshot:'hash',searched:1,excluded:[],partial:[],duplicates:0,total:1,status:'matches',papers:[{source_id:'s',title:'Study',fields:{method:{id:'e',quote:'A matching passage',page:2,terms:['test']},dataset:null}}]});
 render(<NoveltyReview runId="run" onEvidence={open}/>);
 await userEvent.click(screen.getByText('Find similar work'));
 await userEvent.type(screen.getByLabelText('Proposed method'),'test');
 await userEvent.type(screen.getByLabelText('Method aliases (one per line)'),'alias');
 await userEvent.click(screen.getByText('Search saved papers'));
 await userEvent.click(await screen.findByText('Inspect page 2'));
 expect(open).toHaveBeenCalledWith('e','s');
 expect(researchApi.noveltyReview).toHaveBeenCalledWith('run',{method:'test',aliases:['alias']});
 await userEvent.click(screen.getByText('Annotate passage'));
 await userEvent.selectOptions(screen.getByLabelText('Assessment'),'counterexample');
 await userEvent.type(screen.getByLabelText('Reason'),'Prior use');
 await userEvent.click(screen.getByText('Save comparison'));
 expect(researchApi.saveNoveltyNote).toHaveBeenCalledWith('run',expect.objectContaining({verdict:'counterexample',evidence_id:'e',snapshot:'hash'}));
 expect(screen.getByText('No matching quotation')).toBeInTheDocument();
 await userEvent.type(screen.getByLabelText('Proposed method'),'s');
 expect(screen.queryByText('Study')).toBeNull();
});

test('directions link back to the exact reviewed passage',async()=>{
 const open=vi.fn();
 vi.mocked(researchApi.noveltyReview).mockResolvedValue({run_id:'run',snapshot:'hash',searched:1,excluded:[],partial:[],duplicates:0,total:1,status:'matches',
  papers:[{source_id:'s',title:'Prior work',fields:{method:{id:'e',quote:'Original evidence',page:4,terms:['test']}}}],
  gaps:{method:{proposed:'test',status:'hypothesis',direction:'Test against baseline',matched:1,references:[
   {source_id:'s',evidence_id:'e',verdict:'difference',note:'New setting',saved_at:'today'}]}}});
 render(<NoveltyReview runId="run" onEvidence={open}/>);
 await userEvent.click(screen.getByText('Find similar work'));
 await userEvent.type(screen.getByLabelText('Proposed method'),'test');
 await userEvent.click(screen.getByText('Search saved papers'));
 expect(await screen.findByText('Test against baseline')).toBeInTheDocument();
 await userEvent.click(screen.getByText('Prior work · p. 4'));
 expect(open).toHaveBeenCalledWith('e','s');
});
