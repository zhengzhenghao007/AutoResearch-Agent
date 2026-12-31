# End-to-end tracing and controlled evaluation design

## Intent

Make failures in AutoResearch-Agent's chained LLM and deterministic stages observable from input through final output, and make module changes comparable against a frozen, labeled corpus. This supports finding the earliest stage that introduced or lost information and reduces the chance of attributing random model variation to a code change.

## Goals

- Give each run a stable `trace_id` and each processing step a stage/attempt identity.
- Capture stage input, prompt where applicable, raw model response, parsed/structured output, and output snapshots, including deterministic stages.
- Keep evidence bound to source page and literal quote; expose a source offset when it can be computed reliably.
- Provide structured diffs and error labels: read failure, extraction miss, hallucination, merge conflict, evaluation misclassification, and correction deletion.
- Diagnose a sample by finding the first differing/broken stage and aggregate labeled errors by stage and type.
- Compare baseline and experiment on a frozen annotation manifest. Reuse saved upstream snapshots for downstream-only changes; rerun the full chain for upstream changes with fixed partitions, model settings, and evaluation rules.
- Report precision, recall, hallucination rate, and error-type distribution, with regressions visible by case/category.
- Keep current command/API behavior compatible where practical; do not turn pending annotations or synthetic regression expectations into human accuracy ground truth.

## Non-goals

- No claim that a small or synthetic corpus represents all scientific literature.
- No autonomous relabeling or replacement of human annotations.
- No web UI or external telemetry backend in this change.
- No change to scientific policy or claim-generation behavior merely to improve metrics.

## Constraints and current state

- `ReaderPipeline` chains `LLMReaderAgent`, deterministic `ReviewerAgent`, and `ReflectionAgent` across retries. Reader results retain raw response and structured analysis in metadata, but stage snapshots do not share a run identity.
- `EvidenceExtractor` emits evidence with page and quote, and `review_paper` validates quote location and provenance. The page is the current stable source pointer; offsets need normalization-aware handling.
- The broader evidence workflow assembles paper evidence, reviews the run, synthesizes artifacts, and can apply/replay category revisions. Source identity annotations and revisions are the concrete merge/correction paths relevant to conflict and deletion diagnosis.
- `services.llm_client` exposes raw response and parsed result for structured calls. Error paths may fail before producing a parsed value and should still leave a failure trace.
- `evaluation.evaluate_evidence` already validates a hashed manifest and separates pending from human-reviewed annotations. Its bundled fixtures are mostly synthetic and intentionally do not constitute real-domain ground truth.
- Preserve pre-existing uncommitted workspace artifacts; do not alter their contents.

## Approaches

1. **Shared trace foundation with endpoint coverage.** Add the trace/snapshot/diff/report primitives and wire only the evidence extractor and evaluator. This is smaller but leaves the Reader reflection chain outside the requested end-to-end trace.
2. **End-to-end trace with stage replay.** Use one trace contract across reader analysis/review/reflection/retry and research/evidence workflow acquisition, extraction, review, source identity resolution, synthesis, and category revision/replay paths; add replayable stage snapshots and controlled evaluator comparisons. This best matches the requested chain-level diagnosis, with a wider change and regression surface.

**Selected:** end-to-end trace. The user selected this scope. Snapshots default to run/evaluation artifacts rather than adding them to persisted research records, which avoids changing the public persistence schema and keeps prompt/source copies out of long-lived records. Existing persistence integration can be considered separately if later required.

## Design

### Trace model and storage

- Add a versioned trace contract with `trace_id`, stage name, sequence/attempt, timestamps, status, input/output structured snapshots, prompts, raw response, parsed output, model/config metadata, and error details.
- Create the trace ID once per pipeline run and propagate it through every stage. Add optional trace hooks/collector parameters so callers using agents directly remain compatible.
- Capture successful and failed stages, including deterministic merge/review/revision stages. Ensure secrets such as API keys are never captured. Prompt and source text are sensitive run data; store artifacts locally under an explicit evaluation/run output directory, not in normal logs.
- Serialize snapshots as JSON and identify them by trace/stage IDs; permit replay of saved upstream outputs into downstream-stage evaluation without invoking those upstream LLMs.

### Provenance, diffs, and diagnosis

- Preserve evidence page and exact quotation pointers. Add start/end character offsets only when the exact quote can be located in the original page text; otherwise record the page/quote and an explicit unavailable offset.
- Emit normalized, stable structured diffs for claims/evidence/analysis/artifact fields and identity/revision events, including additions, removals, and changed values between adjacent snapshots. Preserve before/after snapshots around revision replay so removed items can be distinguished from an intentional user correction.
- Validate error labels against the six requested values. A diagnosis record may include multiple labels, stage, record ID, and reviewer/source note; aggregation reports counts and rates by label and stage.
- Provide a deterministic diagnostic routine that scans snapshots in sequence and identifies the earliest stage whose inputs were valid but outputs first diverged from expected/labeled state. Keep human adjudication distinct from automatic heuristics.

### Controlled evaluation

- Extend the manifest/evaluation output without changing the meaning of existing reviewed metrics. Record corpus and implementation hashes, fixed split/partition seed, model parameters, prompt/config hashes, and evaluation-rule version.
- Support a baseline artifact and an experiment artifact. Downstream-only comparisons consume the same saved upstream stage outputs. Upstream changes require a full rerun under the recorded fixed settings.
- Compute category-level and pooled precision/recall, quote-supported hallucination rate on human-reviewed cases, and counts/rates of the six error labels. Pending cases contribute only to explicitly named deterministic regression checks.
- Surface case/category regressions alongside aggregate deltas. A metric improvement alone does not imply acceptance if a slice regresses.
- Keep existing offline evaluator invocation usable; add explicit CLI options for trace output, baseline artifact, replay stage, and experiment artifact as appropriate.

## Validation

- Add unit coverage for trace identity propagation, failure snapshots, JSON round-trip, source pointer offsets, structured diffs, diagnosis ordering, aggregation, replay isolation, and metric edge cases.
- Add end-to-end regression coverage for the Reader retry chain and evidence extraction using deterministic fake clients and the existing fixture manifest.
- Run the relevant test suites and the offline evidence evaluator. No network/model key should be needed for these checks.

## Builder decisions

- Keep trace persistence file-based and opt-in for normal pipeline calls; evaluation commands can always request an output artifact.
- Do not persist prompts or snapshots inside `ResearchRun` by default.
- Use existing category labels for extraction metrics; labels with subjective interpretation (hallucination/error classes) require human annotation to enter accuracy statistics.
- Treat exact source offsets as optional because PDF text normalization can change character positions; page plus literal quote remains authoritative.
