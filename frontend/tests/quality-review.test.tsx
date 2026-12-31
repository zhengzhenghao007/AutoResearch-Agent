import {expect,test,vi} from 'vitest';
import {render,screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import QualityReview from '@/components/QualityReview';

const item={uid:'a'.repeat(64),question:'Why?',subquestions:[],source_id:'s',page:1,quote:'Source text',reviewer:null,reason:null,verdict:null};
const packet={rubric_version:1,corpus_sha256:'b'.repeat(64),snapshot_hash:'c'.repeat(64),items:[item]};
const file=(data:unknown)=>new File([JSON.stringify(data)],'review.json',{type:'application/json'});
test.each([false,true])('reviews locally with pair binding %s',async(bound)=>{
 render(<QualityReview papers={[]}/>);
 await userEvent.click(screen.getByText('Blind evidence review'));
 await userEvent.upload(screen.getByLabelText('Review packet'),file(packet));
 expect(await screen.findByText('Why?')).toBeInTheDocument();
 const pair='e'.repeat(64);
 if(bound){
  await userEvent.upload(screen.getByLabelText(/Dispute audit/),file({
    review_pair:pair,snapshot_hash:packet.snapshot_hash,audit:[{uid:item.uid,status:'disputed'}]
  }));
  expect(await screen.findByText(/0 of 1 reviewed.*Disputes/)).toBeInTheDocument();
 }
 expect(screen.getByText(/Source page unavailable/)).toBeInTheDocument();
 await userEvent.selectOptions(screen.getByLabelText('Verdict'),'support');
 expect(screen.getByRole('button',{name:'Export review'})).toBeDisabled();
 await userEvent.type(screen.getByLabelText('Reviewer'),'A');
 await userEvent.type(screen.getByLabelText('Reason'),'Checked');
 expect(screen.getByText(/1 of 1 reviewed/)).toBeInTheDocument();
 const create=vi.fn<(blob:Blob)=>string>(()=>'blob:review');
 const click=vi.spyOn(HTMLAnchorElement.prototype,'click').mockImplementation(()=>{});
 const original=URL.createObjectURL;
 try{
  URL.createObjectURL=create;
  await userEvent.click(screen.getByRole('button',{name:'Export review'}));
  expect(click).toHaveBeenCalledOnce();
  const reader=new FileReader();
  const text=new Promise<string>(resolve=>{reader.onload=()=>resolve(String(reader.result));});
  reader.readAsText(create.mock.calls[0][0]);
  expect(JSON.parse(await text)).toEqual({...packet,...(bound?{review_pair:pair}:{}),items:[{...item,reviewer:'A',verdict:'support',reason:'Checked'}]});
 }finally{URL.createObjectURL=original;click.mockRestore();}
});
test('rejects invalid packet',async()=>{
 render(<QualityReview papers={[]}/>);
 await userEvent.click(screen.getByText('Blind evidence review'));
 await userEvent.upload(screen.getByLabelText('Review packet'),file({items:[{}]}));
 expect(await screen.findByRole('alert')).toHaveTextContent('Invalid');
});
test('loads only disputed items for adjudication',async()=>{
 render(<QualityReview papers={[]}/>);
 await userEvent.click(screen.getByText('Blind evidence review'));
 const second={...item,uid:'d'.repeat(64),question:'What?'};
 await userEvent.upload(screen.getByLabelText('Review packet'),file({...packet,items:[item,second]}));
 await userEvent.upload(await screen.findByLabelText(/Dispute audit/),file({audit:[
  {uid:item.uid,status:'agreed'},{uid:second.uid,status:'disputed'}]}));
 expect(await screen.findByText('What?')).toBeInTheDocument();
 expect(screen.queryByText('Why?')).toBeNull();
});
