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
