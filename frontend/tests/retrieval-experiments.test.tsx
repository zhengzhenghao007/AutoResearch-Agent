import {render,screen,fireEvent,waitFor} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import RetrievalExperiments from '@/components/RetrievalExperiments';
import {researchApi} from '@/lib/research-api';

vi.mock('@/lib/research-api',()=>({researchApi:{retrievalHistory:vi.fn(),startRetrieval:vi.fn()}}));

it('loads on demand and replays the selected attempt',async()=>{
 const method={metrics:{lexical_facet_coverage:0.5}};
 vi.mocked(researchApi.retrievalHistory).mockResolvedValue({items:[{
   id:'abc',parent:null,started:1,status:'completed',repeats:1,
   pairs:[{case_id:'q1',repeat:1,executor_status:'incomplete',baseline:method,executor:method,lexical_delta:0}]
 }]});
 render(<RetrievalExperiments runId="project" readOnly={false}/>);
 expect(researchApi.retrievalHistory).not.toHaveBeenCalled();
 fireEvent.click(screen.getByText('Retrieval experiments'));
 expect(await screen.findByText('incomplete')).toBeTruthy();
 fireEvent.click(screen.getByText('Replay'));
 await waitFor(()=>expect(researchApi.startRetrieval).toHaveBeenCalledWith('project',{parent:'abc'}));
});

it('submits independent retrieval and scoring inputs for each question',async()=>{
 vi.mocked(researchApi.retrievalHistory).mockResolvedValue({items:[]});
 render(<RetrievalExperiments runId="p" readOnly={false}/>);
 fireEvent.click(screen.getByText('Retrieval experiments'));
 fireEvent.change(screen.getByLabelText('Corpus'),{target:{value:'project'}});
 fireEvent.change(screen.getByLabelText('Research question'),{target:{value:'How is data handled?'}});
 fireEvent.change(screen.getByLabelText('Retrieval subquestions'),{target:{value:'data processing'}});
 fireEvent.change(screen.getByLabelText('Scoring keywords'),{target:{value:'missing, data'}});
 fireEvent.click(screen.getByText('Add question'));
 expect(screen.getByText('Start comparison')).toHaveProperty('disabled',true);
 fireEvent.change(screen.getAllByLabelText('Research question')[1],{target:{value:'What about coverage?'}});
 fireEvent.change(screen.getAllByLabelText('Scoring keywords')[1],{target:{value:'conditional'}});
 fireEvent.click(screen.getByText('Start comparison'));
 await waitFor(()=>expect(researchApi.startRetrieval).toHaveBeenCalledWith('p',{
   repeats:1,questions:[
     {question:'How is data handled?',subquestions:['data processing'],keywords:['missing','data']},
     {question:'What about coverage?',subquestions:[],keywords:['conditional']}
   ]
 }));
});
