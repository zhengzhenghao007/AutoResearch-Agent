from typing import Any

from agents.llm_reader import LLMReaderAgent
from agents.reflection import ReflectionAgent
from agents.reviewer import ReviewerAgent
from services.pipeline_trace import TraceCollector


class ReaderPipeline:
    """
    Coordinate paper reading, review, reflection, and retry.

    The pipeline performs the following process:

    1. Analyze the supplied paper.
    2. Review the generated analysis.
    3. Return immediately when the review is approved.
    4. Generate reflection feedback when the review fails.
    5. Analyze the paper again using the reflection feedback.
    6. Stop when approved or when the retry limit is reached.
    """

    def __init__(
        self,
        reader: LLMReaderAgent | None = None,
        reviewer: ReviewerAgent | None = None,
        reflection_agent: ReflectionAgent | None = None,
        max_retries: int = 2,
    ) -> None:
        if max_retries < 0:
            raise ValueError(
                "max_retries must be greater than or equal to 0."
            )

        self.reader = reader or LLMReaderAgent()
        self.reviewer = reviewer or ReviewerAgent()
        self.reflection_agent = (
            reflection_agent or ReflectionAgent()
        )
        self.max_retries = max_retries

    def run(
        self,
        title: str,
        abstract: str,
        extracted_text: str,
        trace: TraceCollector | None = None,
    ) -> dict[str, Any]:
        """
        Run the complete reader improvement pipeline.

        Args:
            title:
                Paper title.

            abstract:
                Paper abstract.

            extracted_text:
                Text extracted from the paper PDF.

        Returns:
            A dictionary containing the final analysis, review,
            reflections, attempt history, and pipeline statistics.
        """

        if not title.strip():
            raise ValueError("Paper title cannot be empty.")

        if not abstract.strip() and not extracted_text.strip():
            raise ValueError(
                "At least one of abstract or extracted_text "
                "must contain paper content."
            )

        trace = trace or TraceCollector()

        attempts: list[dict[str, Any]] = []
        reflections: list[dict[str, Any]] = []

        reflection_instructions: dict[str, Any] | None = None

        final_analysis: dict[str, Any] | None = None
        final_review: dict[str, Any] | None = None

        total_input_tokens = 0
        total_output_tokens = 0
        total_tokens = 0
        total_elapsed_seconds = 0.0

        maximum_attempts = self.max_retries + 1

        for attempt_number in range(1, maximum_attempts + 1):
            print(
                f"\n[ReaderPipeline] Reading attempt "
                f"{attempt_number}/{maximum_attempts}"
            )

            reader_inputs = {
                "title": title,
                "abstract": abstract,
                "extracted_text": extracted_text,
                "reflection_instructions": reflection_instructions,
            }
            system_prompt = user_prompt = None
            try:
                system_prompt, user_prompt = self._reader_prompts(
                    title, abstract, extracted_text, reflection_instructions
                )
                analysis = self.reader.analyze(
                    title=title,
                    abstract=abstract,
                    extracted_text=extracted_text,
                    reflection_instructions=reflection_instructions,
                )
            except Exception as error:
                trace.record("reader_analysis", attempt=attempt_number,
                             status="failed", inputs=reader_inputs,
                             system_prompt=system_prompt, user_prompt=user_prompt,
                             error=error)
                raise

            analysis_metadata = analysis.get("metadata", {}) or {}
            trace.record(
                "reader_analysis", attempt=attempt_number, inputs=reader_inputs,
                system_prompt=system_prompt, user_prompt=user_prompt,
                raw_response=analysis_metadata.get("raw_response"),
                output=analysis_metadata.get("structured_analysis", analysis),
                metadata={key: value for key, value in analysis_metadata.items()
                          if key not in {"raw_response", "structured_analysis"}},
            )

            print(
                f"[ReaderPipeline] Reviewing attempt "
                f"{attempt_number}..."
            )

            try:
                review = self.reviewer.review(analysis)
            except Exception as error:
                trace.record("review", attempt=attempt_number, status="failed",
                             inputs={"analysis": analysis}, error=error)
                raise
            trace.record("review", attempt=attempt_number,
                         inputs={"analysis": analysis}, output=review)

            attempt_record = {
                "attempt_number": attempt_number,
                "analysis": analysis,
                "review": review,
                "reflection_applied": (
                    reflection_instructions is not None
                ),
            }

            attempts.append(attempt_record)

            final_analysis = analysis
            final_review = review

            input_tokens = int(
                analysis.get("input_tokens", 0) or 0
            )

            output_tokens = int(
                analysis.get("output_tokens", 0) or 0
            )

            analysis_metadata = (
                analysis.get("metadata", {}) or {}
            )

            attempt_total_tokens = int(
                analysis_metadata.get(
                    "total_tokens",
                    input_tokens + output_tokens,
                )
                or input_tokens + output_tokens
            )

            elapsed_seconds = float(
                analysis.get(
                    "elapsed_seconds",
                    0.0,
                )
                or 0.0
            )

            total_input_tokens += input_tokens
            total_output_tokens += output_tokens
            total_tokens += attempt_total_tokens
            total_elapsed_seconds += elapsed_seconds

            if review.get("approved", False):
                print(
                    f"[ReaderPipeline] Analysis approved "
                    f"on attempt {attempt_number}."
                )
                break

            if attempt_number >= maximum_attempts:
                print(
                    "[ReaderPipeline] Maximum retry count reached."
                )
                break

            print(
                f"[ReaderPipeline] Attempt {attempt_number} "
                "was not approved."
            )

            print(
                "[ReaderPipeline] Generating reflection feedback..."
            )

            reflection_system_prompt = reflection_user_prompt = None
            try:
                reflection_system_prompt, reflection_user_prompt = self._reflection_prompts(
                    analysis, review
                )
                reflection = self.reflection_agent.reflect(
                    paper_analysis=analysis,
                    review_result=review,
                )
            except Exception as error:
                trace.record("reflection", attempt=attempt_number, status="failed",
                             inputs={"analysis": analysis, "review": review},
                             system_prompt=reflection_system_prompt,
                             user_prompt=reflection_user_prompt, error=error)
                raise

            reflection_metadata = reflection.get("metadata", {}) or {}
            trace.record(
                "reflection", attempt=attempt_number,
                inputs={"analysis": analysis, "review": review},
                system_prompt=reflection_system_prompt,
                user_prompt=reflection_user_prompt,
                raw_response=reflection_metadata.get("raw_response"),
                output={key: value for key, value in reflection.items()
                        if key != "metadata"},
                metadata={key: value for key, value in reflection_metadata.items()
                          if key != "raw_response"},
            )

            reflections.append(reflection)

            reflection_metadata = (
                reflection.get("metadata", {}) or {}
            )

            total_input_tokens += int(
                reflection_metadata.get(
                    "input_tokens",
                    0,
                )
                or 0
            )

            total_output_tokens += int(
                reflection_metadata.get(
                    "output_tokens",
                    0,
                )
                or 0
            )

            total_tokens += int(
                reflection_metadata.get(
                    "total_tokens",
                    0,
                )
                or 0
            )

            total_elapsed_seconds += float(
                reflection_metadata.get(
                    "elapsed_seconds",
                    0.0,
                )
                or 0.0
            )

            should_retry = reflection.get(
                "should_retry",
                True,
            )

            if not should_retry:
                print(
                    "[ReaderPipeline] Reflection decided "
                    "that another attempt is unnecessary."
                )
                break

            reflection_instructions = {
                "critique": reflection.get(
                    "critique",
                    [],
                ),
                "improvement_instructions": reflection.get(
                    "improvement_instructions",
                    [],
                ),
                "focus_fields": reflection.get(
                    "focus_fields",
                    [],
                ),
            }

        approved = bool(
            final_review
            and final_review.get(
                "approved",
                False,
            )
        )

        return {
            "success": approved,
            "approved": approved,
            "attempt_count": len(attempts),
            "retry_count": max(
                len(attempts) - 1,
                0,
            ),
            "max_retries": self.max_retries,
            "final_analysis": final_analysis,
            "final_review": final_review,
            "reflections": reflections,
            "attempts": attempts,
            "trace_id": trace.trace_id,
            "trace": [stage.model_dump(mode="json") for stage in trace.stages],
            "statistics": {
                "total_input_tokens": total_input_tokens,
                "total_output_tokens": total_output_tokens,
                "total_tokens": total_tokens,
                "total_elapsed_seconds": (
                    total_elapsed_seconds
                ),
            },
        }

    def _reader_prompts(self, title, abstract, extracted_text, reflection_instructions):
        system_builder = getattr(self.reader, "_build_system_prompt", None)
        user_builder = getattr(self.reader, "_build_user_prompt", None)
        prepare_text = getattr(self.reader, "_prepare_paper_text", None)
        if not (system_builder and user_builder and prepare_text):
            return None, None
        paper_text = prepare_text(abstract=abstract, extracted_text=extracted_text)
        return system_builder(), user_builder(
            title=title, paper_text=paper_text,
            reflection_instructions=reflection_instructions,
        )

    def _reflection_prompts(self, analysis, review):
        system_builder = getattr(self.reflection_agent, "_build_system_prompt", None)
        user_builder = getattr(self.reflection_agent, "_build_user_prompt", None)
        if not (system_builder and user_builder):
            return None, None
        return system_builder(), user_builder(paper_analysis=analysis, review_result=review)
