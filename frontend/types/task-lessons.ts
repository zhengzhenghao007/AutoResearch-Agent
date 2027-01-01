export interface LessonReview {
  advice: string;
  conditions: string;
  failure: string;
  reviewer: string;
  approved: boolean;
  days: number;
}

export interface TaskLesson extends LessonReview {
  id: string;
  task_id: string;
  question: string;
  outcome: string;
  source_sha256: string;
  created_at: string;
  expires_at: string;
}
