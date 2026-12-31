import {render,screen,fireEvent,waitFor} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import RetrievalExperiments from '@/components/RetrievalExperiments';
import {researchApi} from '@/lib/research-api';

vi.mock('@/lib/research-api',()=>({researchApi:{retrievalHistory:vi.fn(),startRetrieval:vi.fn(),reportIndex:vi.fn(),evidenceDiff:vi.fn()}}));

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

it('loads older runs and disables replay when a filter hides an active job',async()=>{
 const row={parent:null,started:1,repeats:1,status:'completed'};
 const history=vi.mocked(researchApi.retrievalHistory);
 history.mockResolvedValueOnce({items:[{...row,id:'latest'}],next_cursor:3})
   .mockResolvedValueOnce({items:[{...row,id:'older'}],next_cursor:null})
   .mockResolvedValue({items:[{...row,id:'older'}],active:true});
 render(<RetrievalExperiments runId="project" readOnly={false}/>);
 fireEvent.click(screen.getByText('Retrieval experiments'));
 fireEvent.click(await screen.findByText('Load older experiments'));
 expect(await screen.findByText(/older · completed/)).toBeTruthy();
 expect(screen.getByText(/latest · completed/)).toBeTruthy();
 expect(history).toHaveBeenCalledWith('project',{before:3});
 fireEvent.change(screen.getByLabelText('Experiment status'),{target:{value:'completed'}});
 await waitFor(()=>expect(screen.getByText('Replay')).toHaveProperty('disabled',true));
 expect(history).toHaveBeenLastCalledWith('project',{status:'completed'});
});

it('opens both original runs from the report in the saved direction',async()=>{
 const report={id:'r',revision:'v',baseline:'ref',candidate:'trial',created:1,allowed_drop:0,
   status:'pass' as const,before:1,after:1,delta:0};
 vi.mocked(researchApi.reportIndex).mockResolvedValue({items:[{report,merge:null}],next_cursor:null});
 const history=vi.mocked(researchApi.retrievalHistory);
 history.mockResolvedValueOnce({items:[]}).mockResolvedValue({items:['trial','ref'].map(id=>({
   id,started:1,repeats:1,parent:null,status:'completed',raw_sha256:'hash'
 }))});
 render(<RetrievalExperiments runId="project" readOnly={false}/>);
 fireEvent.click(screen.getByText('Retrieval experiments'));
 await waitFor(()=>expect(screen.getByText('No matching experiments.')).toBeTruthy());
 fireEvent.click(screen.getByText('Project comparison reports'));
 fireEvent.click(await screen.findByText('View original experiments'));
 expect(await screen.findByText(/trial · completed/)).toBeTruthy();
 expect(history).toHaveBeenLastCalledWith('project',{baseline:'ref',candidate:'trial'});
 expect(screen.getByLabelText('Reference run')).toHaveProperty('value','ref');
 expect(screen.getByLabelText('Candidate run')).toHaveProperty('value','trial');
});

it('shows changed inputs and only the affected replay trials',async()=>{
 const base={parent:'old',started:1,repeats:2};
 vi.mocked(researchApi.retrievalHistory).mockResolvedValue({items:[
   {...base,id:'drift',status:'inputs_changed',diagnostics:{inputs:['corpus','dependencies'],
     dependencies:{added:1,removed:0,updated:2}}},
   {...base,id:'different',status:'mismatch',diagnostics:{trials:[{
     case_id:'q2',repeat:2,executor:{selection:'reordered',coverage:[0.5,1]},delta:[0,0.5]
   }]}}
 ]});
 render(<RetrievalExperiments runId="project" readOnly={false}/>);
 fireEvent.click(screen.getByText('Retrieval experiments'));
 expect(await screen.findByText(/Evidence corpus/)).toBeTruthy();
 expect(screen.getByText(/1 added, 0 removed, 2 version changes/)).toBeTruthy();
 expect(screen.getByText(/q2 · Repeat 2/)).toBeTruthy();
 expect(screen.getByText(/Evidence reordered/)).toBeTruthy();
 expect(screen.getByText(/50.0% → 100.0%/)).toBeTruthy();
});

it('loads verified quotations on demand even for older mismatches',async()=>{
 vi.mocked(researchApi.retrievalHistory).mockResolvedValue({items:[
   {id:'replay',parent:'old',started:1,repeats:1,status:'mismatch'}
 ]});
 vi.mocked(researchApi.evidenceDiff).mockResolvedValue({
   original:'old',replay:'replay',corpus:'abc',cases:[{id:'q',question:'How?'}],
   evidence:[{case_id:'q',repeat:1,method:'executor',id:'e',source_id:'s',page:4,title:'Test paper',
     change:'moved',before:3,after:1,quote:'Source quotation',context:'Before. Source quotation. After.'}]
 });
 render(<RetrievalExperiments runId="project" readOnly={false}/>);
 fireEvent.click(screen.getByText('Retrieval experiments'));
 const load=await screen.findByText('Inspect evidence changes');
 expect(researchApi.evidenceDiff).not.toHaveBeenCalled();
 fireEvent.click(load);
 expect(await screen.findByText('Source quotation')).toBeTruthy();
 expect(screen.getByText(/Test paper · Page 4/)).toBeTruthy();
 expect(screen.getByText(/Rank 3 → 1/)).toBeTruthy();
 expect(screen.getByText('Download evidence diff (JSON)')).toBeTruthy();
 expect(researchApi.evidenceDiff).toHaveBeenCalledWith('project','replay');
});
