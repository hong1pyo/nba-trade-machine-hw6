import pytest

from app.trade import apply_trade, validate_trade


TEAM_A = [
    {"id": "a1", "name": "A Player", "salary": 20_000_000},
    {"id": "a2", "name": "A Second", "salary": 10_000_000},
]
TEAM_B = [
    {"id": "b1", "name": "B Player", "salary": 18_000_000},
    {"id": "b2", "name": "B Second", "salary": 8_000_000},
]


def test_players_must_belong_to_their_declared_team():
    result = validate_trade(
        TEAM_A,
        TEAM_B,
        team_a_player_ids=["missing"],
        team_b_player_ids=["b1"],
        salary_cap=100_000_000,
        salary_tolerance=0,
    )

    assert result.is_valid is False
    assert "missing" in result.invalid_player_ids


def test_same_player_cannot_be_selected_for_both_teams():
    result = validate_trade(
        TEAM_A,
        TEAM_B,
        team_a_player_ids=["a1"],
        team_b_player_ids=["a1"],
        salary_cap=100_000_000,
        salary_tolerance=0,
    )

    assert result.is_valid is False
    assert "duplicate_player" in result.error_codes


def test_both_teams_must_send_at_least_one_player():
    result = validate_trade(
        TEAM_A,
        TEAM_B,
        team_a_player_ids=["a1"],
        team_b_player_ids=[],
        salary_cap=100_000_000,
        salary_tolerance=0,
    )

    assert result.is_valid is False
    assert "both_teams_require_players" in result.error_codes


def test_trade_is_valid_when_salary_difference_is_within_tolerance():
    result = validate_trade(
        TEAM_A,
        TEAM_B,
        team_a_player_ids=["a1"],
        team_b_player_ids=["b1"],
        salary_cap=100_000_000,
        salary_tolerance=2_000_000,
    )

    assert result.is_valid is True
    assert result.salary_overage == {"team_a": 0, "team_b": 0}


def test_trade_returns_salary_overage_when_tolerance_is_exceeded():
    result = validate_trade(
        TEAM_A,
        TEAM_B,
        team_a_player_ids=["a1"],
        team_b_player_ids=["b2"],
        salary_cap=100_000_000,
        salary_tolerance=0,
    )

    assert result.is_valid is False
    assert result.salary_overage == {"team_a": 12_000_000, "team_b": 0}


def test_same_team_duplicate_player_ids_are_rejected():
    result = validate_trade(
        TEAM_A,
        TEAM_B,
        team_a_player_ids=["a1", "a1"],
        team_b_player_ids=["b1"],
        salary_cap=100_000_000,
        salary_tolerance=5_000_000,
    )

    assert result.is_valid is False
    assert "duplicate_player" in result.error_codes


def test_team_salary_cap_is_checked_after_the_trade():
    result = validate_trade(
        TEAM_A,
        TEAM_B,
        team_a_player_ids=["a1"],
        team_b_player_ids=["b1"],
        salary_cap=25_000_000,
        salary_tolerance=5_000_000,
    )

    assert result.is_valid is False
    assert result.salary_overage == {"team_a": 3_000_000, "team_b": 3_000_000}
    assert "salary_cap_exceeded" in result.error_codes


def test_trade_updates_both_rosters_by_removing_and_adding_players():
    updated = apply_trade(
        TEAM_A,
        TEAM_B,
        team_a_player_ids=["a1"],
        team_b_player_ids=["b1"],
    )

    assert {player["id"] for player in updated["team_a"]} == {"a2", "b1"}
    assert {player["id"] for player in updated["team_b"]} == {"b2", "a1"}
