export type Dimension='problem'|'method'|'dataset'|'metric'|'conditions';
export type Proposal=Partial<Record<Dimension,string>>;
type Passage={id:string;quote:string;page:number;terms:string[]};
export interface NoveltyReport {
 run_id:string;status:'matches'|'no_match'|'insufficient';
 searched:number;excluded:string[];partial:string[];duplicates:number;total:number;
 papers:{source_id:string;title:string;fields:Partial<Record<Dimension,Passage|null>>}[];
}
