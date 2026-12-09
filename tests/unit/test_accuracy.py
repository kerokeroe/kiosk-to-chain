from app.game.accuracy import Accuracy, score_day, summary


def test_first_day_only_remembers_sales():
    acc = score_day(Accuracy(), forecast=12.0, sold=10, censored=False)
    assert acc == Accuracy(last_sales=10)  # no "yesterday" yet: the naive forecast can't be scored


def test_day_is_scored_for_both_forecasts():
    acc = score_day(Accuracy(last_sales=10), forecast=12.0, sold=15, censored=False)
    assert (acc.days, acc.mae, acc.bias, acc.naive_mae) == (1, 3.0, -3.0, 5.0)  # |12-15|, 12-15, |10-15|
    assert acc.last_sales == 15


def test_stockout_day_is_not_scored_but_its_sales_become_yesterday():
    acc = score_day(Accuracy(days=1, abs_err=3.0, err=-3.0, naive_abs=5.0, last_sales=10), 12.0, 6, censored=True)
    assert (acc.days, acc.abs_err, acc.err, acc.naive_abs, acc.last_sales) == (1, 3.0, -3.0, 5.0, 6)


def test_averages_over_days():
    acc = Accuracy(last_sales=10)
    for forecast, sold in ((12.0, 15), (12.0, 10), (12.0, 11)):
        acc = score_day(acc, forecast, sold, censored=False)
    # model errors 3, 2, 1 -> MAE 2; signed -3, +2, +1 -> bias 0; naive |10-15|, |15-10|, |10-11| -> 11/3
    assert (acc.days, acc.mae, acc.bias, round(acc.naive_mae, 2)) == (3, 2.0, 0.0, 3.67)


def test_summary_line_reads_in_numbers():
    acc = Accuracy(days=10, abs_err=21.0, err=-4.0, naive_abs=30.0, last_sales=12)
    assert summary("Вода", acc) == (
        "Вода: MAE 2,1 шт., bias −0,4 (занижает); «как вчера» MAE 3,0 — наш точнее на 30% (10 дн.)"
    )


def test_summary_when_naive_is_better_and_when_nothing_scored():
    acc = Accuracy(days=4, abs_err=8.0, err=4.0, naive_abs=4.0)
    assert summary("Хлеб", acc).endswith("(завышает); «как вчера» MAE 1,0 — наш хуже на 100% (4 дн.)")
    assert "оценивать пока не по чему" in summary("Хлеб", Accuracy())
