#!/bin/bash
# Serve the pack ops/pack_update.sh made, from the GitHub release its manifest names.
#
#   ops/serve_update.sh --dry-run [FOLDER]      what the release has and what would be done; changes nothing
#   AURA_LEAD=1 ops/serve_update.sh [FOLDER]    serve it
#
# FOLDER is where ops/pack_update.sh wrote: scratch/update when none is named.
# The release, and the repository it is in, are read from the address in the
# manifest (https://github.com/OWNER/REPO/releases/download/TAG/pack-COMMIT.tar).
# The release has to be there already; this script makes none.
#
# **A puck that looks, at any moment of this, is offered a pack that is there.**
# In this order:
#
#   1. The tar is sent, beside the one that is served, and what GitHub gives
#      back is compared with the manifest's checksum. This is the part that
#      takes minutes and can fail; nothing a puck reads has changed yet.
#   2. The signature and the manifest are sent under names no puck reads
#      (manifest.json.sig.next, manifest.json.next) and compared.
#   3. The two are given their names: four changes of a name, with nothing
#      sent meanwhile. Only in these seconds can a puck meet a manifest
#      without its signature, or a signature that is another manifest's; it
#      then says that the update file could not be fetched, or is not signed
#      by us, changes nothing, and finds the new pack at its next look.
#   4. What a puck is given now is read back and compared.
#   5. The tars of earlier packs are removed, but for the one that was served
#      until now: a puck that is in the middle of fetching it gets it whole.
#
# A pack that carries a bridge (ops/pack_update.sh --bridge: the pack a puck
# with an older apply takes first) has the bridge's tar in FOLDER beside its
# own; it is sent in step 1 as the pack's is, and kept in step 5.
#
# If a change of a name fails, the names are put back as they were and the
# pack that was served is still served. A run that broke off is put right by
# the next run, which begins by looking for what such a run left behind.
#
# Only the lead agent puts a pack where a puck fetches it (CLAUDE.md, "One
# agent leads"): anything but --dry-run needs AURA_LEAD=1 in front of it.
#
# Needs gh (logged in, with the right to change the release), curl and openssl.
#
# Exit code: 0 served (or, with --dry-run, could be), 1 not served and why,
# 64 bad arguments, 77 not the lead.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SENT_AT_MOST=5          # tries for one file
READ_BACK_FOR_S=30      # how long GitHub is given to hand out what it was just given

usage() {
    sed -n '2,7p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
    exit "${1:-64}"
}

dry_run=0
folder=""
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) dry_run=1 ;;
        -h|--help) usage 0 ;;
        -*) echo "unknown option '$1'" >&2; usage ;;
        *) [ -z "$folder" ] || usage; folder="$1" ;;
    esac
    shift
done
folder="${folder:-$root/scratch/update}"

if [ "$dry_run" != 1 ] && [ "${AURA_LEAD:-}" != 1 ]; then
    cat >&2 <<'SAY'
Not served: only the lead agent puts a pack where a puck fetches it
(CLAUDE.md, "One agent leads"). Say in scratch/reports/ which commit should
be served, and tell the user the report is there. A --dry-run is open to everyone.
SAY
    exit 77
fi

say() { echo "[$(date +%H:%M:%S)] $*"; }
no() { echo "Not served: $*" >&2; exit 1; }
sum_of() { openssl dgst -sha256 -r "$1" | awk '{print $1}'; }

for program in gh curl openssl; do
    command -v "$program" > /dev/null || no "this needs the program $program"
done

# --- What is to be served ---------------------------------------------------
manifest="$folder/manifest.json"
signature="$folder/manifest.json.sig"
[ -f "$manifest" ] && [ -f "$signature" ] || no "$folder has no manifest.json and manifest.json.sig (ops/pack_update.sh writes them)"
field() { sed -n "s/.*\"$1\": \"\{0,1\}\([^\",}]*\)\"\{0,1\}[,}].*/\1/p" "$manifest"; }
commit="$(field commit)"; checksum="$(field sha256)"; size="$(field size)"; url="$(field url)"
case "$url" in
    https://github.com/*/*/releases/download/*/*) ;;
    *) no "the manifest's address is not a GitHub release's (https://github.com/OWNER/REPO/releases/download/TAG/...): $url" ;;
