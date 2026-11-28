"""Entry point of the "Enviar planilha" uploader. A separate program from script.py: it has its own config file
(enviar_planilha.env, with the Supabase secret key) and its own build (build_enviar.ps1)."""
import ctypes
import logging
import sys
from pathlib import Path

import customtkinter as ctk

# The code lives in src/; the .exe is built with --paths src, so this only matters when running from source.
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from sheet_sync.window import SendSheetWindow  # noqa: E402

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("green")

if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    # Its own taskbar entry and icon, apart from Python and from the Canhotos app
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("enviar-planilha")
    SendSheetWindow().mainloop()
