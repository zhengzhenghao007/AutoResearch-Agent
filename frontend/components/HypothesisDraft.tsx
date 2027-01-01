import {useState} from 'react';
import {researchApi} from '@/lib/research-api';
import type {Proposal,NoveltyReport,PairedTemplate} from '@/types/novelty';

type Props = {proposal?:Proposal; readOnly?:boolean; report: NoveltyReport; onEvidence: (id: string, source: string) => void};

export default function HypothesisDraft({report, onEvidence, proposal, readOnly}: Props) {
  const [reason,setReason] = useState('');
  const [busy,setBusy] = useState(false);
  const [message,setMessage] = useState('');
  const [baseline, setBaseline] = useState('');
  const [comparator, setComparator] = useState('');
  const [template,setTemplate] = useState<PairedTemplate>('paired-mean-v1');
  const statistic = template === 'paired-mean-v1' ? 'Mean' : 'Median';
  const [direction, setDirection] = useState('');
  const [margin, setMargin] = useState('');
  const [metric, setMetric] = useState(report.gaps?.metric?.proposed ?? '');
  const [scope, setScope] = useState(report.gaps?.conditions?.proposed ?? '');
  const [dataset, setDataset] = useState(report.gaps?.dataset?.proposed ?? '');
  const [rejected, setRejected] = useState(false);
  const gaps = Object.values(report.gaps ?? {});
  const method = report.gaps?.method;
  if (report.status !== 'matches' || !method) return null;
  const blockers = gaps.filter(g => g.status === 'counterexample' || g.status === 'conflict');
  if (rejected) return <p>Draft dropped for this view. Saved comparisons are unchanged.</p>;
  if (blockers.length) return <section aria-label="Hypothesis review">
    <h4>Resolve contrary evidence first</h4>
    {blockers.map((gap,index) => <div key={index}>
      <strong>{gap.proposed}</strong>
      {gap.references.map((ref,i) => <p key={i}>
        {ref.verdict} · {ref.note}{' '}
        <button type="button" onClick={() => onEvidence(ref.evidence_id,ref.source_id)}>Inspect cited evidence</button>
      </p>)}
    </div>)}
    <p>Check whether the same conditions apply. Revise the proposal above and search again, or drop this draft.</p>
    <button type="button" onClick={() => setRejected(true)}>Drop this draft</button>
  </section>;
  if (method.status === 'overlap') return <p>Prior method identified. Consider a replication under matched conditions.</p>;
  if (method.status !== 'hypothesis') return null;

  const candidates = report.papers.flatMap(paper => {
    const passage = paper.fields.method;
    const review = method.references.find(r => r.verdict === 'difference' &&
      r.source_id === paper.source_id && r.evidence_id === passage?.id);
    return passage && review ? [{paper, passage, review}] : [];
  });
  if (!candidates.length) return null;
  const {paper, passage, review} = candidates.find(c => c.paper.source_id === baseline) ?? candidates[0];
  const ready = comparator.trim() && comparator.trim().toLowerCase() !== method.proposed.trim().toLowerCase() && metric.trim() && scope.trim() && dataset.trim() && direction &&
    Number.isFinite(Number(margin)) && Number(margin) > 0;
  const delta = direction === 'higher' ? 'proposed score minus baseline score' : 'baseline score minus proposed score';
  const prediction = ready ? [
    'Untested hypothesis · originality unverified',
    'Method: ' + method.proposed,
    'Baseline: ' + comparator.trim() + ' · ' + paper.title + ', p. ' + passage.page,
    'Reviewed difference: ' + review.note,
    'Dataset: ' + dataset.trim() + ' · Conditions: ' + scope.trim(),
    'Statistic: ' + statistic + ' of paired improvements in ' + metric.trim(),
    'Prediction: ' + statistic + ' paired improvement will be at least ' + Number(margin) + ' units.',
    'Decision rule: compute ' + delta + ' per sample under matched conditions. A ' + statistic.toLowerCase() + ' below ' + Number(margin) + ' fails the prediction. Missing or incomparable results remain unresolved.',
    'Source: ' + paper.source_id + ' · Passage: ' + passage.id + ' · Snapshot: ' + report.snapshot
  ].join('\n') : '';
  return <details className="quality-review">
    <summary>Design a falsifiable test</summary>
    <fieldset disabled={busy} onChange={()=>setMessage('')}>
    <p>Choose a reviewed comparison. Verify the baseline method on the original page before testing.</p>
    <label>Comparison paper<select value={paper.source_id} onChange={e => {setBaseline(e.target.value); setComparator('');}}>
      {candidates.map(c => <option key={c.paper.source_id} value={c.paper.source_id}>{c.paper.title}</option>)}
    </select></label>
    <blockquote>{passage.quote}</blockquote>
    <p>{review.note}</p>
    <button type="button" onClick={() => onEvidence(passage.id,paper.source_id)}>Check baseline page {passage.page}</button>
    <label>Baseline method<input maxLength={500} value={comparator} onChange={e => setComparator(e.target.value)}/></label>
    <label>Test dataset<input maxLength={500} value={dataset} onChange={e => setDataset(e.target.value)}/></label>
    <label>Matched conditions<input maxLength={500} value={scope} onChange={e => setScope(e.target.value)}/></label>
    <label>Metric and units<input maxLength={500} value={metric} onChange={e => setMetric(e.target.value)}/></label>
    <label>Planned statistic<select value={template} onChange={e=>setTemplate(e.target.value as PairedTemplate)}>
      <option value="paired-mean-v1">Mean of paired improvements</option>
      <option value="paired-median-v1">Median of paired improvements</option>
    </select></label>
    <p>Saving fixes this statistic for the revision. Change it by saving a new revision.</p>
    <label>Better scores are<select value={direction} onChange={e => setDirection(e.target.value)}>
      <option value="">Choose direction</option><option value="higher">Higher</option><option value="lower">Lower</option>
    </select></label>
    <label>Minimum absolute improvement<input type="number" min="0" step="any" value={margin} onChange={e => setMargin(e.target.value)}/></label>
    {prediction && <><p style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{prediction}</p>
      <a download="hypothesis.txt" href={'data:text/plain;charset=utf-8,' + encodeURIComponent(prediction)}>Download test plan</a></>}
    {prediction && proposal && !readOnly && <>
      <label>Revision reason<input maxLength={500} value={reason} onChange={e=>setReason(e.target.value)}/></label>
      <button type="button" disabled={!reason.trim()} onClick={async()=>{
        setBusy(true);setMessage('');
        try {
          const saved=await researchApi.saveHypothesis(report.run_id,{
            proposal,snapshot:report.snapshot,source_id:paper.source_id,evidence_id:passage.id,
            comparator,dataset,conditions:scope,metric,direction:direction==='higher'?'higher':'lower',
            template,margin:Number(margin),reason
          });
          setMessage('Saved project revision #'+saved.revision+'. Reload test plan history to view it.');
        } catch(e){setMessage(e instanceof Error?e.message:'Check history before retrying.');}
        finally{setBusy(false);}
      }}>Save test plan</button>
    </>}
    {message&&<p role="status">{message}</p>}
    </fieldset>
  </details>;
}
