import base64
import threading
import time
from pathlib import Path
from typing import Callable, TypeVar
from urllib.parse import urlparse

import requests
import urllib3

from config import LOGIN_URL, CANHOTOS_URL, QUERY_HEADERS
from utils.status import CONNECTION_FAILED, SEARCH_NO_CTE, SEARCH_NOT_FOUND, SEARCH_OK

UPLOAD_TIMEOUT = (5, 45)

# (connect, read). The first request after opening the app is often slow (cold connection);
# the retries in _get_json absorb that instead of a single very long timeout.
TIMEOUT = (5, 25)
RETRY_DELAYS = (1, 2, 4)
MAX_RETRY_AFTER = 30

T = TypeVar("T")


class ConnectionFailed(Exception):
    """The server stayed unreachable or unstable after every retry."""


class SessionExpired(Exception):
    """The server answered 401/403: the auth-token is no longer valid."""


class Cancelled(Exception):
    """The user cancelled the task while a retry was waiting."""


class SessionLost(Exception):
    """The session expired and logging in again did not work: the user must log in manually."""


def _wait(seconds: float, stop: threading.Event | None = None) -> None:
    if stop is None:
        time.sleep(seconds)
    elif stop.wait(seconds):
        raise Cancelled()


def _retry_after(resp: requests.Response, default: float) -> float:
    try:
        seconds = float(resp.headers.get("Retry-After", ""))
    except ValueError:  # missing, or an HTTP date
        return default
    return min(max(seconds, 0), MAX_RETRY_AFTER)


def _get_json(
    session: requests.Session,
    url: str,
    *,
    params: dict | None = None,
    headers: dict | None = None,
    stop: threading.Event | None = None,
) -> dict:
    """GET that retries timeouts, connection errors, 429/5xx and non-JSON bodies (e.g. an HTML login page)."""
    delays = iter(RETRY_DELAYS)
    while True:
        rate_limited: requests.Response | None = None
        try:
            resp = session.get(url, params=params, headers=headers, timeout=TIMEOUT)
        except (requests.Timeout, requests.ConnectionError) as e:
            last_error: Exception = e
        else:
            if resp.status_code in (401, 403):
                raise SessionExpired(f"HTTP {resp.status_code}")
            if resp.status_code == 429 or resp.status_code >= 500:
                last_error = requests.HTTPError(f"HTTP {resp.status_code}", response=resp)
                if resp.status_code == 429:
                    rate_limited = resp
            else:
                resp.raise_for_status()
                try:
                    return resp.json()
                except ValueError as e:
                    last_error = e

        delay = next(delays, None)
        if delay is None:
            raise ConnectionFailed(str(last_error)) from last_error
        _wait(_retry_after(rate_limited, delay) if rate_limited is not None else delay, stop)


def friendly_error(e: Exception) -> str:
    if isinstance(e, ConnectionFailed):
        return CONNECTION_FAILED
    if isinstance(e, SessionExpired):
        return "Sessão expirada"
    if isinstance(e, requests.exceptions.ConnectionError):
        return "Sem conexão com o servidor"
    if isinstance(e, requests.exceptions.Timeout):
        return "Tempo de resposta esgotado"
    return str(e)[:80]


def login(session: requests.Session, email: str, password: str) -> str:
    """POST login. Injects auth-token into the session and returns the user name."""
    domain = urlparse(LOGIN_URL).netloc
    resp = session.post(
        LOGIN_URL,
        json={"email": email, "senha": password, "url": f"https://{domain}/"},
        timeout=TIMEOUT,
    )
    if not resp.ok:
        raise ValueError("E-mail ou senha inválidos.")
    data  = resp.json()
    token = data.get("id")
    if not token:
        raise ValueError("Resposta inesperada do servidor.")
    session.cookies.set("auth-token", token, domain=domain)
    return data.get("usuario", {}).get("nome", "")


def call_with_relogin(fn: Callable[[], T], relogin: Callable[[], object] | None) -> T:
    """Run fn(); when the session expired, log in again once and repeat it. Without `relogin`, an expired session
    is lost."""
    try:
        return fn()
    except SessionExpired:
        pass
    if relogin is None:
        raise SessionLost("no way to log in again")
    try:
        relogin()
    except Exception as e:
        raise SessionLost("login again failed") from e
    try:
        return fn()
    except SessionExpired as e:
        raise SessionLost("session expired again after login") from e