esac
rest="${url#https://github.com/}"
owner="${rest%%/*}"; rest="${rest#*/}"
repo="${rest%%/*}"; rest="${rest#*/releases/download/}"
tag="${rest%%/*}"
tar_name="${rest#*/}"
case "$tar_name" in
    */*|""|manifest.json*) no "the manifest names no tar this release could hold: $url" ;;
    pack*.tar) ;;
    *) no "the manifest's tar is not named pack....tar: $tar_name" ;;
esac
base="https://github.com/$owner/$repo/releases/download/$tag"
tar_file="$folder/$tar_name"
[ -f "$tar_file" ] || no "$folder has no $tar_name, which its manifest names"
[ "$(wc -c < "$tar_file" | tr -d ' ')" = "$size" ] || no "$tar_name is not the size the manifest says"
[ "$(sum_of "$tar_file")" = "$checksum" ] || no "$tar_name is not the pack the manifest was signed for (another checksum)"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
# Signed by the key the pack itself carries: the key its pucks will check the next pack with.
if ! tar -xOf "$tar_file" aura/device/update_key.pub > "$work/key.pub" 2> /dev/null \
        || ! openssl dgst -sha256 -verify "$work/key.pub" -signature "$signature" "$manifest" > /dev/null 2>&1; then
    no "the manifest is not signed with the key that is in the pack (aura/device/update_key.pub)"
fi
# The bridge, when the manifest carries one: its own signed manifest, whose tar has to be in this release too.
bridge_tar=""
bridge_b64="$(sed -n 's/.*"bridge": {"manifest": "\([A-Za-z0-9+\/=]*\)".*/\1/p' "$manifest")"
if [ -n "$bridge_b64" ]; then
    printf '%s' "$bridge_b64" | openssl base64 -d -A > "$work/bridge.json" 2> /dev/null \
        || no "the manifest's bridge cannot be read"
    bfield() { sed -n "s/.*\"$1\": \"\{0,1\}\([^\",}]*\)\"\{0,1\}[,}].*/\1/p" "$work/bridge.json"; }
    bridge_commit="$(bfield commit)"; bridge_sum="$(bfield sha256)"; bridge_size="$(bfield size)"; bridge_url="$(bfield url)"
    case "$bridge_url" in
        "$base"/pack*.tar) bridge_tar="${bridge_url#"$base"/}" ;;
        *) no "the bridge's tar is not in this release ($base): $bridge_url" ;;
    esac
    case "$bridge_tar" in */*|"$tar_name") no "the bridge names no tar of its own in this release: $bridge_url" ;; esac
    bridge_file="$folder/$bridge_tar"
    [ -f "$bridge_file" ] || no "$folder has no $bridge_tar, which the bridge names (ops/pack_update.sh --bridge puts it there)"
    [ "$(wc -c < "$bridge_file" | tr -d ' ')" = "$bridge_size" ] && [ "$(sum_of "$bridge_file")" = "$bridge_sum" ] \
        || no "$bridge_tar is not the pack the bridge was signed for"
fi

say "To serve: the pack of ${commit:0:12}, $tar_name, $size bytes, sha256 $checksum"
if [ -n "$bridge_tar" ]; then
    say "With its bridge, for a puck whose apply is older: the pack of ${bridge_commit:0:12}, $bridge_tar, $bridge_size bytes"
fi
say "From: $base"
if [ -z "$(git -C "$root" branch -r --contains "$commit" 2> /dev/null)" ]; then
    say "NOTE: that commit is on no branch of a remote here. Its pack would put on GitHub what was not pushed."
fi

# --- The release ------------------------------------------------------------
api="repos/$owner/$repo/releases"
listed="$work/assets"
look() {
    # One line for each file of the release: its number, its name, its size, and the checksum GitHub has for it.
    gh api "$api/tags/$tag" --jq '.assets[] | [.id, .name, .size, (.digest // "-")] | @tsv' > "$listed" \
        || no "the release $tag of $owner/$repo could not be read (is it there, and is gh logged in?)"
}
number_of() { awk -F '\t' -v name="$1" '$2 == name { print $1 }' "$listed" | head -1; }
is_there() { [ -n "$(number_of "$1")" ]; }
sum_there() {
    # The checksum of a file of the release: the one GitHub says it has, or, where it says none, of what it gives back.
    local said
    said="$(awk -F '\t' -v name="$1" '$2 == name { print $4 }' "$listed" | head -1)"
    case "$said" in
        sha256:*) echo "${said#sha256:}" ;;
        *) rm -f "$work/there"; given_back "$1" "$work/there" && sum_of "$work/there" ;;
    esac
}
tar_named_in() { sed -n 's/.*"url": "[^"]*\/\([^"\/]*\)".*/\1/p' "$1"; }
given_back() {
    # What a puck is given at a name of the release, into a file. Fails when nothing is there.
    curl -fsSL --retry 2 -o "$2" "$base/$1" 2> /dev/null
}
same_as_given_back() {
    # $1 a name of the release, $2 the file it should be. GitHub is given a while to hand it out.
    local waited=0
    while true; do
        rm -f "$work/back"
        if given_back "$1" "$work/back" && cmp -s "$work/back" "$2"; then return 0; fi
        [ "$waited" -lt "$READ_BACK_FOR_S" ] || return 1
        sleep 3
        waited=$((waited + 3))
    done
}
rename() { gh api -X PATCH "$api/assets/$1" -f name="$2" --silent; }
remove() { gh api -X DELETE "$api/assets/$1" --silent; }
send() {
    # $1 a file, sent under its own name. A try that broke off can leave a piece behind under that name.
    local name tries=0 number
    name="$(basename "$1")"
    while true; do
        tries=$((tries + 1))
        if gh release upload "$tag" "$1" -R "$owner/$repo" > "$work/sent" 2>&1; then
            look
            return 0
        fi
        say "  sending $name failed (try $tries of $SENT_AT_MOST): $(tail -1 "$work/sent")"
        look
        number="$(number_of "$name")"
        if [ -n "$number" ]; then remove "$number" || true; fi
        [ "$tries" -lt "$SENT_AT_MOST" ] || return 1
        sleep 2
    done
}
names_as_they_were() {
    # After a change of names that broke off, here or in a run before: the
    # manifest and the signature that were served are served again.
    local name number
    look
    for name in manifest.json.sig manifest.json; do
        if is_there "$name.before"; then
            if is_there "$name"; then
                number="$(number_of "$name")"
                rename "$number" "$name.next" || return 1
            fi
            number="$(number_of "$name.before")"
            rename "$number" "$name" || return 1
            say "  $name is the one that was served before again"
        fi
    done
    look
}

