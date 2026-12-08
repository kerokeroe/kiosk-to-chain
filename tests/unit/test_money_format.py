from app.web import rub, signed_rub


def test_rub_formats_kopecks_with_grouping():
    assert rub(12345678).replace(" ", " ").replace("\xa0", " ") == "123 456,78 ₽"


def test_rub_negative_and_signed():
    assert rub(-50).startswith("−0,50")
    assert signed_rub(100).startswith("+1,00")
    assert signed_rub(0).startswith("0,00")
