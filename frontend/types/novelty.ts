export type Dimension='problem'|'method'|'dataset'|'metric'|'conditions';
export type Proposal=Partial<Record<Dimension,string>> & {aliases?:string[]};
type Passage={matched_query?:string;id:string;quote:string;page:number;terms:string[]};
export interface Gap {
 proposed:string;status:'insufficient'|'no_match'|'needs_review'|'uncertain'|'overlap'|'hypothesis'|'conflict'|'counterexample';
 direction:string;matched:number;
 references:(Pick<ComparisonNote,'source_id'|'evidence_id'|'verdict'|'note'>&{saved_at:string})[];
}
export interface NoveltyReport {
 gaps?:Partial<Record<Dimension,Gap>>;
 run_id:string;snapshot:string;status:'matches'|'no_match'|'insufficient';
 searched:number;excluded:string[];partial:string[];duplicates:number;total:number;
 papers:{source_id:string;title:string;fields:Partial<Record<Dimension,Passage|null>>}[];
}
export interface ComparisonNote {
 proposal:Proposal;snapshot:string;field:Dimension;source_id:string;evidence_id:string;
 verdict:'overlap'|'difference'|'counterexample'|'uncertain';note:string;
}
export interface SavedNote extends ComparisonNote {title:string;saved_at:string;passage:Passage;stale?:boolean}
export type ObservationBinding={dataset_id:string;proposed:string;baseline:string};
export interface HypothesisPlan {
 binding?:ObservationBinding;
 template?:PairedTemplate;
 proposal:Proposal;snapshot:string;source_id:string;evidence_id:string;
 comparator:string;dataset:string;conditions:string;metric:string;
 direction:'higher'|'lower';margin:number;reason:string;
}
export interface HypothesisVersion {
 revision:number;plan:HypothesisPlan;title:string;passage:Passage;review:string;saved_at:string;stale?:boolean;
}
export type PairedTemplate="paired-mean-v1"|"paired-median-v1";
export type Pairing={template?:PairedTemplate;dataset_id:string;proposed:string;baseline:string;confirmed:boolean};
export interface PlanFeedback {
 linked_review?:{
  task_id:string;status:string;action:string;reason:string;remaining_steps:number;stop_reason:string|null;gaps:string[];
  questions:{question:string;checked:boolean;references:{id:string;source_id:string;page:number;quote:string}[]}[];
 }|null;
 followup?:{token:string;questions:string[];source_sha256:string;budget:{max_steps:number;max_seconds:number;max_evidence:number}};
 run_id:string;revision:number;check_id:string|null;reason:string;
 action:'bind'|'run'|'inspect'|'collect'|'replicate'|'revise'|'review'|'refresh';
 references:(Gap['references'][number]&{field:Dimension})[];
 scientific_validation:'not_assessed';
}
export type PairedResult={
 id:string;started:string;pairing:Pairing;status:'met'|'not_met'|'unresolved'|'timeout'|'failed'|'mismatch'|'worker_changed';
 limits?:{cpu_seconds:number;wall_seconds:number;memory_bytes:number;platform:string};
 failed_stage?:'initial'|'verification';failure_code?:string;
 registered_binding?:ObservationBinding|null;registered_template?:PairedTemplate|null;plan_saved_at?:string|null;
 replay_of?:string;live_data_changed?:boolean;snapshot_sha256?:string;reproduced?:boolean;python?:string;original_python?:string;
 samples:number;unit:string;proposed_mean?:string;baseline_mean?:string;gain?:string;reason?:string;
};
