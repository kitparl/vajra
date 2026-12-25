from datetime import UTC, datetime, timedelta
from decimal import Decimal

from signal_service.model_comparison import Pair, compare

T0 = datetime(2026, 1, 1, tzinfo=UTC)
LATER = T0 + timedelta(days=14)


def _split(nets: list[str], *, challenger_allows: bool = True) -> list[Pair]:
    """Trades where only one of the two models said ALLOW."""
    return [
        Pair(T0 + timedelta(hours=i), not challenger_allows, Decimal(n), challenger_allows, Decimal(n))
        for i, n in enumerate(nets)
    ]


def test_no_pairs() -> None:
    result = compare([], LATER)

    assert (result.verdict, result.days, result.pairs, result.disagreements) == ("not_enough_data", 0, 0, 0)
    assert result.difference == 0


def test_29_disagreements_are_not_enough() -> None:
    assert compare(_split(["1"] * 29), LATER).verdict == "not_enough_data"
    assert compare(_split(["1"] * 30), LATER).verdict == "challenger_better"


def test_13_days_are_not_enough() -> None:
    result = compare(_split(["1"] * 30), LATER - timedelta(minutes=1))

    assert (result.verdict, result.days) == ("not_enough_data", 13)


def test_challenger_wins_when_it_allows_good_trades() -> None:
    result = compare(_split(["1", "2", "3"] * 10), LATER)

    assert result.verdict == "challenger_better"
    assert (result.champion_net, result.challenger_net, result.difference) == (0, 60, 60)


def test_champion_wins_when_the_challenger_allows_bad_trades() -> None:
    result = compare(_split(["-1", "-2", "-3"] * 10), LATER)

    assert (result.verdict, result.difference) == ("champion_better", -60)


def test_challenger_wins_when_it_blocks_trades_that_lost() -> None:
    result = compare(_split(["-1", "-2", "-3"] * 10, challenger_allows=False), LATER)

    assert (result.verdict, result.champion_net, result.difference) == ("challenger_better", -60, 60)


def test_a_small_plus_inside_the_noise_is_not_a_win() -> None:
    result = compare(_split(["5", "-4.9"] * 15), LATER)

    assert result.difference == Decimal("1.5")
    assert result.verdict == "no_clear_difference"


def test_differences_that_cancel_exactly_are_not_a_win() -> None:
    assert compare(_split(["0"] * 30), LATER).verdict == "no_clear_difference"


def test_agreeing_pairs_do_not_count() -> None:
    agree = [Pair(T0, True, Decimal("7"), True, Decimal("7")), Pair(T0, False, Decimal("-9"), False, Decimal("-9"))]

    result = compare([*agree, *_split(["1"] * 30)], LATER)

    assert (result.pairs, result.disagreements, result.difference) == (32, 30, 30)
    assert (result.champion_net, result.challenger_net) == (7, 37)
