#!/bin/zsh -f
# Run an agent in this folder, or serve ApplyDesk over stdio when the agent calls --mcp.
set -eu
if (( $# == 0 )); then
  print -u2 "Usage: ./start.sh codex | ./start.sh claude --chrome | ./start.sh --mcp"
  exit 2
fi
here="${0:A:h}"
root="${here:h}"
installed="$HOME/Library/Application Support/ApplyDesk-venv/bin/python"
if [[ -z "${APPLYDESK_PYTHON:-}" ]]; then
  APPLYDESK_PYTHON="$root/.venv/bin/python"
  # A packaged copy uses the interpreter shipped alongside Program.
  if [[ -f "${root:h}/../Info.plist" && -x "${root:h}/Runtime/python/bin/python3" ]]; then
    APPLYDESK_PYTHON="${root:h}/Runtime/python/bin/python3"
  fi
  [[ -x "$APPLYDESK_PYTHON" ]] || APPLYDESK_PYTHON="$installed"
fi
if [[ ! -x "$APPLYDESK_PYTHON" ]]; then
  print -u2 "Install ApplyDesk first. See README.md in this folder."
  exit 1
fi
export APPLYDESK_PYTHON="${APPLYDESK_PYTHON:a}"
export APPLYDESK_DATA_DIR="${APPLYDESK_DATA_DIR:-$HOME/Library/Application Support/ApplyDesk}"

if [[ "$1" == --mcp ]]; then
  shift
  # Import from this checkout even if the interpreter also has an older ApplyDesk installed.
  if [[ -f "$root/applydesk/mcp_helper.py" ]]; then
    cd "$root"
    exec "$APPLYDESK_PYTHON" -E -s -B -m applydesk.mcp_helper "$@"
  fi
  exec "$APPLYDESK_PYTHON" -I -m applydesk.mcp_helper "$@"
fi

# Let the helper start the matching service on demand for the requested data folder.
cd "$here"
exec "$@"
