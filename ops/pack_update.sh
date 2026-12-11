#!/bin/bash
# Pack this tree the way a deploy copies it, and write the file a puck reads.
#
#   ops/pack_update.sh                         writes scratch/update/
#   ops/pack_update.sh /tmp/aura-update
#
# Serve that folder (python3 -m http.server, in it) and put the address of
# manifest.json, one line, in the puck's data/update_url. The pack has no
# .git, no .env, no data and no models: those stay on the puck.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
out="${1:-$root/scratch/update}"
mkdir -p "$out"
commit="$(git -C "$root" rev-parse HEAD)"
tar -C "$root" -cf "$out/pack.tar" \
    --exclude .git --exclude .venv --exclude .venv-sim --exclude .venv-ui \
    --exclude .env --exclude data --exclude models --exclude scratch \
    --exclude '*.gguf' --exclude '__pycache__' --exclude .DS_Store \
    --exclude pack.tar --exclude manifest.json \
    .
checksum="$(shasum -a 256 "$out/pack.tar" | awk '{print $1}')"
# The address is filled when the folder is being served. Until then the
# puck can be pointed at this machine: replace HOST and PORT.
cat > "$out/manifest.json" <<EOF
{"commit": "$commit", "sha256": "$checksum", "url": "http://HOST:PORT/pack.tar"}
EOF
echo "commit: $commit"
echo "sha256: $checksum"
echo "wrote:  $out/pack.tar"
echo "wrote:  $out/manifest.json"
