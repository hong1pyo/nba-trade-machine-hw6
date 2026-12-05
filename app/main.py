"""FastAPI application for the NBA trade machine."""

from dataclasses import asdict
import os
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from .db import Database
from .llm import LLMClient
from .stats import calculate_trade_impact
from .trade import TradeValidationResult, apply_trade, validate_trade


DEFAULT_SALARY_CAP = 100_000_000
DEFAULT_SALARY_TOLERANCE = 5_000_000


def create_app(db_path: str | None = None, post=None) -> FastAPI:
    database = Database(db_path)
    llm_client = LLMClient(post=post)
    app = FastAPI(title="NBA Trade Machine")
    app.state.database = database
    app.state.llm_client = llm_client

    @app.get("/api/teams")
    def teams():
        return {"teams": database.list_teams()}

    @app.post("/api/trades")
    def create_trade(payload: dict[str, Any]):
        team_a_id = payload.get("team_a_id")
        team_b_id = payload.get("team_b_id")
        team_a_player_ids = payload.get("team_a_player_ids")
        team_b_player_ids = payload.get("team_b_player_ids")
        if (
            not isinstance(team_a_id, str)
            or not isinstance(team_b_id, str)
            or not isinstance(team_a_player_ids, list)
            or not isinstance(team_b_player_ids, list)
            or not all(isinstance(player_id, str) for player_id in team_a_player_ids)
            or not all(isinstance(player_id, str) for player_id in team_b_player_ids)
        ):
            raise HTTPException(status_code=400, detail="트레이드 요청 형식이 올바르지 않습니다.")

        salary_cap = payload.get("salary_cap", DEFAULT_SALARY_CAP)
        salary_tolerance = payload.get("salary_tolerance", DEFAULT_SALARY_TOLERANCE)
        if (
            isinstance(salary_cap, bool)
            or not isinstance(salary_cap, int)
            or salary_cap != DEFAULT_SALARY_CAP
            or isinstance(salary_tolerance, bool)
            or not isinstance(salary_tolerance, int)
            or not 0 <= salary_tolerance <= DEFAULT_SALARY_TOLERANCE
        ):
            raise HTTPException(
                status_code=400,
                detail="샐러리캡 정책 또는 허용 오차를 변경할 수 없습니다.",
            )

        teams_by_id = {team["id"]: team for team in database.list_teams()}
        if team_a_id not in teams_by_id or team_b_id not in teams_by_id or team_a_id == team_b_id:
            raise HTTPException(status_code=400, detail="두 개의 서로 다른 유효한 팀이 필요합니다.")

        team_a = teams_by_id[team_a_id]
        team_b = teams_by_id[team_b_id]
        result = validate_trade(
            team_a["players"],
            team_b["players"],
            team_a_player_ids=team_a_player_ids,
            team_b_player_ids=team_b_player_ids,
            salary_cap=salary_cap,
            salary_tolerance=salary_tolerance,
        )
        if not result.is_valid:
            raise HTTPException(
                status_code=400,
                detail={
                    "error_codes": result.error_codes,
                    "invalid_player_ids": result.invalid_player_ids,
                    "salary_overage": result.salary_overage,
                },
            )

        selected_a = _select(team_a["players"], team_a_player_ids)
        selected_b = _select(team_b["players"], team_b_player_ids)
        stats_change = {
            "team_a": calculate_trade_impact(
                received_players=selected_b, sent_players=selected_a
            ),
            "team_b": calculate_trade_impact(
                received_players=selected_a, sent_players=selected_b
            ),
        }
        evaluation = llm_client.evaluate(
            trade_result=result,
            stats_change=stats_change,
            trade_player_ids=list(team_a_player_ids) + list(team_b_player_ids),
        )
        database.add_metrics(llm_client.consume_metrics())
        trade_id = database.save_trade(
            team_a_id=team_a_id,
            team_b_id=team_b_id,
            player_ids=list(team_a_player_ids) + list(team_b_player_ids),
            stats_change=stats_change,
            evaluation=asdict(evaluation),
        )
        return {
            "id": trade_id,
            "valid": True,
            "salary_overage": result.salary_overage,
            "stats_change": stats_change,
            "llm_evaluation": asdict(evaluation),
        }

    @app.get("/api/trades")
    def trades():
        return {"trades": database.list_trades()}

    @app.get("/health")
    def health():
        try:
            db_status = "ok" if database.check() else "error"
        except Exception:
            db_status = "error"
        return {
            "status": "ok" if db_status == "ok" else "error",
            "db": db_status,
            "llm_configured": bool((os.getenv("FACTCHAT_API_KEY") or "").strip()),
            "version": os.getenv("APP_VERSION", "dev"),
        }

    @app.get("/api/metrics")
    def metrics():
        return database.get_metrics()

    @app.get("/", response_class=HTMLResponse)
    def homepage():
        return HTML_PAGE

    return app


