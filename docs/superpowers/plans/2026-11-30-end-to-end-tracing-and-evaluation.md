# End-to-end Tracing and Controlled Evaluation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a shared end-to-end trace, provenance diagnostics, and controlled baseline/experiment evaluation for AutoResearch-Agent.

**Architecture:** Add versioned JSON trace records and a collector/writer/replay layer, then instrument the reader and evidence workflows with optional collectors. Extend offline evaluation with snapshot replay, structured diffs, error-label aggregation, and comparable reports while preserving the existing human-reviewed metric contract.

**Tech Stack:** Python, Pydantic contracts, pytest, existing `PaperProcessor` and evidence manifest evaluator.

**Spec:** `docs/superpowers/specs/2026-11-30-end-to-end-tracing-and-evaluation-design.md`

## Global Constraints

- Preserve current command/API behavior where practical.
- Do not promote pending annotations or synthetic regression expectations to human accuracy ground truth.
- Do not capture API keys; keep prompt/source snapshots in explicit local artifacts, not normal logs.
- Keep persisted `ResearchRun` schema unchanged by default.
- Preserve pre-existing uncommitted workspace artifacts.
- Use page plus literal quote as authoritative provenance; offsets are optional when normalization prevents reliable location.

## Review Focus

- Failure before structured LLM output exists: persist a failed stage with error details and no fabricated output.
- Empty/large trace payloads and invalid JSON: reject malformed records cleanly and keep artifact loading bounded.
- Duplicate or normalized source quotes: map offsets only to exact source text; never point into a different page.
- Revision replay that intentionally removes/changes claims: preserve before/after diffs and avoid labeling every removal as erroneous.
- Pending-only or zero-denominator evaluation sets: return null accuracy metrics and keep deterministic regressions separate.

---

### Task 1: Trace contracts, collector, persistence, and diff primitives

**Files:**
- Create: `schemas/pipeline_trace.py`
- Create: `services/pipeline_trace.py`
- Test: `tests/test_pipeline_trace.py`

**Interfaces:**
- `TraceStage`: versioned Pydantic model with `trace_id`, `stage_id`, `stage`, `sequence`, optional `attempt`, status, timestamps, inputs, prompts, raw response, structured output, metadata, and error.
- `TraceCollector(trace_id: str | None = None)`: `record(...) -> TraceStage`, `stages -> list[TraceStage]`, and `write(path) -> Path`.
- `load_trace(path) -> TraceCollector` and `structured_diff(before, after) -> list[dict]`.

- [x] **Step 1: Write failing tests** for stable ID propagation, ordered stage recording, success/failure JSON round-trip, secret-key exclusion, and add/remove/change diff output.
- [x] **Step 2: Run** `pytest tests/test_pipeline_trace.py -q`; confirm the new APIs are absent.
- [x] **Step 3: Implement** the versioned contracts, collector, bounded JSON serialization/loading, redaction of credential-like metadata keys, and stable recursive diff.
- [x] **Step 4: Run** `pytest tests/test_pipeline_trace.py -q`; confirm all trace primitives pass.

### Task 2: Instrument Reader analysis, review, reflection, and retries

**Files:**
- Modify: `pipelines/reader_pipeline.py`
- Modify: `agents/llm_reader.py` only if required to expose prompt/raw structured response details cleanly
- Modify: `agents/reflection.py` only if required to expose its prompt/response details cleanly
- Test: `tests/test_reader_pipeline.py` or a focused `tests/test_reader_pipeline_trace.py`

**Interfaces:**
- `ReaderPipeline.run(..., trace: TraceCollector | None = None)` remains backward-compatible; create one collector when omitted and return `trace_id` and JSON-ready `trace` in its result.
- Instrument each `reader_analysis`, `review`, and `reflection` stage with inputs, outputs, attempt number, and LLM prompt/raw/parsed payload where available.

- [x] **Step 1: Write failing tests** asserting one trace ID across attempts, snapshots for analysis/review/reflection, correct attempt ordering, and failed stage capture when an injected component raises.
- [x] **Step 2: Run** the focused Reader trace tests and confirm they fail for missing trace behavior.
- [x] **Step 3: Instrument** each Reader transition without changing retry or approval semantics; capture LLM metadata already available before introducing new agent APIs.
- [x] **Step 4: Run** focused Reader trace tests and `pytest tests/test_reader_pipeline.py tests/test_generated_reader_prose.py -q`.

### Task 3: Instrument evidence and research workflow transformations

**Files:**
- Modify: `services/evidence_extraction.py`
- Modify: `workflow/evidence_workflow.py`
- Modify: `workflow/research_workflow.py` where reader/evidence work is coordinated
- Create or modify: `services/pipeline_trace.py` only if a small workflow adapter is needed
- Test: `tests/test_evidence_pipeline_trace.py`

