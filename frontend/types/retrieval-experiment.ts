type Selection = {metrics:{lexical_facet_coverage:number}};
export type RetrievalAttempt = {
 id:string; parent:string|null; started:number; status:string; repeats:number;
 pairs?:Array<{case_id:string; repeat:number; executor_status:string; lexical_delta:number;
               baseline:Selection; executor:Selection}>;
};