def _select(players: list[dict[str, Any]], ids: list[str]) -> list[dict[str, Any]]:
    by_id = {player["id"]: player for player in players}
    return [by_id[player_id] for player_id in ids]


HTML_PAGE = """<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
  <title>NBA Trade Machine</title>
  <style>
    :root { color-scheme: dark; font-family: Inter, system-ui, sans-serif; }
    body { margin: 0; background: #101522; color: #eaf0ff; }
    main { max-width: 1100px; margin: 0 auto; padding: 36px 20px; }
    .hero { display: flex; justify-content: space-between; align-items: end; gap: 20px; }
    h1 { margin: 0 0 8px; font-size: clamp(2rem, 5vw, 3.5rem); }
    .muted { color: #9aa8c4; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 16px; margin-top: 24px; }
    .card { background: #192136; border: 1px solid #2d3a57; border-radius: 16px; padding: 20px; box-shadow: 0 10px 28px #080c15aa; }
    label { display: block; color: #aebbd4; font-size: .85rem; margin: 10px 0 6px; }
    select, button { width: 100%; border: 0; border-radius: 10px; padding: 12px; font: inherit; }
    select { background: #0e1524; color: #fff; }
    button { margin-top: 16px; background: #5d7cff; color: white; cursor: pointer; font-weight: 700; }
    button:hover { background: #7890ff; }
    pre { white-space: pre-wrap; overflow-wrap: anywhere; color: #c7d5f5; }
    .pill { display: inline-block; background: #263558; padding: 6px 10px; border-radius: 99px; }
  </style>
</head>
<body><main>
  <section class="hero"><div><div class="pill">NBA TRADE MACHINE</div><h1>Build the next contender.</h1><p class="muted">샐러리캡과 전력 변화, 단장 관점의 평가를 한 번에 확인하세요.</p></div></section>
  <section class="grid">
    <div class="card"><h2>트레이드 실행</h2><label for="teamA">팀 A</label><select id="teamA"></select><label for="playerA">보낼 선수</label><select id="playerA"></select></div>
    <div class="card"><h2>맞상대</h2><label for="teamB">팀 B</label><select id="teamB"></select><label for="playerB">보낼 선수</label><select id="playerB"></select><button onclick="runTrade()">트레이드 평가하기</button></div>
    <div class="card"><h2>결과</h2><pre id="result">팀을 선택하면 결과가 여기에 표시됩니다.</pre></div>
    <div class="card"><h2>최근 트레이드</h2><pre id="history">불러오는 중...</pre><h2>LLM 운영 지표</h2><pre id="metrics">불러오는 중...</pre></div>
  </section>
  <script>
    let teams = [];
    const $ = id => document.getElementById(id);
    async function load() { teams = (await (await fetch('/api/teams')).json()).teams; fillTeams(); refresh(); }
    function fillTeams() { ['teamA','teamB'].forEach(id => { $(id).innerHTML = teams.map(t => `<option value="${t.id}">${t.name}</option>`).join(''); }); updatePlayers('teamA','playerA'); updatePlayers('teamB','playerB'); }
    function updatePlayers(teamId, playerId) { const team = teams.find(t => t.id === $(teamId).value); $(playerId).innerHTML = team.players.map(p => `<option value="${p.id}">${p.name} ($${p.salary.toLocaleString()})</option>`).join(''); }
    async function refresh() { $('history').textContent = JSON.stringify((await (await fetch('/api/trades')).json()).trades, null, 2); $('metrics').textContent = JSON.stringify(await (await fetch('/api/metrics')).json(), null, 2); }
    async function runTrade() { const body = { team_a_id: $('teamA').value, team_b_id: $('teamB').value, team_a_player_ids: [$('playerA').value], team_b_player_ids: [$('playerB').value] }; const response = await fetch('/api/trades', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) }); const data = await response.json(); $('result').textContent = JSON.stringify(data, null, 2); refresh(); }
    $('teamA').addEventListener('change', () => updatePlayers('teamA','playerA')); $('teamB').addEventListener('change', () => updatePlayers('teamB','playerB')); load();
  </script>
</main></body></html>"""


# Uvicorn entry point: ``uvicorn app.main:app``.
app = create_app()
