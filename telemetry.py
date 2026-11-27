"""Collect per-pipeline LLM usage without inventing token prices."""

from contextvars import ContextVar, Token
from time import perf_counter
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler

_CURRENT_METRICS: ContextVar[dict[str, Any] | None] = ContextVar(
    "leadflow_llm_metrics", default=None
)


class LLMUsageCallback(BaseCallbackHandler):
    def __init__(self, metrics: dict[str, Any]):
        self.metrics = metrics
        self.started: dict[str, float] = {}

    def on_llm_start(self, serialized: dict[str, Any], prompts: list[str], run_id: Any, **kwargs: Any) -> None:
        self.metrics["calls"] += 1
        self.started[str(run_id)] = perf_counter()

    def on_chat_model_start(self, serialized: dict[str, Any], messages: list[list[Any]], run_id: Any, **kwargs: Any) -> None:
        self.metrics["calls"] += 1
        self.started[str(run_id)] = perf_counter()

    def on_llm_end(self, response: Any, run_id: Any, **kwargs: Any) -> None:
        started = self.started.pop(str(run_id), None)
        if started is not None:
            self.metrics["llm_duration_ms"] += round((perf_counter() - started) * 1000)
        usage = (getattr(response, "llm_output", None) or {}).get("token_usage", {})
        generations = getattr(response, "generations", [])
        if generations and generations[0]:
            message = getattr(generations[0][0], "message", None)
            usage = usage or getattr(message, "usage_metadata", None) or {}
        self.metrics["input_tokens"] += int(
            usage.get("input_tokens", usage.get("prompt_tokens", 0)) or 0
        )
        self.metrics["output_tokens"] += int(
            usage.get("output_tokens", usage.get("completion_tokens", 0)) or 0
        )

    def on_llm_error(self, error: BaseException, run_id: Any, **kwargs: Any) -> None:
        started = self.started.pop(str(run_id), None)
        if started is not None:
            self.metrics["llm_duration_ms"] += round((perf_counter() - started) * 1000)
        self.metrics["errors"] += 1


def begin_metrics() -> tuple[dict[str, Any], Token]:
    metrics: dict[str, Any] = {
        "calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "llm_duration_ms": 0,
        "errors": 0,
    }
    return metrics, _CURRENT_METRICS.set(metrics)


def end_metrics(token: Token) -> None:
    _CURRENT_METRICS.reset(token)


def callbacks_for_current_run() -> list[LLMUsageCallback]:
    metrics = _CURRENT_METRICS.get()
    return [LLMUsageCallback(metrics)] if metrics is not None else []
