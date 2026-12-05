"""LLM integration with strict response validation and deterministic fallback."""

from dataclasses import dataclass
import json
import logging
import os
from threading import Lock
from collections.abc import Callable, Mapping
from numbers import Real
from typing import Any
from urllib import request


DEFAULT_BASE_URL = "https://factchat-cloud.mindlogic.ai/v1/gateway"
DEFAULT_MODEL = "gpt-5.6-luna"
REQUEST_TIMEOUT = 30
LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class LLMResult:
    summary: str
    team_a_evaluation: str
    team_b_evaluation: str
    risks: list[str]
    confidence: float
    trade_player_ids: list[str]
    used_fallback: bool


class LLMClient:
    """Call an OpenAI-compatible endpoint or return a rule-based evaluation."""

    def __init__(self, post: Callable[[Mapping[str, Any]], Any] | None = None):
        self._post = post or self._default_post
        self._metrics_lock = Lock()
        self._metrics = {
            "llm_calls": 0,
            "llm_failures": 0,
            "validation_rejections": 0,
            "fallbacks": 0,
        }
        self._pending_metrics = dict(self._metrics)

    @property
    def metrics(self) -> dict[str, int]:
        with self._metrics_lock:
            return dict(self._metrics)

    def _increment_metric(self, name: str) -> None:
        with self._metrics_lock:
            self._metrics[name] += 1
            self._pending_metrics[name] += 1

    def consume_metrics(self) -> dict[str, int]:
        """Atomically drain request deltas without resetting total metrics."""

        with self._metrics_lock:
            delta = dict(self._pending_metrics)
            self._pending_metrics = {name: 0 for name in self._metrics}
            return delta

    def evaluate(
        self,
        *,
        trade_result: Any,
        stats_change: Mapping[str, Mapping[str, Real]],
        trade_player_ids: list[str],
    ) -> LLMResult:
        api_key = os.getenv("FACTCHAT_API_KEY")
        if not api_key:
            return self._fallback(trade_result, stats_change, trade_player_ids)

        payload = {
            "model": (os.getenv("FACTCHAT_MODEL") or "").strip() or DEFAULT_MODEL,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "당신은 NBA 단장(GM) 관점에서 트레이드를 평가합니다. "
                        "반드시 유효한 JSON 객체만 반환하고 Markdown이나 코드블록은 사용하지 마세요. "
                        "JSON은 정확히 다음 키를 포함해야 합니다: "
                        "summary(string), team_a_evaluation(string), "
                        "team_b_evaluation(string), risks(array of strings), "
                        "confidence(number from 0.0 to 1.0), "
                        "trade_player_ids(array of strings). "
                        "confidence는 0.0 이상 1.0 이하이며, trade_player_ids는 실제 트레이드 선수 명단과 "
                        "정확히 일치해야 합니다. 평가는 한국어로 작성하세요."
                    ),
                },
                {
                    "role": "user",
                    "content": self._prompt(trade_result, stats_change, trade_player_ids),
                }
            ],
            "response_format": {"type": "json_object"},
        }

        for attempt in range(2):
            self._increment_metric("llm_calls")
            try:
                raw_response = self._post(payload)
            except Exception as error:
                self._log_post_failure(error)
                self._increment_metric("llm_failures")
                return self._fallback(trade_result, stats_change, trade_player_ids)

            try:
                response = self._parse_json_response(raw_response)
            except (TypeError, ValueError, json.JSONDecodeError):
                self._increment_metric("llm_failures")
                if attempt == 0:
                    continue
                return self._fallback(trade_result, stats_change, trade_player_ids)

            validated = self._validate_response(response, trade_player_ids)
            if validated is None:
                self._increment_metric("validation_rejections")
                return self._fallback(trade_result, stats_change, trade_player_ids)
            return validated

        return self._fallback(trade_result, stats_change, trade_player_ids)

    @staticmethod
    def _prompt(
        trade_result: Any,
        stats_change: Mapping[str, Mapping[str, Real]],
        trade_player_ids: list[str],
    ) -> str:
        return json.dumps(
            {
                "trade_player_ids": trade_player_ids,
                "trade_valid": trade_result.is_valid,
                "error_codes": trade_result.error_codes,
                "salary_overage": trade_result.salary_overage,
                "stats_change": stats_change,
            },
            ensure_ascii=False,
        )

    @staticmethod
    def _default_post(payload: Mapping[str, Any]) -> str:
        api_key = os.getenv("FACTCHAT_API_KEY")
        if not api_key:
            raise RuntimeError("LLM API key is not configured")

        base_url = (os.getenv("FACTCHAT_BASE_URL") or "").strip() or DEFAULT_BASE_URL
        endpoint = base_url.rstrip("/")
        if not endpoint.endswith("/chat/completions"):
            endpoint = f"{endpoint}/chat/completions"
        body = json.dumps(payload).encode("utf-8")
        http_request = request.Request(
            endpoint,
            data=body,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with request.urlopen(http_request, timeout=REQUEST_TIMEOUT) as response:
            envelope = json.loads(response.read().decode("utf-8"))
        return envelope["choices"][0]["message"]["content"]

    @staticmethod
    def _parse_json_response(raw_response: Any) -> Any:
        if isinstance(raw_response, Mapping):
            choices = raw_response.get("choices")
            if isinstance(choices, list) and choices:
                message = choices[0].get("message")
                if isinstance(message, Mapping) and "content" in message:
                    raw_response = message["content"]
                else:
                    return raw_response
            else:
                return raw_response
        if isinstance(raw_response, bytes):
            raw_response = raw_response.decode("utf-8")
        text = str(raw_response).strip()
        if text.startswith("```") and text.endswith("```"):
            text = text[3:-3].strip()
            if text.lower().startswith("json"):
                text = text[4:].lstrip()
        return json.loads(text)

    @staticmethod
    def _log_post_failure(error: Exception) -> None:
        message = str(error)
        api_key = os.getenv("FACTCHAT_API_KEY")
        if api_key:
            message = message.replace(api_key, "***")
        status_code = getattr(error, "code", None) or "unknown"
        LOGGER.error(
            "LLM request failed: status_code=%s error=%s", status_code, message
        )

    @staticmethod
    def _validate_response(
        response: Any, expected_player_ids: list[str]
    ) -> LLMResult | None:
        if not isinstance(response, Mapping):
            return None

        required = (
            "summary",
            "team_a_evaluation",
            "team_b_evaluation",
            "risks",
            "confidence",
            "trade_player_ids",
        )
        if any(field not in response for field in required):
            return None
        if not all(isinstance(response[field], str) for field in required[:3]):
            return None
        if not isinstance(response["risks"], list) or not all(
            isinstance(risk, str) for risk in response["risks"]
        ):
            return None

        confidence = response["confidence"]
        if (
            isinstance(confidence, bool)
            or not isinstance(confidence, Real)
            or not 0.0 <= confidence <= 1.0
        ):
            return None

        response_player_ids = response["trade_player_ids"]
        if not isinstance(response_player_ids, list) or not all(
            isinstance(player_id, str) for player_id in response_player_ids
        ):
            return None
        if len(response_player_ids) != len(expected_player_ids) or set(
            response_player_ids
        ) != set(expected_player_ids):
            return None

        return LLMResult(
            summary=response["summary"],
            team_a_evaluation=response["team_a_evaluation"],
            team_b_evaluation=response["team_b_evaluation"],
            risks=list(response["risks"]),
            confidence=float(confidence),
            trade_player_ids=list(response_player_ids),
            used_fallback=False,
        )

    def _fallback(
        self,
        trade_result: Any,
        stats_change: Mapping[str, Mapping[str, Real]],
        trade_player_ids: list[str],
    ) -> LLMResult:
        self._increment_metric("fallbacks")
        salary_violation = "salary_out_of_range" in trade_result.error_codes
        summary = (
            "실행 불가: 샐러리캡 규정 위반"
            if salary_violation
            else "규칙 기반 트레이드 평가"
        )
        return LLMResult(
            summary=summary,
            team_a_evaluation=self._team_evaluation(stats_change.get("team_a", {})),
            team_b_evaluation=self._team_evaluation(stats_change.get("team_b", {})),
            risks=list(trade_result.error_codes),
            confidence=1.0,
            trade_player_ids=list(trade_player_ids),
            used_fallback=True,
        )

    @staticmethod
    def _team_evaluation(change: Mapping[str, Real]) -> str:
        values = list(change.values())
        if any(value > 0 for value in values):
            return "전력 상승"
        if any(value < 0 for value in values):
            return "전력 하락"
        return "전력 변화 제한적"
