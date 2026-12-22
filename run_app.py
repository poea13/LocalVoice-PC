"""PyInstaller entry point for LocalVoice PC with safe crash logging."""

import multiprocessing
import os
from pathlib import Path
import sys
import traceback


def _write_crash_log(text: str) -> None:
    try:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "LocalVoicePC"
        base.mkdir(parents=True, exist_ok=True)
        (base / "startup.log").write_text(text, encoding="utf-8")
    except Exception:
        pass


if __name__ == "__main__":
    multiprocessing.freeze_support()
    try:
        from localvoice_pc.app import main

        raise SystemExit(main(sys.argv[1:]))
    except SystemExit:
        raise
    except Exception:
        _write_crash_log(traceback.format_exc())
        raise SystemExit(1)
