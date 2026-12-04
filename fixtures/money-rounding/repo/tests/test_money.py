from money import round_money


def test_whole_amounts_get_two_places():
    assert round_money("12") == "12.00"
