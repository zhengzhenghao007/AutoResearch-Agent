import {useState, type FormEvent} from 'react';
import {researchApi} from '@/lib/research-api';
import type {ResearchTask} from '@/types/research-tasks';
import type {TaskLesson} from '@/types/task-lessons';

export default function TaskLessons({task, locked}: {task: ResearchTask; locked: boolean}) {
  const [items, setItems] = useState<TaskLesson[] | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const finished = ['completed', 'incomplete', 'failed'].includes(task.status);

  async function update(operation: () => Promise<TaskLesson[]>) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      setItems(await operation());
    } catch {
      setItems(null);
      setError('Could not confirm project lessons. Refresh the task and check saved lessons before retrying.');
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (locked || !finished) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    const value = (key: string) => String(fields.get(key) ?? '').trim();
    void update(async () => {
      await researchApi.saveLesson(task.run_id, task.id, {
        advice: value('advice'), conditions: value('conditions'), failure: value('failure'),
        reviewer: value('reviewer'), days: Number(value('days')), approved: fields.has('approved')
      });
      form.reset();
      return researchApi.lessons(task.run_id, task.id);
    });
  }

  return <details className="research-advanced task-lessons">
    <summary>Project lessons</summary>
    <p>Reviewed notes for this question, workflow and source snapshot. Use them to plan your next step. They are not citations.</p>
    <button type="button" disabled={busy} onClick={() => void update(() => researchApi.lessons(task.run_id, task.id))}>
      Check saved lessons
    </button>
    {busy && <p role="status">Checking lessons…</p>}
    {error && <p role="alert">{error}</p>}
    {items?.length === 0 && <p>No matching lessons.</p>}
    {items?.map(item => <article key={item.id}>
      <h4>{item.advice}</h4>
      <p>Applies when {item.conditions}</p>
      {item.failure && <p>Previous issue: {item.failure}</p>}
      <p className="research-meta">Reviewed by {item.reviewer} · expires {new Date(item.expires_at).toLocaleDateString()} · {item.outcome} task {item.task_id}</p>
      <button type="button" disabled={locked || busy} onClick={() => void update(async () => {
        await researchApi.withdrawLesson(task.run_id, item.task_id, item.id);
        return researchApi.lessons(task.run_id, task.id);
      })}>Withdraw lesson</button>
    </article>)}
    {finished && !locked && <form onSubmit={submit}>
      <fieldset disabled={busy}>
        <legend>Record a reviewed lesson</legend>
        <label>What should change next time?<textarea name="advice" required maxLength={800}/></label>
        <label>When does it apply?<input name="conditions" required maxLength={400}/></label>
        <label>Previous issue<input name="failure" required={task.status !== 'completed'} maxLength={400}/></label>
        <label>Reviewer<input name="reviewer" required maxLength={100}/></label>
        <label>Valid for (days)<input name="days" type="number" min={1} max={365} required defaultValue={30}/></label>
        <label className="lesson-confirm"><input type="checkbox" name="approved" required/> I reviewed this task and approve reuse within this project.</label>
        <button type="submit">Save reviewed lesson</button>
      </fieldset>
    </form>}
  </details>;
}
