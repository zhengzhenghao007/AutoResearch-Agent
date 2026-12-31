import type {RetrievalAttempt,SelectionChange} from '@/types/retrieval-experiment';

const labels:Record<string,string>={
 corpus:'Evidence corpus',sources:'Source manifest',cases:'Questions or scoring criteria',
 config:'Experiment settings',code:'Code or requirements files',dependencies:'Installed dependencies',
 python:'Python version',platform:'Operating system or platform',other:'Other inputs',
 repeats:'Repeats',seconds:'Time limit',evidence_limit:'Evidence limit',template:'Template',
};
const pct=(n:number)=>(100*n).toFixed(1);

function MethodChange({method,change}:{method:string;change:SelectionChange}){
 const metrics=change.metrics?.filter(name=>name!=='lexical_facet_coverage');
 return <div>
   <strong>{method}</strong>
   {change.selection==='reordered' && <p>Evidence reordered</p>}
   {change.selection==='changed' && <p>Evidence selection · {change.added} added, {change.removed} removed</p>}
   {change.coverage && <p>Keyword coverage · {pct(change.coverage[0])}% → {pct(change.coverage[1])}%</p>}
   {!!metrics?.length && <p>Other changed metrics · {metrics.map(m=>m.replaceAll('_',' ')).join(', ')}</p>}
 </div>;
}

export default function ReplayDifferences({attempt}:{attempt:RetrievalAttempt}){
 const info=attempt.diagnostics;
 const dependencies=info?.dependencies;
 if(attempt.status==='inputs_changed') return <section>
   <h5>Inputs changed · Replay stopped before execution</h5>
   {!!info?.inputs?.length && <p>{info.inputs.map(k=>labels[k]??k).join(' · ')}</p>}
   {!!info?.settings?.length && <p>Changed settings · {info.settings.map(k=>labels[k]??k).join(', ')}</p>}
   {dependencies && <p>Dependencies · {dependencies.added} added, {dependencies.removed} removed, {dependencies.updated} version changes</p>}
   <p>Restore the original inputs to replay, or start a new comparison with the current inputs.</p>
 </section>;
 if(!info?.trials?.length) return <p>Replay output differs. No per-trial diagnostics are available.</p>;
 return <details open>
   <summary>Changed trials ({info.trials.length}) · Original → Replay</summary>
   {info.trials.map(t=><section key={t.case_id+':'+t.repeat}>
     <h5>{t.case_id} · Repeat {t.repeat}</h5>
     {t.presence && <p>Trial {t.presence}</p>}
     {t.status && <p>Agent status · {t.status.join(' → ')}</p>}
     {t.baseline && <MethodChange method="Baseline" change={t.baseline}/>}
     {t.executor && <MethodChange method="Agent" change={t.executor}/>}
     {t.delta && <p>Agent minus baseline · {pct(t.delta[0])} → {pct(t.delta[1])} pp</p>}
   </section>)}
 </details>;
}
