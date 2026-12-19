#!/bin/sh
# Asks everything the measure counts, one run after another, and counts it.
#
#   tools/simulate/measure/run.sh OUT            # about an hour on a Mac; one model at a time
#   tools/simulate/measure/run.sh OUT BEFORE     # with the figures of an earlier OUT beside them
#
# Five sets, each indexed from its documents and read through for its maps as a device does, then
# the follow-ups of two of them, asked of the index those two runs made, and the conversations of
# one day with what is asked of them a week later (make_recall.py). Each run is a folder in
# OUT with ask.py's report.json and its log beside it (OUT/household.log). A run whose report is
# there is not made again, so a run that was broken off goes on where it was. score.py then counts
# the fifty questions, the follow-ups and the earlier conversations, and writes OUT/measure.txt and
# OUT/measure.json.
out=${1:?the folder for the runs}
before=${2:-}
cd "$(dirname "$0")/../../.." || exit 1
python=.venv-sim/bin/python
mkdir -p "$out" || exit 1

ask() {
    name=$1
    shift
    if [ -f "$out/$name/report.json" ]; then
        echo "$name: there already"
        return
    fi
    rm -rf "${out:?}/$name"
    "$python" tools/simulate/ask.py "$@" --out "$out/$name" > "$out/$name.log" 2>&1
    echo "$name: $(grep -E 'questions came out as expected' "$out/$name.log" | cut -d. -f1)"
}

for set in household whole chat expenses things; do
    ask "$set" "tools/simulate/$set" --maps
done
for set in household things; do
    ask "follow_$set" "tools/simulate/$set" --questions "tools/simulate/measure/follow_$set.json" \
        --index "$out/$set/data/embeddings/ingest.db"
done
ask recall_things tools/simulate/things --questions tools/simulate/measure/recall_things.json \
    --index "$out/things/data/embeddings/ingest.db"

if [ -n "$before" ]; then
    python3 tools/simulate/measure/score.py "$out" --beside "$before" | tee "$out/measure.txt"
else
    python3 tools/simulate/measure/score.py "$out" | tee "$out/measure.txt"
fi
