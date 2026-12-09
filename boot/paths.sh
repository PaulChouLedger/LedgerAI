#!/bin/bash
# Where things live on the board. Sourced by boot/start_aura.sh and
# setup/install_board.sh; not meant to be run.
#
# Nothing here names an account or a folder. The repo is wherever this file
# is, and the account is whoever runs the script, so the same code works
# under any user and any folder name.

# Repo root: the parent of the folder this file is in.
AURA_REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# The Python environment that setup/install_board.sh builds and the app runs in.
AURA_VENV_DIR="$HOME/aura-env"
