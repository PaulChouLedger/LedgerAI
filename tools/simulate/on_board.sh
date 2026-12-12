#!/bin/bash
# On a board: put a scenario's questions to the app there, and keep what the
# board did meanwhile. Asked is the index the board's own ingest made of what
# was uploaded to it (data/embeddings/index.npz), a copy of it: nothing of the
# board's data is changed, and nothing is written but the run's own folder.
#
#   tools/simulate/on_board.sh NAME SCENARIO [--model FILE] [--spoken DIR] [--documents] [more for ask.py or simulate.py]
#
#   NAME           the run. Everything is kept in ~/rag-runs/NAME/: report.json, app.log,
#                  run.log (what the tool printed) and tegrastats.log (power, memory, heat).
#   SCENARIO       a folder with questions.json (and documents/, for --documents).
#   --model FILE   answer with this file of models/ instead of the one the board is set to
#                  (models/llm_model), for this run only; the board stays set as it is.
#   --spoken DIR   say the questions to the app's listener (simulate.py): the wake word, Whisper
#                  on the GPU and the voice are the board's, the microphone and the loudspeaker
#                  are stood in for. DIR has the user's voice, made on a Mac by a run of
#                  simulate.py with --spoken DIR; a board has no voice to say them with.
#                  Without it the questions are asked in text (ask.py).
#   --documents    index the scenario's own documents for the run, in place of the board's index.
#
# The app has to be stopped first (the lead does that): it holds the GPU's
# memory, and the models would be loaded a second time beside it.
#
# The environment is the one boot/start_aura.sh gives the app.
set -u

usage() { sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }
[ $# -ge 2 ] || usage
name="$1"; scenario="$2"; shift 2

source "$(dirname "${BASH_SOURCE[0]}")/../../boot/paths.sh"      # AURA_REPO_DIR and AURA_VENV_DIR

tool="ask.py"; own_documents=""; index_given=""
arguments=()
while [ $# -gt 0 ]; do
    case "$1" in
        --model)
            [ $# -ge 2 ] || usage
            [ -f "$AURA_REPO_DIR/models/$2" ] || { echo "models/ has no $2. It has:" >&2; ls "$AURA_REPO_DIR/models" | grep '\.gguf$' >&2; exit 2; }
            arguments+=(--set "llm.engine.LLM_MODEL_FILE=\"$2\"" --set 'llm.engine.LLM_CHOICE_NAME="not_the_boards_choice_for_this_run"')
            shift 2 ;;
        --spoken)
            [ $# -ge 2 ] || usage
            tool="simulate.py"; arguments+=(--spoken "$2"); shift 2 ;;
        --documents) own_documents=1; shift ;;
        --index) index_given=1; arguments+=("$1"); shift ;;
        *) arguments+=("$1"); shift ;;
    esac
done

[ -f "$scenario/questions.json" ] || { echo "$scenario has no questions.json" >&2; exit 2; }
if systemctl is-active --quiet aura4.service; then
    echo "The app is running (aura4.service). It holds the GPU's memory: have it stopped for the run, and started again after." >&2
    exit 2
fi
if [ -z "$own_documents" ] && [ -z "$index_given" ]; then
    index="$AURA_REPO_DIR/data/embeddings/index.npz"
    [ -f "$index" ] || { echo "The board has no index yet ($index): upload the documents first, or give --documents." >&2; exit 2; }
    arguments+=(--index "$index")
fi

out="$HOME/rag-runs/$name"
[ -e "$out" ] && { echo "$out is there already; give the run another name." >&2; exit 2; }
mkdir -p "$HOME/rag-runs"

source "$AURA_VENV_DIR/bin/activate"         # the stand-in loudspeaker (bin/aplay) is run by this Python too
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export OMP_WAIT_POLICY=PASSIVE OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 GOTO_NUM_THREADS=2

stats="$HOME/rag-runs/$name.tegrastats.log"; log="$HOME/rag-runs/$name.run.log"
rm -f "$stats"
watcher=""
if command -v tegrastats >/dev/null; then
    tegrastats --interval 2000 --logfile "$stats" &
    watcher=$!
fi
python "$AURA_REPO_DIR/tools/simulate/$tool" "$scenario" --out "$out" ${arguments[@]+"${arguments[@]}"} 2>&1 | tee "$log"
code=${PIPESTATUS[0]}
if [ -n "$watcher" ]; then
    kill "$watcher" 2>/dev/null
    tegrastats --stop >/dev/null 2>&1
fi
if [ -d "$out" ]; then
    [ -f "$stats" ] && mv "$stats" "$out/tegrastats.log"
    mv "$log" "$out/run.log"
    echo "Kept in $out"
fi
exit "$code"