**Interfaces:**
- Add optional `trace: TraceCollector | None = None` to workflow/extractor entry points without breaking existing call sites.
- Evidence snapshots include source ID, page, literal quote, category, and exact `start_offset`/`end_offset` when the quote can be found verbatim on that page.
- Emit named stages for read/parse, extraction, evidence review, source identity annotation/resolution, synthesis, category revision, and revision replay where those paths are invoked.

- [x] **Step 1: Write failing tests** for page/quote/offset provenance, no offset on normalized-only match, stage sequence through extraction/review, and before/after snapshots around category revision/replay.
- [x] **Step 2: Run** `pytest tests/test_evidence_pipeline_trace.py -q`; confirm trace and offsets are missing.
- [x] **Step 3: Instrument** deterministic and LLM evidence paths, workflow review/synthesis, source identity and revision transformations; preserve existing validation behavior.
- [x] **Step 4: Run** focused trace tests and existing `tests/test_evidence_pipeline.py`, `tests/test_category_revisions.py`, `tests/test_source_identity.py`.

### Task 4: Diagnosis labels, first-error localization, and batch reports

**Files:**
- Modify: `schemas/pipeline_trace.py`
- Modify: `services/pipeline_trace.py`
- Create: `evaluation/trace_diagnostics.py`
- Test: `tests/test_trace_diagnostics.py`

**Interfaces:**
- Error labels are exactly `read_failure`, `extraction_miss`, `hallucination`, `merge_conflict`, `evaluation_misclassification`, and `correction_deletion`.
- `diagnose_trace(stages, expected=None) -> dict` returns earliest implicated stage, adjacent structured diffs, and label evidence without claiming certainty when no expected label/reference is supplied.
- `aggregate_diagnostics(rows) -> dict` counts labels/stages and computes rates only with defined denominators.

- [x] **Step 1: Write failing tests** for each label validation, earliest divergence selection, ambiguous/no-ground-truth output, diff counts, and aggregation with zero denominators.
- [x] **Step 2: Run** `pytest tests/test_trace_diagnostics.py -q` and confirm the diagnostic APIs are absent.
- [x] **Step 3: Implement** deterministic localization from expected snapshots/annotations plus batch grouping; preserve human-adjudicated labels as distinct from heuristic flags.
- [x] **Step 4: Run** `pytest tests/test_trace_diagnostics.py -q`.

### Task 5: Frozen baseline/experiment evaluation and replay

**Files:**
- Modify: `evaluation/evaluate_evidence.py`
- Create: `evaluation/compare_traces.py`
- Test: `tests/test_evidence_evaluation.py`
- Test: `tests/test_trace_comparison.py`
- Modify: `tests/fixtures/evidence/README.md` to document snapshots and metric scope

**Interfaces:**
- Preserve `evaluate(path)` and current CLI defaults; extend with explicit trace-output/replay/baseline/experiment options.
- `compare_runs(baseline, experiment, labels, config) -> dict` reports pooled and category precision/recall, quote-supported hallucination rate on reviewed records, error-label distribution, per-case/category regressions, and hashes/configuration.
- Downstream replay reads the same saved upstream outputs for both runs; full rerun records split seed, model parameters, prompt/config hashes, implementation hash, and evaluation-rule version.

- [x] **Step 1: Write failing tests** for identical-upstream downstream replay, hash/config mismatch, baseline deltas, hallucination denominator, slice regressions, and pending-only metrics remaining null.
- [x] **Step 2: Run** focused evaluator/comparison tests and confirm comparison/replay support is missing.
- [x] **Step 3: Implement** artifact comparison and CLI while retaining existing human-reviewed matching and regression semantics.
- [x] **Step 4: Run** `pytest tests/test_evidence_evaluation.py tests/test_trace_comparison.py -q` and `python -m evaluation.evaluate_evidence`.

### Task 6: End-to-end regression and compatibility pass

**Files:**
- Modify tests only where needed in `tests/test_reader_pipeline_trace.py` and `tests/test_evidence_pipeline_trace.py`
- Modify: `README.md` or focused docs for trace artifact and comparison commands

**Interfaces:**
- Document one reproducible command for trace-producing evaluation and one for baseline/experiment comparison, using synthetic fixtures by default and clearly labeling them as regression-only.

- [x] **Step 1: Add an end-to-end deterministic fake-client test** covering shared trace ID, extraction provenance, review/revision snapshots, export/load, and comparison output.
- [x] **Step 2: Run** the focused test and fix any missing stage transition or incompatible serialization.
- [x] **Step 3: Run** the offline related regression suites (excluding explicitly named live demos that require an API key): 83 passed.
- [x] **Step 4: Inspect** `git diff --check` and `git status --short`; confirmed the source checkout's pre-existing uncommitted files were left untouched.
