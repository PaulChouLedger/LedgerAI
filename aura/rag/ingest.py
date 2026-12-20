"""What the ingest's unit of before 18 December runs: it becomes boot/start_ingest.sh.

That unit names this file (`python3 -u .../aura/rag/ingest.py`), and a unit is root's once it is
installed: a pack of the pucks' update cannot change it. The ingest that was here was deleted on
19 December; a puck that took a pack without this file started nothing and read no document.
So the file stays, as this, until no puck has a unit that names it. It is no part of the ingest.
"""
import os
from pathlib import Path

script = Path(__file__).resolve().parents[2] / "boot" / "start_ingest.sh"
os.execv(script, [str(script)])
