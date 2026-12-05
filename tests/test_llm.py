import json

import pytest

import app.llm as llm_module
from app.llm import LLMClient
from app.trade import TradeValidationResult


PLAYER_IDS = ["a1", "b1"]
STATS_CHANGE = {
    "team_a": {"points": 5, "rebounds": 2, "assists": 2},
    "team_b": {"points": -5, "rebounds": -2, "assists": -2},
}
VALID_RESPONSE = {
    "summary": "A balanced trade.",
    "team_a_evaluation": "Team A gains scoring.",
    "team_b_evaluation": "Team B gains flexibility.",
    "risks": ["Fit remains uncertain."],
    "confidence": 0.8,
    "trade_player_ids": PLAYER_IDS,
}


class FakePost:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


def valid_trade_result():
    return TradeValidationResult(is_valid=True)


def invalid_salary_trade_result():
    return TradeValidationResult(
        is_valid=False,
        error_codes=["salary_out_of_range"],
        salary_overage={"team_a": 12_000_000, "team_b": 0},
    )


def evaluate(client, trade_result=None, stats_change=STATS_CHANGE):
    return client.evaluate(
        trade_result=trade_result or valid_trade_result(),
        stats_change=stats_change,
        trade_player_ids=PLAYER_IDS,
    )


def test_missing_api_key_skips_post_and_returns_fallback(monkeypatch):
    monkeypatch.delenv("FACTCHAT_API_KEY", raising=False)
    fake_post = FakePost(json.dumps(VALID_RESPONSE))
    client = LLMClient(post=fake_post)

    result = evaluate(client)

    assert len(fake_post.calls) == 0
    assert result.used_fallback is True
    assert client.metrics["fallbacks"] == 1


def test_valid_json_schema_and_player_ids_returns_llm_evaluation(monkeypatch):
    monkeypatch.setenv("FACTCHAT_API_KEY", "placeholder-key-that-must-not-leak")
    fake_post = FakePost(json.dumps(VALID_RESPONSE))
    client = LLMClient(post=fake_post)

    result = evaluate(client)

    assert len(fake_post.calls) == 1
    assert result.used_fallback is False
    assert result.summary == VALID_RESPONSE["summary"]
    assert client.metrics["validation_rejections"] == 0


def test_non_json_response_is_retried_once_and_second_response_can_succeed(monkeypatch):
    monkeypatch.setenv("FACTCHAT_API_KEY", "placeholder-key-that-must-not-leak")
    fake_post = FakePost("not json", json.dumps(VALID_RESPONSE))
    client = LLMClient(post=fake_post)

    result = evaluate(client)

    assert len(fake_post.calls) == 2
    assert result.used_fallback is False


@pytest.mark.parametrize("responses", [("not json", "still not json"), (RuntimeError("offline"),)])
def test_two_json_failures_or_post_exception_use_fallback(monkeypatch, responses):
    monkeypatch.setenv("FACTCHAT_API_KEY", "placeholder-key-that-must-not-leak")
    fake_post = FakePost(*responses)
    client = LLMClient(post=fake_post)

    result = evaluate(client)

    assert result.used_fallback is True
    assert len(fake_post.calls) == len(responses)
    assert client.metrics["fallbacks"] == 1
    assert client.metrics["llm_failures"] >= 1


@pytest.mark.parametrize(
    "invalid_response",
    [
        {"summary": "missing required fields"},
        {**VALID_RESPONSE, "risks": "not a list"},
        {**VALID_RESPONSE, "confidence": 1.1},
        {**VALID_RESPONSE, "trade_player_ids": ["unrelated-player"]},
    ],
)
def test_invalid_schema_or_player_ids_are_rejected_and_use_fallback(
    monkeypatch, invalid_response
):
    monkeypatch.setenv("FACTCHAT_API_KEY", "placeholder-key-that-must-not-leak")
    fake_post = FakePost(json.dumps(invalid_response))
    client = LLMClient(post=fake_post)

    result = evaluate(client)

    assert result.used_fallback is True
    assert client.metrics["validation_rejections"] == 1
    assert client.metrics["fallbacks"] == 1


def test_fallback_evaluation_is_deterministic_and_does_not_expose_api_key(monkeypatch):
    api_key = "placeholder-key-that-must-not-leak"
    monkeypatch.setenv("FACTCHAT_API_KEY", api_key)
    fake_post = FakePost(RuntimeError("network unavailable"))
    client = LLMClient(post=fake_post)

    first = evaluate(client, trade_result=invalid_salary_trade_result())
    second = evaluate(client, trade_result=invalid_salary_trade_result())
    serialized = repr(first)

    assert first == second
    assert "실행 불가" in first.summary
    assert "전력 상승" in first.team_a_evaluation
    assert "전력 하락" in first.team_b_evaluation
    assert api_key not in serialized
    assert client.metrics["fallbacks"] == 2


