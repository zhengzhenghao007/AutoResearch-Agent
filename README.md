# AutoResearch-Agent

A local-first research workbench for checking claims against papers. Start with a question or a PDF, compare passages across studies, and draft a review with the source pages close at hand. The research assistant can plan a bounded search, record gaps and resume from a checkpoint.

[Quick start](#quick-start) · [Workbench tour](#workbench-tour) · [Reproduce the evaluation](#reproduce-the-evaluation) · [中文使用指南](docs/local-quickstart.md)

![New research workspace with a question field, offline record option and PDF import](docs/images/workbench-home.png)

## Try a real research question

**How does conformal prediction handle missing inputs, perturbations and sparse regions?** The bundled project contains three papers and 262 extracted passages. Each paper addresses a different problem. Use the comparison to find the relevant assumptions, then open a passage to check what the authors actually claim.

[Compare the papers](examples/conformal-prediction/outputs/comparison.md) · [Inspect the extractive draft](examples/conformal-prediction/outputs/draft.md) · [Check sources and licenses](examples/conformal-prediction/README.md)

## Quick start

Use Python 3.11 or 3.12 and Node.js 20.9 or newer. The bundled project runs without a model key or live paper search.

```shell
git clone https://github.com/zhengzhenghao007/AutoResearch-Agent.git
cd AutoResearch-Agent
python -m venv .venv
```

Activate the environment with `source .venv/bin/activate` on macOS/Linux or `.\.venv\Scripts\Activate.ps1` in PowerShell. Install dependencies, add a local copy of the example and start the API.

```shell
python -m pip install -r requirements.txt
npm --prefix frontend ci
python examples/conformal-prediction/reproduce.py --install
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

In a second terminal at the repository root, start the workbench.

```shell
npm --prefix frontend run dev -- --hostname 127.0.0.1 --port 3000
```

Open [localhost](http://127.0.0.1:3000) and select the conformal prediction project under **My projects**. Each `--install` creates a new record. Skip that command to start with your own PDFs.

[Local configuration](docs/local-quickstart.md) · [Authenticated deployment](docs/p5-deployment.md) · [Scanned PDFs and OCR](docs/scanned-pdf.md)

## Workbench tour

### 1. Plan a bounded research task

In **Research assistant**, enter the question and split it into subquestions. The executor tracks steps and budgets. When evidence is missing, review the suggested follow-up search before authorizing an external call. Two consecutive rounds without new usable evidence pause the task.

![Research assistant with the example question and subquestions](docs/images/workbench-assistant.png)

<details>
<summary>Library · inspect imported papers and extraction counts</summary>

![Library for the three-paper example](docs/images/workbench-library.png)

</details>

### 2. Check a quotation in context

In **Reading & evidence**, select a passage and check the surrounding page. A text match alone cannot establish that a quotation supports your claim. Use the blind review queue to record judgments and resolve disagreements.

![Reading workspace for checking a passage against the source](docs/images/workbench-reading.png)

### 3. Compare findings and look for prior work

Read across the columns to compare research problems and methods. **Find similar work** helps identify close precedents. A failed search or an empty result leaves novelty unresolved.

![Side-by-side comparison of the three conformal prediction papers](docs/images/workbench-comparison.png)

### 4. Draft with sources beside the text

Use **Data & figures** to prepare supporting material. In **Writing**, insert quotations, tables or saved figures, then save a revision. Verify the original PDFs and review the interpretation before export.

![Manuscript editor in the example project](docs/images/workbench-writing.png)

## Reproduce the evaluation

The offline experiment asks whether retrieval by subquestion finds more relevant evidence than taking turns across papers. Both methods get **six passages per question**. Run this from the repository root with the virtual environment active and a fresh output directory.

```shell
python -m evaluation.joint_acceptance --output .verification/p10-demo --repeats 3
```

The public run covers five questions over three rounds. Inspect `acceptance.json` and the two run directories to compare decisions, prior-work rankings and evidence packets across the original run and replay.

| Check | What the public example establishes |
|---|---|
| Execution and replay | 15 paired trials and 48 decision steps per run, with matching replay results |
| Related papers · Recall@10 | Independent relevance labels still needed |
| Evidence · Recall@6 | Independent evidence labels still needed |
| Citation support | 50 selected quotations await human review |

**No advantage over the baseline has been established.** For an independent evaluation, freeze the corpus and questions before tuning, collect the three sets of judgments and use `--require-joint-measurement`. A ready report means the metrics can be inspected. It does not certify corpus independence or scientific quality.

[Evaluation commands and label formats](docs/research-agent-four-modules.md#p10-四模块联合验收) · [Research task guide](docs/research-execution.md) · [Development roadmap](docs/roadmap.md)

## Another example · AI video detection

Rebuild the paper and tables from published detector scores using only the Python standard library.

```shell
python examples/video-detection/reproduce.py
```

The example compares average performance with the worst result across five generators. It reanalyzes published measurements without running the detectors.

[Paper](examples/video-detection/paper.md) · [Source table](examples/video-detection/experiment/published_table4.csv) · [Walkthrough](examples/video-detection/case-walkthrough.mp4)

## Scope and limits

- The current experiment runner compares controlled retrieval methods. General-purpose autonomous experimentation and cross-project learning remain planned work.
- Live searches depend on provider availability. Model-assisted reading may send content to a configured provider and incur charges.
- Extraction can miss text or misread column order. Treat drafts as material for human review. Keep traces private because they may include prompts, passages and model responses.

## Developer reference

[Architecture](docs/architecture.md) · [Engineering guide](docs/engineering-guide.md) · [Evaluation fixtures](tests/fixtures/evidence/README.md)

<details>
<summary>Trace a regression or replay a pipeline stage</summary>

The research and evidence workflows can record a shared `trace_id` across processing stages, including document reading, extraction, review, synthesis, category revision and evaluation. Trace snapshots retain prompts, model responses, structured outputs, source locations and stage errors; common credential formats are redacted. JSON artifacts are bounded to 25 MiB. Use snapshots to locate the first failing stage, compare structured outputs, and track the six error labels: read failure, extraction miss, hallucination, merge conflict, evaluation misclassification and correction deletion.

Run the offline synthetic regression corpus and save a complete trace artifact:

```shell
python -m evaluation.evaluate_evidence --trace-output .verification/baseline.json --run-label baseline --split-seed 17
python -m evaluation.evaluate_evidence --trace-output .verification/experiment.json --run-label experiment --split-seed 17
python -m evaluation.compare_traces --baseline .verification/baseline.json --experiment .verification/experiment.json --output .verification/comparison.json
```

The comparison reports precision, recall and hallucination rate only for records marked `human_reviewed`, along with per-record regressions and error-label counts. The shipped seven-record corpus is synthetic and pending human review, so its accuracy metrics are null; its deterministic regression checks are not accuracy measurements. See the [evidence fixture guide](tests/fixtures/evidence/README.md) for provenance requirements and metric definitions.

For a downstream-only change, reuse the baseline snapshots before the stage under test. This example reruns evaluation without repeating upstream reading or extraction:

```shell
python -m evaluation.evaluate_evidence --trace-output .verification/experiment.json --run-label experiment --replay-from .verification/baseline.json --replay-stage evaluation
python -m evaluation.compare_traces --baseline .verification/baseline.json --experiment .verification/experiment.json --output .verification/comparison.json
```

Replay checks that corpus, model settings, prompt and evaluation rules match, and that upstream snapshots are unchanged. For an upstream change, rerun the full evaluator with the same corpus and split seed. The comparison tool reports regressions; it does not establish that a model change is statistically significant.

</details>

## Contributing

Pick a reproducible problem or an open roadmap item. For a citation issue, include the paper identifier, page and affected claim. For a code change, describe the user-visible behavior and include the relevant test or reproduction command in your pull request.

With the virtual environment active and frontend dependencies installed:

```shell
python -m pip install -r requirements-ci.txt
python -m pytest tests -q
npm --prefix frontend test
```

[Open an issue](https://github.com/zhengzhenghao007/AutoResearch-Agent/issues) · [Test and development reference](docs/engineering-guide.md)
