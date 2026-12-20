import {expect,test} from 'vitest';
import {render,screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import QualityReport from '@/components/QualityReport';

test('shows actual zero, signed differences and unavailable scores separately',async()=>{
 render(<QualityReport/>);
 await userEvent.click(screen.getByText('Evidence quality report'));
 const stats=(mean:number|null)=>({mean,questions:mean===null?0:1,observations:mean===null?0:2});
 const empty={baseline:stats(null),executor:stats(null),paired_delta:stats(null)};
 const report={rubric_version:1,snapshot_hash:'a'.repeat(64),summary:{coverage:{baseline:stats(0),executor:stats(.25),paired_delta:stats(.25)},strict_support:empty,recall_at_6:empty}};
 const upload=(data:unknown)=>userEvent.upload(screen.getByLabelText('Score JSON'),new File([JSON.stringify(data)],'score.json',{type:'application/json'}));
 await upload(report);
 expect(await screen.findByText('+25.0 pp')).toBeInTheDocument();
 expect(screen.getByText('0.0%')).toBeInTheDocument();
 expect(screen.getAllByText('Unavailable')).toHaveLength(6);
 await upload({...report,summary:{...report.summary,coverage:{...empty,executor:stats(2)}}});
 expect(await screen.findByRole('alert')).toBeInTheDocument();
 expect(screen.queryByText('+25.0 pp')).toBeNull();
});
