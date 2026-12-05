import time

import pytest

from utils.nfe_query import MAX_CTES, MAX_INVOICES, parse_query

INVALID = "Formato não reconhecido"


# valid input ------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["4516661", "  4516661  ", "\t4516661\n"])
def test_single_invoice(text):
    parsed = parse_query(text)

    assert parsed.valid
    assert parsed.invoices == [4516661]
    assert parsed.label == "1 NF-e"


def test_range():
    parsed = parse_query("4516661-4516680")

    assert parsed.valid
    assert parsed.invoices == list(range(4516661, 4516681))
    assert parsed.label == "Faixa · 20 NF-es"


@pytest.mark.parametrize("text", ["4516661 - 4516680", "4516661 -4516680", "4516661-  4516680"])
def test_range_with_spaces_around_the_hyphen(text):
    parsed = parse_query(text)

    assert parsed.invoices == list(range(4516661, 4516681))
    assert parsed.label == "Faixa · 20 NF-es"


def test_ranges_with_spaces_inside_a_list():
    assert parse_query("1 - 3, 10").invoices == [1, 2, 3, 10]


def test_range_of_one_is_a_single_invoice():
    parsed = parse_query("4516661-4516661")

    assert parsed.invoices == [4516661]
    assert parsed.label == "1 NF-e"


@pytest.mark.parametrize("text", ["1, 2, 3", "1;2;3", "1 2 3", "1\n2\n3", "1,\r\n2 ;\t3", "1,,2;;3"])
def test_list_with_any_separator(text):
    parsed = parse_query(text)

    assert parsed.invoices == [1, 2, 3]
    assert parsed.label == "Lista · 3 NF-es"


def test_range_inside_a_list():
    parsed = parse_query("1-3, 10")

    assert parsed.invoices == [1, 2, 3, 10]
    assert parsed.label == "Lista · 4 NF-es"


def test_repeated_invoices_are_queried_once_in_first_order():
    parsed = parse_query("5, 1, 5, 2-3, 1")

    assert parsed.invoices == [5, 1, 2, 3]
    assert parsed.label == "Lista · 4 NF-es"


def test_leading_zeros_are_ignored():
    assert parse_query("00123").invoices == [123]


# empty and invalid ------------------------------------------------------------------

@pytest.mark.parametrize("text", ["", "   ", "\n", ", ;"])
def test_empty_text_has_no_label(text):
    parsed = parse_query(text)

    assert not parsed.valid
    assert parsed.invoices == []
    assert parsed.label == ""


@pytest.mark.parametrize("text", ["abc", "12a", "1-", "-5", "20-10", "1--5", "1-2-3", "1, x", "4516661.0"])
def test_invalid_format(text):
    parsed = parse_query(text)

    assert not parsed.valid
    assert parsed.invoices == []
    assert parsed.label == INVALID


# limits -----------------------------------------------------------------------------

def test_maximum_is_accepted():
    parsed = parse_query(f"1-{MAX_INVOICES}")

    assert parsed.valid
    assert len(parsed.invoices) == MAX_INVOICES


def test_above_maximum_is_refused():
    parsed = parse_query("1-200, 9000")

    assert not parsed.valid
    assert parsed.invoices == []
    assert parsed.label == "Máximo de 200 NF-es por consulta"


def test_single_range_above_maximum_is_refused():
    parsed = parse_query("1-201")

    assert not parsed.valid
    assert parsed.label == "Máximo de 200 NF-es por consulta"


@pytest.mark.parametrize(("text", "valid"), [("1-150, 100-200", True), ("1-150, 100-201", False)])
def test_overlapping_ranges_count_unique_invoices(text, valid):
    assert parse_query(text).valid is valid


def test_repeated_numbers_count_once_toward_the_limit():
    parsed = parse_query("1-200, 5, 200")

    assert parsed.valid
    assert len(parsed.invoices) == 200


def test_huge_range_is_refused_without_building_the_list():
    start = time.perf_counter()

    parsed = parse_query("1-999999999")

    assert not parsed.valid
    assert time.perf_counter() - start < 0.1


# worded for CT-e (R20) --------------------------------------------------------------

@pytest.mark.parametrize(("text", "label"), [
    ("181234", "1 CT-e"),
    ("181234-181253", "Faixa · 20 CT-es"),
    ("181234, 181240;181250\n181251", "Lista · 4 CT-es"),
    ("181234 181240-181242", "Lista · 4 CT-es"),
])
def test_labels_for_cte(text, label):
    parsed = parse_query(text, noun="CT-e")

    assert parsed.valid
    assert parsed.label == label


def test_cte_numbers_are_parsed_as_invoices_are():
    assert parse_query("181240, 181234-181236, 181235", noun="CT-e").invoices == [181240, 181234, 181235, 181236]


def test_cte_maximum_is_accepted():
    parsed = parse_query(f"1-{MAX_CTES}", noun="CT-e")

    assert parsed.valid
    assert len(parsed.invoices) == MAX_CTES


def test_above_cte_maximum_is_refused():
    # A CT-e groups about 12 invoices: 50 CT-es already query some 600 of them in the portal
    parsed = parse_query(f"1-{MAX_CTES + 1}", noun="CT-e")

    assert not parsed.valid
    assert parsed.label == "Máximo de 50 CT-es por consulta"


def test_invalid_format_is_the_same_for_cte():
    assert parse_query("181234-abc", noun="CT-e").label == INVALID
