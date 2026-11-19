from aibol.sources.stations import StationTable

ST = StationTable.packaged()


def test_lookup_ignores_case():
    s = ST.lookup("l5")
    assert s is not None and s.name == "L5"


def test_free_text_at_station_position():
    l5 = ST.lookup("L5")
    s = ST.resolve("L5 underway", l5.lat + 0.005, l5.lon, radius_nm=1.0)
    assert s is not None and s.name == "L5"


def test_free_text_far_from_any_station():
    s = ST.resolve("Between L6 and d6a", 40.0, -71.5, radius_nm=1.0)
    assert s is None


def test_free_text_without_position_uses_leading_name():
    assert ST.resolve("L5 underway", None, None, 1.0).name == "L5"
    assert ST.resolve("Between L6 and d6a", None, None, 1.0) is None


def test_missing_name_uses_nearest():
    l9 = ST.lookup("L9")
    assert ST.resolve(None, l9.lat, l9.lon + 0.01, 1.0).name == "L9"
