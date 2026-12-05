from enum import Enum


class Tone(str, Enum):
    """Visual tone of a status; values are keys of `ui.theme.STATUS`."""

    OK = "ok"
    WARNING = "warning"
    ERROR = "error"
    CONNECTION = "connection"
    INFO = "info"
    NEUTRAL = "neutral"


SEARCH_OK = "OK"
SEARCH_NO_CTE = "Sem CT-e"
SEARCH_NOT_FOUND = "Não cadastrada"
CONNECTION_FAILED = "Falha de conexão"
# Search by CT-e: a CT-e with no row in the Supabase, and one with only the row of a load without invoices
CTE_NOT_IN_SHEET = "CT-e não encontrado na planilha"
CTE_WITHOUT_INVOICES = "CT-e sem NF-e na planilha"

_SEARCH_TONES = {
    SEARCH_OK: Tone.OK,
    SEARCH_NO_CTE: Tone.WARNING,
    SEARCH_NOT_FOUND: Tone.ERROR,
    CONNECTION_FAILED: Tone.CONNECTION,
    CTE_NOT_IN_SHEET: Tone.ERROR,
    CTE_WITHOUT_INVOICES: Tone.WARNING,
}


def search_tone(label: str) -> Tone:
    """Tone of a search result; any unknown label is an error message from the API."""
    return _SEARCH_TONES.get(label, Tone.ERROR)
