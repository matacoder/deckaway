# shellcheck shell=bash
# Sourced by the commands beside it: on a Mac the panel's own Python comes first, the system's may be too old.
panel_python="$HOME/.local/share/agent-deck/venv/bin"
[ ! -x "$panel_python/python3" ] || export PATH="$panel_python:$PATH"
