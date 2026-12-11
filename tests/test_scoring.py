import pytest

from crosscheck.scoring import first_number, has_facts, is_right


@pytest.mark.parametrize(
    ("answer", "number"),
    [
        ("There are 13 active customers.", 13),
        ("In 2026, forty-one tickets were escalated.", 41),
        ("In Q2 2026 the average was 3.98.", 3.98),
        ("The total is 1,250.50 USD.", 1250.5),
        ("No such data.", None),
        ("The average over all tickets that have one is approximately 4.03.", 4.03),
    ],
)
def test_first_number_skips_years_and_reads_words(answer, number):
    assert first_number(answer) == number


def test_any_reference_value_counts_as_right():
    assert is_right("26 customers keep it for a year.", [26.0, 31.0])
    assert is_right("31 customers.", [26.0, 31.0])
    assert not is_right("30 customers.", [26.0, 31.0])


def test_yes_no_reference_must_open_the_answer():
    assert is_right("No, the average CSAT was 3.98.", ["No"])
    assert not is_right("Yes, it was met.", ["No"])


def test_a_name_reference_must_appear_in_the_answer():
    assert is_right("The Team plan has the most active subscriptions.", ["Team"])
    assert not is_right("The Business plan has the most.", ["Team"])


def test_facts_need_every_group_and_ignore_thousands_separators():
    assert has_facts("Up to 1,000 requests per minute.", [["1000"]])
    assert has_facts("By email or live chat.", [["live chat"], ["email"]])
    assert not has_facts("By live chat.", [["live chat"], ["email"]])
