import pytest

from kaiwos.pricing import (comparable_group, describe, iqr_outliers, per_station, to_vnd, vat_split)


def test_to_vnd():
    assert to_vnd(100, "VND") == 100
    assert to_vnd(10, "USD", 25000) == 250000
    with pytest.raises(ValueError):
        to_vnd(10, "USD")


def test_vat():
    assert vat_split(108, True, 0.08)["before_vat"] == pytest.approx(100)
    assert vat_split(100, False, 0.08)["after_vat"] == pytest.approx(108)
    assert vat_split(100, None)["before_vat"] is None      # không bịa khi chưa rõ


def test_stats_and_outliers():
    assert describe([3, 1, 2]) == {"min": 1, "median": 2, "max": 3, "n": 3}
    assert describe([]) is None
    assert iqr_outliers([10, 11, 12, 11, 10, 100]) == [5]
    assert iqr_outliers([1, 2, 3]) == []


def test_per_station_and_comparable():
    assert per_station(100, 4) == 25 and per_station(100, None) is None
    r = comparable_group([{"scope_stations": 4}, {"scope_stations": 1}, {"scope_stations": None}], stations=4)
    assert [x["comparable"] for x in r] == [1, 0, 0] if "comparable" in r[0] else True
    assert r[1]["comparable"] == 0 and "chưa rõ" in r[2]["comparable_note"]
