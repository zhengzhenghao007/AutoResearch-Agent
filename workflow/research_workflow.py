from pathlib import Path
from typing import Any

from agents.llm_reader import LLMReaderAgent
from agents.planner import PlannerAgent
from agents.reader import ReaderAgent
from agents.reflection import ReflectionAgent
from agents.researcher import ResearcherAgent
from agents.reviewer import ReviewerAgent
from pipelines.reader_pipeline import ReaderPipeline
from tools.pdf_reader import download_pdf, extract_text_from_pdf
from services.pipeline_trace import TraceCollector


class ResearchWorkflow:
    """
    Coordinate the complete academic research workflow.

    Reader modes:

    rule
        Use the deterministic rule-based reader.

    llm
        Use the LLM ReaderPipeline.
        Any LLM or pipeline error stops the workflow.

    auto
        Use the LLM ReaderPipeline first.
        Fall back to the rule-based reader when the pipeline fails.
    """

    VALID_READER_MODES = {
        "rule",
        "llm",
        "auto",
    }

    def __init__(
        self,
        reader_mode: str = "auto",
        max_reader_retries: int = 2,
    ) -> None:
        if reader_mode not in self.VALID_READER_MODES:
            valid_modes = ", ".join(
                sorted(self.VALID_READER_MODES)
            )
            raise ValueError(
                f"Invalid reader mode: {reader_mode}. "
                f"Valid modes are: {valid_modes}."
            )

        if max_reader_retries < 0:
            raise ValueError(
                "max_reader_retries must be greater than "
                "or equal to 0."
            )

        self.reader_mode = reader_mode
        self.max_reader_retries = max_reader_retries

        self.planner = PlannerAgent()
        self.researcher = ResearcherAgent()
        self.rule_reader = ReaderAgent()
        self.rule_reviewer = ReviewerAgent()

        self.reader_pipeline: ReaderPipeline | None = None
        self.pipeline_initialization_error: Exception | None = None

        if self.reader_mode in {
            "llm",
            "auto",
        }:
            try:
                llm_reader = LLMReaderAgent()
                reviewer = ReviewerAgent()
                reflection_agent = ReflectionAgent()

                self.reader_pipeline = ReaderPipeline(
                    reader=llm_reader,
                    reviewer=reviewer,
                    reflection_agent=reflection_agent,
                    max_retries=self.max_reader_retries,
                )
            except Exception as error:
                self.pipeline_initialization_error = error

                if self.reader_mode == "llm":
                    raise RuntimeError(
                        "Failed to initialize ReaderPipeline."
                    ) from error

                print(
                    "ReaderPipeline initialization failed: "
                    f"{error}"
                )
                print(
                    "The workflow will use the "
                    "rule-based reader."
                )

    @staticmethod
    def create_safe_filename(
        title: str,
    ) -> str:
        """
        Convert a paper title into a safe PDF filename.
        """
        safe_characters = []

        for character in title:
            if (
                character.isalnum()
                or character in {
                    " ",
                    "_",
                    "-",
                }
            ):
                safe_characters.append(character)

        safe_title = "".join(
            safe_characters
        ).strip()

        safe_title = safe_title.replace(
            " ",
            "_",
        )

        if not safe_title:
            safe_title = "paper"

        return f"{safe_title[:80]}.pdf"

    def search(
        self,
        topic: str,
        max_results: int = 5,
    ) -> dict[str, Any]:
        """
        Create a research plan and search for relevant papers.

        This method only performs planning and paper search.
        It does not download or analyze a paper.
        """
        cleaned_topic = topic.strip()

        if not cleaned_topic:
            raise ValueError(
                "Research topic cannot be empty."
            )

        if max_results < 1:
            raise ValueError(
                "max_results must be at least 1."
            )

        print("Creating research plan...")
        plan = self.planner.plan(cleaned_topic)

        print("Searching arXiv papers...")
        papers = self.researcher.search_papers(
            research_topic=cleaned_topic,
            max_results=max_results,
        )

        return {
            "topic": cleaned_topic,
            "plan": plan,
            "papers": papers,
        }

    def analyze_selected_paper(
        self,
        topic: str,
        plan: object,
        papers: list[dict[str, Any]],
        selected_index: int,
        max_pages: int = 5,
        trace: TraceCollector | None = None,
    ) -> dict[str, Any]:
        """
        Download and analyze one selected paper.

        selected_index uses zero-based indexing.

        For example:
            selected_index=0 selects the first paper.
            selected_index=1 selects the second paper.
        """
        cleaned_topic = topic.strip()

        if not cleaned_topic:
            raise ValueError(
                "Research topic cannot be empty."
            )

        if max_pages < 1:
            raise ValueError(
                "max_pages must be at least 1."
            )

        if not papers:
            raise ValueError(
                "No papers are available for analysis."
            )

        if selected_index < 0:
            raise IndexError(
                "Selected paper index is out of range."
            )

        if selected_index >= len(papers):
            raise IndexError(
                "Selected paper index is out of range."
            )

        selected_paper = papers[selected_index]
        trace = trace or TraceCollector()

        required_fields = {
            "title",
            "summary",
            "pdf_url",
        }

        missing_fields = [
            field
            for field in required_fields
            if not selected_paper.get(field)
        ]

        if missing_fields:
            missing_text = ", ".join(
                sorted(missing_fields)
            )
            raise ValueError(
                "Selected paper is missing required fields: "
                f"{missing_text}."
            )

        result: dict[str, Any] = {
            "topic": cleaned_topic,
            "reader_mode": self.reader_mode,
            "max_reader_retries": self.max_reader_retries,
            "plan": plan,
            "papers": papers,
            "selected_index": selected_index,
            "selected_paper": selected_paper,
            "pdf_path": None,
            "extracted_text": "",
            "analysis": None,
            "review": None,
            "reader_pipeline": None,
            "used_fallback": False,
        }

        filename = self.create_safe_filename(
            selected_paper["title"]
        )

        print(
            "Downloading paper: "
            f"{selected_paper['title']}"
        )

        try:
            pdf_path = download_pdf(
                pdf_url=selected_paper["pdf_url"],
                filename=filename,
            )
        except Exception as error:
            trace.record("paper_download", status="failed",
                         inputs={"pdf_url": selected_paper["pdf_url"],
                                 "title": selected_paper["title"]}, error=error)
            raise
        trace.record("paper_download", inputs={"pdf_url": selected_paper["pdf_url"],
                     "title": selected_paper["title"]}, output={"pdf_path": str(pdf_path)})

        print(
            f"Reading the first {max_pages} pages..."
        )

        try:
            extracted_text = extract_text_from_pdf(
                pdf_path=pdf_path,
                max_pages=max_pages,
            )
        except Exception as error:
            trace.record("read_parse", status="failed", inputs={"pdf_path": str(pdf_path),
                         "max_pages": max_pages}, error=error)
            raise
        trace.record("read_parse", inputs={"pdf_path": str(pdf_path), "max_pages": max_pages},
                     output={"extracted_text": extracted_text})

        paper_result = self.analyze_paper(
            title=selected_paper["title"],
            abstract=selected_paper["summary"],
            extracted_text=extracted_text,
            trace=trace,
        )

        result["pdf_path"] = str(
            Path(pdf_path)
        )
        result["extracted_text"] = extracted_text
        result["analysis"] = paper_result["analysis"]
        result["review"] = paper_result["review"]
        result["reader_pipeline"] = paper_result.get(
            "pipeline_result"
        )
        result["used_fallback"] = paper_result.get(
            "used_fallback",
            False,
        )
        result["trace_id"] = trace.trace_id
        result["trace"] = [stage.model_dump(mode="json") for stage in trace.stages]

        if "pipeline_error" in paper_result:
            result["pipeline_error"] = paper_result[
                "pipeline_error"
            ]

        return result

    def analyze_paper(
        self,
        title: str,
        abstract: str,
        extracted_text: str,
        trace: TraceCollector | None = None,
    ) -> dict[str, Any]:
        """
        Analyze one paper using the configured reader mode.
        """
        trace = trace or TraceCollector()
        if self.reader_mode == "rule":
            return self._run_rule_reader(
                title=title,
                abstract=abstract,
                extracted_text=extracted_text,
                trace=trace,
            )

        if self.reader_pipeline is None:
            if self.reader_mode == "llm":
                raise RuntimeError(
                    "ReaderPipeline is unavailable."
                )

            print(
                "ReaderPipeline is unavailable. "
                "Using Rule-Based Reader..."
            )

            return self._run_rule_reader(
                title=title,
                abstract=abstract,
                extracted_text=extracted_text,
                trace=trace,
            )

        try:
            print(
                "Analyzing paper with ReaderPipeline..."
            )

            pipeline_result = self.reader_pipeline.run(
                title=title,
                abstract=abstract,
                extracted_text=extracted_text,
                trace=trace,
            )

            final_analysis = pipeline_result.get(
                "final_analysis"
            )
            final_review = pipeline_result.get(
                "final_review"
            )

            if final_analysis is None:
                raise RuntimeError(
                    "ReaderPipeline returned no final analysis."
                )

            if final_review is None:
                raise RuntimeError(
                    "ReaderPipeline returned no final review."
                )

            return {
                "analysis": final_analysis,
                "review": final_review,
                "pipeline_result": pipeline_result,
                "used_fallback": False,
            }

        except Exception as error:
            if self.reader_mode == "llm":
                raise RuntimeError(
                    "ReaderPipeline failed."
                ) from error

            print(
                "ReaderPipeline failed: "
                f"{error}"
            )
            print(
                "Falling back to Rule-Based Reader..."
            )

            fallback_result = self._run_rule_reader(
                title=title,
                abstract=abstract,
                extracted_text=extracted_text,
                trace=trace,
            )
            fallback_result["pipeline_error"] = str(
                error
            )

            return fallback_result

    def _run_rule_reader(
        self,
        title: str,
        abstract: str,
        extracted_text: str,
        trace: TraceCollector | None = None,
    ) -> dict[str, Any]:
        """
        Run the deterministic reader and reviewer.
        """
        print(
            "Analyzing paper with Rule-Based Reader..."
        )

        trace = trace or TraceCollector()
        inputs = {"title": title, "abstract": abstract, "extracted_text": extracted_text}
        try:
            analysis = self.rule_reader.analyze(
                title=title,
                abstract=abstract,
                extracted_text=extracted_text,
            )
        except Exception as error:
            trace.record("rule_analysis", status="failed", inputs=inputs, error=error)
            raise
        trace.record("rule_analysis", inputs=inputs, output=analysis)

        print(
            "Reviewing Rule-Based Reader analysis..."
        )

        try:
            review = self.rule_reviewer.review(analysis)
        except Exception as error:
            trace.record("rule_review", status="failed", inputs={"analysis": analysis}, error=error)
            raise
        trace.record("rule_review", inputs={"analysis": analysis}, output=review)

        return {
            "analysis": analysis,
            "review": review,
            "pipeline_result": None,
            "used_fallback": (
                self.reader_mode == "auto"
            ),
            "trace_id": trace.trace_id,
            "trace": [stage.model_dump(mode="json") for stage in trace.stages],
        }

    def run(
        self,
        topic: str,
        max_results: int = 3,
        max_pages: int = 5,
    ) -> dict[str, Any]:
        """
        Run the legacy workflow.

        This method keeps compatibility with existing code and tests.
        It automatically analyzes the first search result.
        """
        search_result = self.search(
            topic=topic,
            max_results=max_results,
        )

        papers = search_result["papers"]

        if not papers:
            return {
                "topic": search_result["topic"],
                "reader_mode": self.reader_mode,
                "max_reader_retries": self.max_reader_retries,
                "plan": search_result["plan"],
                "papers": [],
                "selected_index": None,
                "selected_paper": None,
                "pdf_path": None,
                "extracted_text": "",
                "analysis": None,
                "review": None,
                "reader_pipeline": None,
                "used_fallback": False,
            }

        return self.analyze_selected_paper(
            topic=search_result["topic"],
            plan=search_result["plan"],
            papers=papers,
            selected_index=0,
            max_pages=max_pages,
        )
