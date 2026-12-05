"""Deterministic team-statistics calculations for trade evaluation."""

from collections.abc import Mapping, Sequence
from numbers import Real
from typing import Any


REQUIRED_STATS = ("points", "rebounds", "assists")


def _validated_stats(stats: Any) -> dict[str, Real]:
    if not isinstance(stats, Mapping):
        raise ValueError("stats must be a mapping")

    values: dict[str, Real] = {}
    for metric in REQUIRED_STATS:
        if metric not in stats:
            raise ValueError(f"missing required stat: {metric}")
        value = stats[metric]
        if isinstance(value, bool) or not isinstance(value, Real):
            raise ValueError(f"invalid stat: {metric}")
        if value < 0:
            raise ValueError(f"negative stat: {metric}")
        values[metric] = value
    return values


def calculate_team_totals(players: Sequence[Mapping[str, Any]]) -> dict[str, Real]:
    """Return the sum of the required statistics for a team roster."""

    totals: dict[str, Real] = {metric: 0 for metric in REQUIRED_STATS}
    for player in players:
        stats = _validated_stats(player.get("stats"))
        for metric in REQUIRED_STATS:
            totals[metric] += stats[metric]
    return totals


def calculate_trade_impact(
    *,
    received_players: Sequence[Mapping[str, Any]],
    sent_players: Sequence[Mapping[str, Any]],
) -> dict[str, Real]:
    """Return received-player totals minus sent-player totals."""

    received = calculate_team_totals(received_players)
    sent = calculate_team_totals(sent_players)
    return {
        metric: received[metric] - sent[metric] for metric in REQUIRED_STATS
    }


def calculate_change_rates(
    before: Mapping[str, Real], after: Mapping[str, Real]
) -> dict[str, float]:
    """Return decimal change rates, using 0.0 for a zero baseline."""

    before_values = _validated_stats(before)
    after_values = _validated_stats(after)
    return {
        metric: 0.0
        if before_values[metric] == 0
        else float((after_values[metric] - before_values[metric]) / before_values[metric])
        for metric in REQUIRED_STATS
    }
