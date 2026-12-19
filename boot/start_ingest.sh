#!/bin/bash
# start_ingest.sh — What aura-ingest.service runs: the ingest of the tree that
# is in place, with the Python environment the app runs in.
#
# The unit names this script and no file of aura/. A unit's file is root's:
# setup/install_board.sh --stage units writes it, and neither ops/deploy.sh
# nor a pack of the pucks' update can change it. On 18 December the ingest
# moved from aura/rag/ingest.py to aura/ingest/run.py, and the unit named the
# file: a board that got the new tree and not the new unit went on running the
# old ingest, and she found no document. Where the ingest is, is said here, in
# the tree, so the next move comes with the code.
#
# It becomes the ingest (exec), so the process systemd knows is the ingest's
# own: what it is told reaches the ingest, and the app finds by that process
# which tree the ingest was started from (aura/device/update.py).
set -e

# AURA_REPO_DIR and AURA_VENV_DIR
source "$(dirname "${BASH_SOURCE[0]}")/paths.sh"

exec "$AURA_VENV_DIR/bin/python3" -u "$AURA_REPO_DIR/aura/ingest/run.py"
