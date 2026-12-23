"""Ask ApplyDesk's native launcher for a resume file; only the user's own selection grants access."""

import os
import subprocess
from pathlib import Path

from .lifecycle import launcher_path

PICKER_TIMEOUT = 300  # Seconds the macOS open panel may stay up before the task gives up.


def choose_resume():
    """Return only the path chosen in ApplyDesk's native panel, or None on cancellation."""
    try:
        result = subprocess.run([str(launcher_path()), "--choose-resume"], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=PICKER_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError("The file picker could not finish. Reopen Profile and choose your resume again.") from None
    if result.returncode == 0 and not result.stdout:
        return None
    path = Path(os.fsdecode(result.stdout))
    if result.returncode or not path.is_absolute() or "\x00" in str(path):
        raise RuntimeError("The file picker could not confirm the selected resume.")
    return path
