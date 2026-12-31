import {render,screen,fireEvent} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import ReportArchive from '@/components/ReportArchive';
import {researchApi} from '@/lib/research-api';

vi.mock('@/lib/research-api',()=>({researchApi:{reportIndex:vi.fn(),reviewDecisions:vi.fn()}}));

it('pages through archived reports and only requests votes on demand',async()=>{
 const report={id:'one',revision:'merged',baseline:'old',candidate:'new',created:1,allowed_drop:0,
   status:'pass' as const,before:1,after:1,delta:0};
 const merge={first:'a',second:'b',agreed:1,resolved:1,pending:0};
 vi.mocked(researchApi.reportIndex).mockResolvedValueOnce({items:[{report,merge}],next_cursor:5})
   .mockResolvedValueOnce({items:[{report:{...report,id:'two',revision:'single'},merge:null}],next_cursor:null});
 const vote={verdict:'support',reviewer:'Judge',reason:'Verified in context'};
 vi.mocked(researchApi.reviewDecisions).mockResolvedValue({items:[{
   uid:'x',question:'Why?',source_id:'s',page:4,quote:'Source text',
   first:{...vote,reviewer:'A'},second:{...vote,reviewer:'B',verdict:'partial'},decision:vote
 }]});
 render(<ReportArchive runId="p"/>);
 expect(researchApi.reportIndex).not.toHaveBeenCalled();
 fireEvent.click(screen.getByText('Project comparison reports'));
 fireEvent.click(await screen.findByText('Load older reports'));
 expect(await screen.findByText(/Imported review/)).toBeTruthy();
 expect(researchApi.reportIndex).toHaveBeenLastCalledWith('p',5);
 expect(researchApi.reviewDecisions).not.toHaveBeenCalled();
 fireEvent.click(screen.getByText('View adjudications'));
 expect(await screen.findByText('Source text')).toBeTruthy();
 expect(researchApi.reviewDecisions).toHaveBeenCalledWith('p','pool-old-new','merged');
});
