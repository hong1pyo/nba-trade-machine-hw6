"""Pure validation and roster operations for a two-team trade."""

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence


@dataclass
class TradeValidationResult:
    """The deterministic result of validating a trade request."""

    is_valid: bool
    invalid_player_ids: list[str] = field(default_factory=list)
    error_codes: list[str] = field(default_factory=list)
    salary_overage: dict[str, int] = field(
        default_factory=lambda: {"team_a": 0, "team_b": 0}
    )


def validate_trade(
    team_a_roster: Sequence[Mapping[str, Any]],
    team_b_roster: Sequence[Mapping[str, Any]],
    *,
    team_a_player_ids: Sequence[str],
    team_b_player_ids: Sequence[str],
    salary_cap: int,
    salary_tolerance: int,
) -> TradeValidationResult:
    """Validate membership, trade shape, and salary matching.

    ``salary_cap`` is accepted as part of the trade-policy interface. The
    initial rule set uses ``salary_tolerance`` to determine whether the two
    outgoing salary totals match closely enough.
    """

    del salary_cap

    team_a_ids = set(team_a_player_ids)
    team_b_ids = set(team_b_player_ids)
    roster_a = {player["id"]: player for player in team_a_roster}
    roster_b = {player["id"]: player for player in team_b_roster}

    invalid_player_ids = sorted(
        (team_a_ids - roster_a.keys()) | (team_b_ids - roster_b.keys())
    )
    error_codes: list[str] = []

    if team_a_ids & team_b_ids:
        error_codes.append("duplicate_player")
    if not team_a_ids or not team_b_ids:
        error_codes.append("both_teams_require_players")
    if invalid_player_ids:
        error_codes.append("player_not_on_team")

    salary_overage = {"team_a": 0, "team_b": 0}
    if not invalid_player_ids:
        salary_a = sum(int(roster_a[player_id]["salary"]) for player_id in team_a_ids)
        salary_b = sum(int(roster_b[player_id]["salary"]) for player_id in team_b_ids)
        difference = salary_a - salary_b
        if abs(difference) > salary_tolerance:
            overage = abs(difference) - salary_tolerance
            salary_overage["team_a" if difference > 0 else "team_b"] = overage
            error_codes.append("salary_out_of_range")

    return TradeValidationResult(
        is_valid=not error_codes,
        invalid_player_ids=invalid_player_ids,
        error_codes=error_codes,
        salary_overage=salary_overage,
    )


def apply_trade(
    team_a_roster: Sequence[Mapping[str, Any]],
    team_b_roster: Sequence[Mapping[str, Any]],
    *,
    team_a_player_ids: Sequence[str],
    team_b_player_ids: Sequence[str],
) -> dict[str, list[Mapping[str, Any]]]:
    """Return both updated rosters without mutating the input rosters."""

    sent_a = set(team_a_player_ids)
    sent_b = set(team_b_player_ids)
    players_a = {player["id"]: player for player in team_a_roster}
    players_b = {player["id"]: player for player in team_b_roster}

    updated_a = [player for player in team_a_roster if player["id"] not in sent_a]
    updated_b = [player for player in team_b_roster if player["id"] not in sent_b]
    updated_a.extend(players_b[player_id] for player_id in team_b_player_ids)
    updated_b.extend(players_a[player_id] for player_id in team_a_player_ids)

    return {"team_a": updated_a, "team_b": updated_b}
