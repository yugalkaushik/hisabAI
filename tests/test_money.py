from app.money import format_inr, format_inr_short, group_inr, round_down_to


def test_format_inr_indian_grouping():
    assert format_inr(0) == "₹0"
    assert format_inr(300) == "₹300"
    assert format_inr(1200) == "₹1,200"
    assert format_inr(23400) == "₹23,400"
    assert format_inr(120000) == "₹1,20,000"
    assert format_inr(12345678) == "₹1,23,45,678"
    assert format_inr(-500) == "-₹500"
    assert group_inr(4850) == "4,850"


def test_format_inr_short():
    assert format_inr_short(250000) == "₹2.5 lakh"
    assert format_inr_short(200000) == "₹2 lakh"
    assert format_inr_short(30000000) == "₹3 crore"
    assert format_inr_short(23400) == "₹23,400"


def test_round_down_to():
    assert round_down_to(26411.4, 5000) == 25000
    assert round_down_to(50000, 5000) == 50000
