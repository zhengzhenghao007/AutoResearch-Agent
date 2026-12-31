type Selection = {metrics:{lexical_facet_coverage:number}};
export type ProjectQuestion = {question:string;subquestions:string[];keywords:string[]};
export type RetrievalAttempt = {
 diagnostics?:ReplayDiagnostics;
 id:string; parent:string|null; started:number; status:string; repeats:number;
 corpus?:string; raw_sha256?:string; case?:{question:string;subquestions:string[]}|null;
 cases?:Array<{id:string;question:string;subquestions:string[];facets:string[][]}>;
 pairs?:Array<{case_id:string; repeat:number; executor_status:string; lexical_delta:number;
               baseline:Selection; executor:Selection}>;
};

export type ReviewComparison = {
 review_pair:string; snapshot_hash:string;
 audit:Array<{uid:string;status:'agreed'|'disputed'|'pending'}>;
};
export type ExperimentReview = {
 merge?:{first:string;second:string;agreed:number;resolved:number;pending:number};
 id:string; created:number; snapshot_hash:string; reviewed:number; total:number;
 rows:Array<{version?:'reference'|'candidate';case_id:string;repeat:number;method:string;unique:number;reviewed:number;
   unclear:number;coverage:number|null;strict_support:number|null}>;
};

export type AttemptComparison =
 | {status:'insufficient';delta:null;missing:Array<{
     version:'old'|'new';case_id:string;repeat:number;reviewed:number;unique:number;
     reason:'empty'|'unreviewed'|'unclear'
   }>}
 | {status:'pass'|'regression';delta:number;before:number;after:number};

export type SavedComparison = AttemptComparison & {
 id:string;created:number;revision:string;baseline:string;candidate:string;allowed_drop:number;
};

export type ArchivedReport={report:SavedComparison;merge:ExperimentReview['merge']|null};
type ReviewVote={reviewer:string;verdict:string;reason:string};
export type ReviewDecision={
 uid:string;question:string;source_id:string;page:number;quote:string;
 first:ReviewVote;second:ReviewVote;decision:ReviewVote;
};

export type SelectionChange={
 selection?:'changed'|'reordered';added?:number;removed?:number;
 metrics?:string[];coverage?:[number,number];
};
export type ReplayDiagnostics={
 inputs?:string[];settings?:string[];dependencies?:{added:number;removed:number;updated:number};
 trials?:Array<{case_id:string;repeat:number;presence?:'added'|'removed';status?:[string,string];
   baseline?:SelectionChange;executor?:SelectionChange;delta?:[number,number]}>;
};

export type EvidenceDiff={
 original:string;replay:string;corpus:string;cases:Array<{id:string;question:string}>;
 evidence:Array<{case_id:string;repeat:number;method:'baseline'|'executor';id:string;
   source_id:string;title:string;page:number;quote:string;context:string;
   change:'added'|'removed'|'moved';before:number|null;after:number|null}>;
};
