import json

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.main import create_app


class FakePost:
    def __init__(self):
        self.calls = []

    def __call__(self, payload):
        self.calls.append(payload)
        user_message = next(
            message for message in payload["messages"] if message["role"] == "user"
        )
        prompt = json.loads(user_message["content"])
        player_ids = prompt["trade_player_ids"]
        return json.dumps(
            {
                "summary": "Trade evaluation",
                "team_a_evaluation": "Team A improves.",
                "team_b_evaluation": "Team B remains competitive.",
                "risks": ["Role fit"],
                "confidence": 0.75,
                "trade_player_ids": player_ids,
            }
        )


def build_client(tmp_path, monkeypatch, fake_post=None):
    db_path = tmp_path / "nba-trades.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("FACTCHAT_API_KEY", "placeholder-key-for-tests")
    monkeypatch.setenv("APP_VERSION", "test-version")
    fake_post = fake_post or FakePost()
    app = create_app(db_path=str(db_path), post=fake_post)
    return TestClient(app), fake_post, db_path


def get_teams(client):
    response = client.get("/api/teams")
    assert response.status_code == 200
    teams = response.json()["teams"]
    assert len(teams) == 6
    assert all(team["players"] for team in teams)
    return teams


def trade_payload(teams, salary_tolerance=5_000_000):
    team_a, team_b = teams[:2]
    return {
        "team_a_id": team_a["id"],
        "team_b_id": team_b["id"],
        "team_a_player_ids": [team_a["players"][0]["id"]],
        "team_b_player_ids": [team_b["players"][0]["id"]],
        "salary_cap": 100_000_000,
        "salary_tolerance": salary_tolerance,
    }


def test_app_initialization_seeds_six_teams_and_players(tmp_path, monkeypatch):
    client, _, _ = build_client(tmp_path, monkeypatch)

    teams = get_teams(client)

    assert all(team["name"] for team in teams)
    assert all(player["id"] for team in teams for player in team["players"])


def test_valid_trade_returns_results_and_is_saved(tmp_path, monkeypatch):
    client, fake_post, _ = build_client(tmp_path, monkeypatch)
    teams = get_teams(client)

    response = client.post("/api/trades", json=trade_payload(teams))

    assert response.status_code == 200
    body = response.json()
    assert body["valid"] is True
    assert "stats_change" in body
    assert body["llm_evaluation"]["used_fallback"] is False
    assert len(fake_post.calls) == 1

    saved = client.get("/api/trades")
    assert saved.status_code == 200
    assert len(saved.json()["trades"]) == 1


def test_trade_and_metrics_survive_app_recreation_with_same_db_path(
    tmp_path, monkeypatch
):
    first_client, _, db_path = build_client(tmp_path, monkeypatch)
    teams = get_teams(first_client)
    created = first_client.post("/api/trades", json=trade_payload(teams))
    assert created.status_code == 200

    second_fake_post = FakePost()
    second_app = create_app(db_path=str(db_path), post=second_fake_post)
    second_client = TestClient(second_app)

    trades = second_client.get("/api/trades")
    metrics = second_client.get("/api/metrics")

    assert len(trades.json()["trades"]) == 1
    assert metrics.json()["llm_calls"] == 1
    assert metrics.json()["fallbacks"] == 0


def test_invalid_trade_returns_400_and_is_not_saved(tmp_path, monkeypatch):
    client, _, _ = build_client(tmp_path, monkeypatch)
    teams = get_teams(client)
    payload = trade_payload(teams)
    payload["team_a_player_ids"] = ["not-a-real-player"]

    response = client.post("/api/trades", json=payload)

    assert response.status_code == 400
    assert response.json()["detail"]
    assert client.get("/api/trades").json()["trades"] == []


@pytest.mark.parametrize(
    "mutation",
    [
        lambda payload: payload.update({"salary_cap": -1}),
        lambda payload: payload.update({"salary_cap": "not-a-number"}),
        lambda payload: payload.update({"salary_tolerance": 100_000_000}),
        lambda payload: payload.update({"team_a_player_ids": "a-player"}),
        lambda payload: payload.update({"team_a_player_ids": ["a1", "a1"]}),
    ],
)
def test_malformed_or_policy_bypassing_trade_payload_returns_400(
    tmp_path, monkeypatch, mutation
):
    client, _, _ = build_client(tmp_path, monkeypatch)
    teams = get_teams(client)
    payload = trade_payload(teams)
    mutation(payload)

    response = client.post("/api/trades", json=payload)

    assert response.status_code in (400, 422)


def test_health_marks_whitespace_api_key_as_not_configured(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTCHAT_API_KEY", "   ")
    app = create_app(db_path=str(tmp_path / "health.db"), post=FakePost())
    client = TestClient(app)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["llm_configured"] is False


def test_health_reports_db_llm_configuration_and_version_without_key(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("FACTCHAT_API_KEY", raising=False)
    monkeypatch.setenv("APP_VERSION", "commit-test-123")
    db_path = tmp_path / "health.db"
    app = create_app(db_path=str(db_path), post=FakePost())
    client = TestClient(app)

    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"
    assert body["llm_configured"] is False
    assert body["version"] == "commit-test-123"
    assert "FACTCHAT" not in response.text
    assert "placeholder-key" not in response.text


def test_metrics_and_html_homepage_are_available(tmp_path, monkeypatch):
    client, _, _ = build_client(tmp_path, monkeypatch)

    metrics = client.get("/api/metrics")
    homepage = client.get("/")

    assert metrics.status_code == 200
    assert metrics.json() == {
        "llm_calls": 0,
        "llm_failures": 0,
        "validation_rejections": 0,
        "fallbacks": 0,
    }
    assert homepage.status_code == 200
    assert "text/html" in homepage.headers["content-type"]


def test_app_main_exposes_asgi_app_for_uvicorn():
    client = TestClient(main_module.app)

    response = client.get("/health")

    assert response.status_code == 200
