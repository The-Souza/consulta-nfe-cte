import ctypes
import sys
from pathlib import Path

import customtkinter as ctk

# The code lives in src/; the .exe is built with --paths src, so this only matters when running from source.
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from config import APP_NAME  # noqa: E402
from ui.app import App  # noqa: E402

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("green")

if __name__ == "__main__":
    # Registers the app with Windows so its icon shows on the taskbar
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_NAME)
    App().mainloop()