def test_client_exposes_call_failure_validation_and_fallback_counts(monkeypatch):
    monkeypatch.setenv("FACTCHAT_API_KEY", "placeholder-key-that-must-not-leak")
    fake_post = FakePost(
        json.dumps(VALID_RESPONSE),
        RuntimeError("network unavailable"),
        json.dumps({"summary": "invalid"}),
    )
    client = LLMClient(post=fake_post)

    evaluate(client)
    evaluate(client)
    evaluate(client)

    assert client.metrics == {
        "llm_calls": 3,
        "llm_failures": 1,
        "validation_rejections": 1,
        "fallbacks": 2,
    }


def test_metric_delta_can_be_consumed_without_resetting_total_metrics(monkeypatch):
    monkeypatch.setenv("FACTCHAT_API_KEY", "placeholder-key-that-must-not-leak")
    client = LLMClient(post=FakePost(json.dumps(VALID_RESPONSE)))

    evaluate(client)
    delta = client.consume_metrics()

    assert delta == {
        "llm_calls": 1,
        "llm_failures": 0,
        "validation_rejections": 0,
        "fallbacks": 0,
    }
    assert client.metrics["llm_calls"] == 1
    assert client.consume_metrics() == {
        "llm_calls": 0,
        "llm_failures": 0,
        "validation_rejections": 0,
        "fallbacks": 0,
    }


def test_empty_endpoint_environment_values_use_chatkhu_defaults(monkeypatch):
    class FakeHTTPResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def read(self):
            return json.dumps({"choices": [{"message": {"content": json.dumps(VALID_RESPONSE)}}]}).encode()

    captured = {}

    def fake_urlopen(http_request, timeout):
        captured["url"] = http_request.full_url
        captured["payload"] = json.loads(http_request.data.decode())
        captured["timeout"] = timeout
        return FakeHTTPResponse()

    monkeypatch.setenv("FACTCHAT_API_KEY", "placeholder-key-that-must-not-leak")
    monkeypatch.setenv("FACTCHAT_BASE_URL", "")
    monkeypatch.setenv("FACTCHAT_MODEL", "")
    monkeypatch.setattr(llm_module.request, "urlopen", fake_urlopen)

    result = LLMClient().evaluate(
        trade_result=valid_trade_result(),
        stats_change=STATS_CHANGE,
        trade_player_ids=PLAYER_IDS,
    )

    assert result.used_fallback is False
    assert captured["url"] == "https://factchat-cloud.mindlogic.ai/v1/gateway/chat/completions"
    assert captured["payload"]["model"] == "gpt-5.6-luna"
    assert captured["timeout"] == 30


def test_json_codeblock_response_is_parsed_without_fallback(monkeypatch):
    monkeypatch.setenv("FACTCHAT_API_KEY", "placeholder-key-that-must-not-leak")
    fenced_response = f"```json\n{json.dumps(VALID_RESPONSE)}\n```"
    client = LLMClient(post=FakePost(fenced_response))

    result = client.evaluate(
        trade_result=valid_trade_result(),
        stats_change=STATS_CHANGE,
        trade_player_ids=PLAYER_IDS,
    )

    assert result.used_fallback is False
    assert result.summary == VALID_RESPONSE["summary"]


def test_request_messages_include_json_schema_instruction(monkeypatch):
    monkeypatch.setenv("FACTCHAT_API_KEY", "placeholder-key-that-must-not-leak")
    fake_post = FakePost(json.dumps(VALID_RESPONSE))
    client = LLMClient(post=fake_post)

    evaluate(client)

    messages = fake_post.calls[0][0][0]["messages"]
    assert any("json" in message["content"].lower() for message in messages)
    assert messages[0]["role"] == "system"


def test_chat_completions_envelope_content_is_parsed_and_validated(monkeypatch):
    monkeypatch.setenv("FACTCHAT_API_KEY", "placeholder-key-that-must-not-leak")
    completion_response = {
        "choices": [{"message": {"content": json.dumps(VALID_RESPONSE)}}]
    }
    client = LLMClient(post=FakePost(completion_response))

    result = evaluate(client)

    assert result.used_fallback is False
    assert result.summary == VALID_RESPONSE["summary"]
