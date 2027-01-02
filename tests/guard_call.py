"""Call one of the agent folder's guard scripts as its client does: one event in, an exit code and a refusal out."""

import contextlib
import io
import os
import runpy
import subprocess
import sys
import traceback
from types import SimpleNamespace
from unittest.mock import patch


def run_guard(script, raw, data_dir, *, cwd=None, launch=False):
    """Run the whole script in this process, or, with launch, in a Python of its own as the client starts it."""
    if launch:
        return subprocess.run([sys.executable, "-I", str(script)], input=raw, capture_output=True, text=True, timeout=10, cwd=cwd,
                              env={**os.environ, "APPLYDESK_DATA_DIR": str(data_dir)})
    out, err, code = io.StringIO(), io.StringIO(), 0
    with (patch.dict(os.environ, {"APPLYDESK_DATA_DIR": str(data_dir)}), patch.object(sys, "stdin", io.StringIO(raw)),
          contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), contextlib.chdir(cwd or os.getcwd())):
        try:
            runpy.run_path(str(script), run_name="__main__")
        except SystemExit as end:
            code = end.code or 0
        except BaseException:  # Python would print this and end with 1.
            traceback.print_exc()
            code = 1
    return SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr=err.getvalue())
