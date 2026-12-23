"""Start the ApplyDesk service in the background, without its window, when an agent needs it."""

import subprocess
import sys
import time
from pathlib import Path

START_WAIT = 30  # Seconds to wait for a fresh launch to publish its address.
POLL = 0.25  # Seconds between checks for the published address.
# The launch script beside the package picks the bundled Python inside the app, or the checkout's own.
LAUNCHER = Path(__file__).resolve().parent.parent / "Start ApplyDesk.command"


def start_in_background(data_dir, ready):
    """Launch the service for data_dir and wait until ready() returns its published address, or give up."""
    if sys.platform != "darwin" or not LAUNCHER.is_file():
        return None
    subprocess.Popen([str(LAUNCHER), "--no-open", "--data-dir", str(data_dir)], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    deadline = time.monotonic() + START_WAIT
    while time.monotonic() < deadline:
        address = ready()
        if address:
            return address
        time.sleep(POLL)
    return None