def warm_up(session: requests.Session, invoice_num: int) -> None:
    """One light request before a search, so the slow first (cold) connection doesn't hit a real query.
    Any failure is ignored: the search itself has retries."""
    try:
        session.get(
            CANHOTOS_URL, headers=QUERY_HEADERS, params={"limit": 1, "numero": invoice_num, "offset": 0},
            timeout=TIMEOUT,
        )
    except requests.RequestException:
        pass


def get_invoice(
    session: requests.Session, invoice_num: int, stop: threading.Event | None = None,
) -> tuple[str, str, str]:
    """GET invoice by number. Returns (cte_number, status_label, has_image)."""
    for attempt in range(2):
        data = _get_json(
            session, CANHOTOS_URL, headers=QUERY_HEADERS,
            params={"limit": 40, "numero": invoice_num, "offset": 0}, stop=stop,
        )
        if data.get("data"):
            item = data["data"][0]
            cte = item.get("numeroCte")
            has_image = item.get("possuiImagem", "-")
            if cte:
                return str(cte), SEARCH_OK, has_image
            return "-", SEARCH_NO_CTE, has_image
        if attempt == 0:
            _wait(0.5, stop)
    return "-", SEARCH_NOT_FOUND, "-"


def get_invoice_for_upload(
    session: requests.Session, invoice_num: str, stop: threading.Event | None = None,
) -> tuple[str | None, str]:
    """GET invoice for upload. Returns (oid, api_status) or (None, error_label)."""
    data = _get_json(
        session,
        CANHOTOS_URL,
        headers=QUERY_HEADERS,
        params={
            "canhotoComImagemInvalidada": "false",
            "canhotoSemCte": "false",
            "canhotoSemDataEntrega": "false",
            "canhotoSemImagem": "false",
            "limit": 40,
            "numero": invoice_num,
            "offset": 0,
        },
        stop=stop,
    )
    if not data.get("data"):
        return None, "Não encontrada"
    item = data["data"][0]
    return item.get("oid"), item.get("status", "")


def get_invoice_details(session: requests.Session, oid: str, stop: threading.Event | None = None) -> dict:
    """GET full invoice record by oid."""
    headers = {**QUERY_HEADERS, "programa": "Canhoto"}
    return _get_json(session, f"{CANHOTOS_URL}/{oid}", headers=headers, stop=stop)


def upload_invoice(
    session: requests.Session,
    invoice_num: str,
    file_path: Path,
    full_data: dict,
    batch_date: str,
    stop: threading.Event | None = None,
) -> tuple[bool, str | None]:
    """POST invoice image upload. Returns (success, error_message).

    The portal refuses a second image for the same receipt, so the POST is only retried when the
    connection was never made; anything else (read timeout, aborted connection) may already have
    saved the image and fails right away.
    """
    with open(file_path, "rb") as f:
        base64_img = base64.b64encode(f.read()).decode()

    if not full_data.get("documentoIndustria", {}).get("dataEntrega"):
        full_data["documentoIndustria"]["dataEntrega"] = batch_date

    payload = {
        **full_data,
        "base64": base64_img,
        "nomeImagem": f"{invoice_num}.jpeg",
        "dataEntregaAlterada": True,
        "validaDataEntrega": True,
    }
    headers = {**QUERY_HEADERS, "programa": "Canhoto"}
    delays = iter(RETRY_DELAYS)
    while True:
        try:
            resp = session.post(f"{CANHOTOS_URL}/salvar", headers=headers, json=payload, timeout=UPLOAD_TIMEOUT)
            break
        except (requests.Timeout, requests.ConnectionError) as e:
            delay = next(delays, None)
            if not _is_connect_failure(e) or delay is None:
                raise ConnectionFailed(str(e)) from e
            _wait(delay, stop)

    if resp.status_code in (401, 403):
        raise SessionExpired(f"HTTP {resp.status_code}")
    if not resp.ok:
        return False, resp.text[:200]
    return True, None


def _is_connect_failure(e: Exception) -> bool:
    """True when the request certainly never reached the server (refused, DNS, connect timeout)."""
    if isinstance(e, requests.ConnectTimeout):
        return True
    if isinstance(e, requests.ConnectionError) and e.args:
        return isinstance(getattr(e.args[0], "reason", None), urllib3.exceptions.NewConnectionError)
    return False