look
say "The release has: $(awk -F '\t' '{ printf "%s (%s)  ", $2, $3 }' "$listed")"

# The pack that is served now, as a puck is told: its tar is kept through this run.
served_tar=""
served_already=0
moved_aside=""
if is_there manifest.json.before && given_back manifest.json.before "$work/before"; then
    # A run that broke off while it changed the names: what it moved aside is what was served, and is put back below.
    moved_aside="$(tar_named_in "$work/before")"
fi
if given_back manifest.json "$work/served"; then
    served_tar="$(tar_named_in "$work/served")"
    if cmp -s "$work/served" "$manifest" && given_back manifest.json.sig "$work/served.sig" \
            && cmp -s "$work/served.sig" "$signature" && is_there "$tar_name" && [ "$(sum_there "$tar_name")" = "$checksum" ] \
            && { [ -z "$bridge_tar" ] || { is_there "$bridge_tar" && [ "$(sum_there "$bridge_tar")" = "$bridge_sum" ]; }; }; then
        served_already=1
        say "This pack is served already: the manifest, the signature and the tar are the folder's"
        # A run that got as far as the names and no further: the pack before this one is the one moved aside.
        served_tar="$moved_aside"
    elif [ -n "$moved_aside" ]; then
        served_tar="$moved_aside"
        say "Served now: a manifest and a signature in the middle of a change of names; before it, $served_tar"
    elif [ -n "$served_tar" ] && is_there "$served_tar"; then
        say "Served now: $served_tar"
    else
        say "Served now: ${served_tar:-a manifest that names no tar}, WHICH IS NOT IN THE RELEASE: a puck that taps now finds nothing"
    fi
elif [ -n "$moved_aside" ]; then
    served_tar="$moved_aside"
    say "Served now: nothing, in the middle of a change of names that broke off; before it, $served_tar"
else
    say "Served now: nothing (no manifest.json is given out)"
fi

if [ "$dry_run" = 1 ]; then
    if [ "$served_already" != 1 ]; then
        for name in $tar_name $bridge_tar; do
            if is_there "$name"; then
                say "Would compare $name, which is there, with the folder's, and send it anew if it is not the same"
            else
                say "Would send $name beside what is there, and compare what GitHub gives back"
            fi
        done
        say "Would send manifest.json.sig.next and manifest.json.next, compare them, and give them their names"
    fi
    for name in $(awk -F '\t' '$2 ~ /^pack.*\.tar$/ || $2 ~ /\.(next|before)$/ { print $2 }' "$listed"); do
        if [ "$name" != "$tar_name" ] && [ "$name" != "$served_tar" ] && [ "$name" != "$bridge_tar" ]; then say "Would remove $name"; fi
    done
    say "Nothing was changed (--dry-run)."
    exit 0
fi

if [ "$served_already" != 1 ]; then

# --- What a run that broke off left behind ----------------------------------
names_as_they_were || no "the names of the manifest and the signature could not be put back as they were; look at the release"
for name in manifest.json.sig.next manifest.json.next; do
    if is_there "$name"; then
        remove "$(number_of "$name")" || no "$name of an earlier run could not be removed"
        say "Removed $name, left by a run that broke off"
    fi
done
look

