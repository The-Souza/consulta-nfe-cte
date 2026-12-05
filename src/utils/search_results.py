"""Filters, counts and texts of the search screen, kept out of the UI so they can be tested.

A result row is the dict built by the search worker: {"NF-e", "CT-e", "Imagem", "Status", "Motorista", "Entrega"}.
In a search by CT-e, a CT-e with no invoice in the sheet has a row of its own ("NF-e" is "-").
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Iterable, Mapping

from drivers import Delivery
from utils.status import (
    CONNECTION_FAILED,
    CTE_NOT_IN_SHEET,
    CTE_WITHOUT_INVOICES,
    SEARCH_NO_CTE,
    SEARCH_NOT_FOUND,
    SEARCH_OK,
)

Row = dict
_NO_CTE = ("-", "")

NO_DRIVER = ""  # "Motorista" of an invoice that isn't in the drivers sheet
NO_DRIVER_LABEL = "Sem motorista na planilha"

CHIPS: list[tuple[str, str, Callable[[Row], bool]]] = [
    ("all",        "Todos",            lambda r: True),
    ("ok",         "Com CT-e",         lambda r: r["Status"] == SEARCH_OK),
    ("no_cte",     "Sem CT-e",         lambda r: r["Status"] == SEARCH_NO_CTE),
    ("not_found",  "Não cadastrada",   lambda r: r["Status"] == SEARCH_NOT_FOUND),
    ("no_image",   "Sem imagem",       lambda r: r.get("Imagem") == "Não"),
    ("connection", "Falha de conexão", lambda r: r["Status"] == CONNECTION_FAILED),
]
_PREDICATES = {key: predicate for key, _, predicate in CHIPS}


def chip_counts(rows: list[Row]) -> dict[str, int]:
    return {key: sum(1 for r in rows if predicate(r)) for key, predicate in _PREDICATES.items()}


def visible_rows(rows: list[Row], chip: str, cte: str | None = None, driver: str | None = None) -> list[Row]:
    """Rows shown in the table, in query order. A selected CT-e takes precedence over the chip;
    a selected driver narrows the chip (NO_DRIVER picks the invoices outside the sheet)."""
    if cte is not None:
        return [r for r in rows if r["CT-e"] == cte]
    predicate = _PREDICATES[chip]
    if driver is not None:
        rows = _invoices_only(rows)  # as the side panel counts them: a CT-e outside the sheet has no driver
    return [r for r in rows if predicate(r) and (driver is None or r["Motorista"] == driver)]


@dataclass(frozen=True)
class DriverGroup:
    driver: str
    count: int
    dates: list[date] = field(default_factory=list)  # unique delivery dates, in order


def driver_groups(rows: list[Row]) -> list[DriverGroup]:
    """Invoices per driver for the side panel: most invoices first, ties by name, and the invoices
    outside the sheet always last."""
    counts: Counter[str] = Counter()
    dates: dict[str, set[date]] = defaultdict(set)
    for r in _invoices_only(rows):
        counts[r["Motorista"]] += 1
        if r["Entrega"]:
            dates[r["Motorista"]].add(r["Entrega"])
    groups = [DriverGroup(driver, count, sorted(dates[driver])) for driver, count in counts.items()]
    return sorted(groups, key=lambda g: (g.driver == NO_DRIVER, -g.count, g.driver.casefold()))


def driver_filter_text(count: int, driver: str, chip: str) -> str:
    """Filter bar above the table while a driver is picked in the side panel."""
    shown = f"Mostrando {_count(count, 'NF-e', 'NF-es')}"
    no_image = chip == "no_image"
    if driver == NO_DRIVER:
        return f"{shown} {'sem imagem e ' if no_image else ''}sem motorista na planilha"
    return f"{shown} de {driver}{' sem imagem' if no_image else ''}"


def cte_multiplicity(rows: list[Row]) -> dict[str, int]:
    """How many invoices of the query share each CT-e (for the "×N" mark)."""
    return dict(Counter(r["CT-e"] for r in _invoices_only(rows) if r["CT-e"] not in _NO_CTE))


def cte_counts(rows: list[Row]) -> list[tuple[str, int]]:
    """CT-es of the query with how many invoices each one groups, most invoices first.
    Ties follow the CT-e number, so the panel order doesn't change between redraws."""
    def order(item: tuple[str, int]) -> tuple:
        cte, count = item
        number = (0, int(cte), "") if cte.isdigit() else (1, 0, cte)
        return (-count, *number)

    return sorted(cte_multiplicity(rows).items(), key=order)


def cte_invoices(ctes: list[int], found: Mapping[int, Iterable[int]]) -> list[int]:
    """The invoices to query in a search by CT-e: CT-e by CT-e in the query order, each one's invoices as
    `found` lists them (ascending), and an invoice of two CT-es once."""
    invoices: dict[int, None] = {}
    for cte in ctes:
        invoices.update(dict.fromkeys(found.get(cte, ())))
    return list(invoices)


def missing_cte_rows(ctes: list[int], found: Mapping[int, Iterable[int]],
                     loads: Mapping[int, Delivery] | None = None) -> list[Row]:
    """One row per CT-e of the query without invoices, in the query order. A CT-e in `loads` is in the sheet
    with only the row of its load (issued with a single XML): it shows that row's driver and date."""
    loads = loads or {}
    rows = []
    for cte in ctes:
        if cte in found:
            continue
        load = loads.get(cte)
        rows.append({
            "NF-e": "-", "CT-e": str(cte), "Imagem": "-",
            "Status": CTE_WITHOUT_INVOICES if load else CTE_NOT_IN_SHEET,
            "Motorista": load.driver if load else NO_DRIVER, "Entrega": load.date if load else None,
        })
    return rows


def _invoices_only(rows: list[Row]) -> list[Row]:
    """Without the rows of CT-es with no invoice: they are no invoice of their CT-e nor of any driver."""
    return [r for r in rows if r["Status"] not in (CTE_NOT_IN_SHEET, CTE_WITHOUT_INVOICES)]


def _count(n: int, singular: str, plural: str) -> str:
    return f"{n:,}".replace(",", ".") + " " + (singular if n == 1 else plural)


def row_key(row: Row) -> int | str:
    """The invoice of the row; a CT-e without invoices has none ("-"), so it is keyed by its CT-e."""
    return row["NF-e"] if isinstance(row["NF-e"], int) else f"cte:{row['CT-e']}"


_CTE_UNAVAILABLE = {
    "off": "A busca por CT-e precisa da planilha de entregas, que não está configurada. A busca por NF-e continua "
           "funcionando.",
    "failed": "Não foi possível ler a planilha de entregas. Tente de novo em instantes ou busque por NF-e.",
}


def cte_unavailable_text(state: str) -> str:
    """Why a search by CT-e could not run (R24): the sheet is off or could not be read."""
    return _CTE_UNAVAILABLE[state]


def status_text(total: int, failures: int, elapsed: float, ctes: int | None = None) -> str:
    """`total` counts the invoices only; a search by CT-e also says how many CT-es it looked for."""
    minutes, seconds = divmod(int(elapsed), 60)
    parts = ["Consulta concluída", _count(total, "NF-e", "NF-es")]
    if ctes is not None:
        parts.insert(1, _count(ctes, "CT-e", "CT-es"))
    if failures:
        parts.append(f"{failures} com falha")
    parts.append(f"{minutes:02d}:{seconds:02d}")
    return " · ".join(parts)
