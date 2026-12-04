import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# Next to the .exe, or at the repo root (above src/) when running from source
_base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
load_dotenv(_base / ".env")

LOGIN_URL    = os.getenv("LOGIN_URL", "")
CANHOTOS_URL = os.getenv("CANHOTOS_URL", "")

# A header missing from the .env is left out, as requests already did with a None value
QUERY_HEADERS: dict[str, str] = {name: value for name, value in {
    "accept":        "application/json, text/plain, */*",
    "programa":      os.getenv("PROGRAMA"),
    "sigla-sistema": os.getenv("SIGLA_SISTEMA"),
    "user-agent":    "Mozilla/5.0",
}.items() if value is not None}

APP_VERSION  = "2.0.0-alpha.7"
APP_NAME     = os.getenv("APP_NAME", "consulta-nfe")
APP_SUBTITLE = os.getenv("APP_SUBTITLE", "")
ICON_FILE    = _base / os.getenv("ICON_FILE", "icon.ico")
TESSERACT_PATH = os.getenv("TESSERACT_PATH", r"C:\Program Files\Tesseract-OCR\tesseract.exe")

# Read-only access to the drivers table; empty values turn the feature off
SUPABASE_URL      = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "")