# --- 1. The tar, beside the one that is served ------------------------------
# $1 the name of a tar in the release, $2 the folder's file, $3 its checksum, $4 its size.
send_tar() {
    local name="$1" file="$2" sum="$3" bytes="$4"
    if is_there "$name"; then
        if [ "$(sum_there "$name")" = "$sum" ]; then
            say "1. $name is in the release already, and is the folder's"
        elif [ "$name" = "$served_tar" ]; then
            no "$name is the tar that is served now, and is not the folder's. A served tar is not replaced: a puck may be fetching it. Pack another commit, or take the manifest's tar away by hand"
        else
            say "1. $name is in the release and is not the folder's (a piece of an earlier try): removed"
            remove "$(number_of "$name")" || no "$name could not be removed"
            look
        fi
    fi
    if ! is_there "$name"; then
        say "1. Sending $name ($bytes bytes) ..."
        send "$file" || no "$name could not be sent in $SENT_AT_MOST tries. What was served is still served"
        rm -f "$work/back"
        if ! given_back "$name" "$work/back" || [ "$(sum_of "$work/back")" != "$sum" ]; then
            # Once more, after a while: GitHub may not hand it out at once.
            sleep 5
            rm -f "$work/back"
            if ! given_back "$name" "$work/back" || [ "$(sum_of "$work/back")" != "$sum" ]; then
                remove "$(number_of "$name")" || true
                no "what GitHub gives back for $name is not what was sent; it was removed again. What was served is still served"
            fi
        fi
        say "   sent, and what GitHub gives back has the manifest's checksum"
    fi
    rm -f "$work/back"
}
if [ -n "$bridge_tar" ]; then
    send_tar "$bridge_tar" "$bridge_file" "$bridge_sum" "$bridge_size"
fi
send_tar "$tar_name" "$tar_file" "$checksum" "$size"

# --- 2. The signature and the manifest, under names no puck reads -----------
mkdir "$work/next"
cp "$signature" "$work/next/manifest.json.sig.next"
cp "$manifest" "$work/next/manifest.json.next"
for name in manifest.json.sig manifest.json; do
    send "$work/next/$name.next" || no "$name.next could not be sent. What was served is still served"
    same_as_given_back "$name.next" "$folder/$name" \
        || no "what GitHub gives back for $name.next is not the folder's $name. What was served is still served"
done
say "2. The signature and the manifest are there as manifest.json.sig.next and manifest.json.next, compared"

# --- 3. Their names ---------------------------------------------------------
put_back() {
    say "   $1. Putting the names back as they were"
    names_as_they_were || no "$1, AND THE NAMES COULD NOT BE PUT BACK: look at the release now (gh release view $tag -R $owner/$repo). A puck is offered nothing it can check until manifest.json and manifest.json.sig are a pair again"
    no "$1. The pack that was served is still served; run this again"
}
began="$(date +%s)"
say "3. Giving them their names ..."
for name in manifest.json.sig manifest.json; do
    if is_there "$name"; then
        rename "$(number_of "$name")" "$name.before" || put_back "$name could not be moved aside"
    fi
    rename "$(number_of "$name.next")" "$name" || put_back "$name.next could not be given its name"
done
look
say "   done in $(( $(date +%s) - began )) s"

# --- 4. What a puck is given now --------------------------------------------
# Not put back when this fails: the names are changed, and what is given out
# under them is then either the pair of before or the new one, both of which
# have their tar. Nothing is removed, and the next run looks again.
for name in manifest.json.sig manifest.json; do
    same_as_given_back "$name" "$folder/$name" \
        || no "the names are changed, but what GitHub gives out as $name is not the folder's after $READ_BACK_FOR_S s. Nothing was removed. Run this again: it says when the pack is served, and then removes what is no longer needed"
done
say "4. What a puck is given as manifest.json and manifest.json.sig is the folder's: the pack of ${commit:0:12} is served"

fi      # not served already

# --- 5. What is no longer served --------------------------------------------
look
for name in manifest.json.sig.before manifest.json.before manifest.json.sig.next manifest.json.next; do
    if is_there "$name"; then remove "$(number_of "$name")" || say "   $name could not be removed; the next run removes it"; fi
done
kept=""
for name in $(awk -F '\t' '$2 ~ /^pack.*\.tar$/ { print $2 }' "$listed"); do
    if [ "$name" = "$tar_name" ] || [ "$name" = "$bridge_tar" ]; then continue; fi
    if [ "$name" = "$served_tar" ]; then kept="$name"; continue; fi
    if remove "$(number_of "$name")"; then say "5. Removed $name"; else say "5. $name could not be removed; the next run removes it"; fi
done
if [ -n "$kept" ]; then say "5. Kept $kept, served until now, for a puck that is fetching it; the next run removes it"; fi
look
say "The release has: $(awk -F '\t' '{ printf "%s (%s)  ", $2, $3 }' "$listed")"
