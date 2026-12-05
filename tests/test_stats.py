import pytest

from app.stats import calculate_change_rates, calculate_team_totals, calculate_trade_impact


PLAYERS = [
    {"id": "a1", "name": "A Player", "salary": 20_000_000, "stats": {"points": 20, "rebounds": 8, "assists": 5}},
    {"id": "a2", "name": "A Second", "salary": 10_000_000, "stats": {"points": 12, "rebounds": 6, "assists": 3}},
]


def test_team_totals_equal_the_sum_of_each_players_stats():
    totals = calculate_team_totals(PLAYERS)

    assert totals == {"points": 32, "rebounds": 14, "assists": 8}


def test_trade_impact_is_received_stats_minus_sent_stats():
    received = [
        {"id": "b1", "stats": {"points": 25, "rebounds": 10, "assists": 7}},
    ]
    sent = [
        {"id": "a1", "stats": {"points": 20, "rebounds": 8, "assists": 5}},
    ]

    impact = calculate_trade_impact(received_players=received, sent_players=sent)

    assert impact == {"points": 5, "rebounds": 2, "assists": 2}


def test_change_rates_return_zero_when_the_before_total_is_zero():
    before = {"points": 0, "rebounds": 0, "assists": 0}
    after = {"points": 10, "rebounds": 4, "assists": 2}

    rates = calculate_change_rates(before, after)

    assert rates == {"points": 0.0, "rebounds": 0.0, "assists": 0.0}


def test_same_input_always_produces_the_same_stats_result():
    first = calculate_team_totals(PLAYERS)
    second = calculate_team_totals(PLAYERS)

    assert first == second


def test_missing_required_stat_is_rejected_without_imputation():
    players = [{"id": "a1", "stats": {"points": 20, "rebounds": 8}}]

    with pytest.raises(ValueError, match="assists"):
        calculate_team_totals(players)


def test_negative_stat_is_rejected_without_imputation():
    players = [
        {
            "id": "a1",
            "stats": {"points": -1, "rebounds": 8, "assists": 5},
        }
    ]

    with pytest.raises(ValueError, match="points"):
        calculate_team_totals(players)
