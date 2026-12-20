#!/bin/bash
# Where things live on the board. Sourced by boot/start_aura.sh and
# setup/install_board.sh; not meant to be run.
#
# Nothing here names an account or a folder. The repo is wherever this file
# is, and the account is whoever runs the script, so the same code works
# under any user and any folder name.

# Repo root: the parent of the folder this file is in.
AURA_REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# The Python environment that setup/install_board.sh builds and the app runs
# in, named by what is in it: the board's list of packages and the install's
# settings for the ones that come from elsewhere. A tree whose list differs
# has an environment of its own, made beside the one that runs (the pucks'
# update makes it before the tree is put in place), and a tree that is put
# back finds its own where it left it. ~/aura-env, of before 20 December,
# stays for the trees that name it.
aura_environment_name() {
    local tree="$1" sum
    sum="$(
        {
            grep -E '^(SUPPORTED_PYTHON|NUMPY_REQUIREMENT|JETSON_INDEX|JETSON_PACKAGES|LLM_ENGINE_PACKAGE|LLM_ENGINE_CMAKE_ARGS|CTRANSLATE2_PACKAGE|CTRANSLATE2_INDEX|TORCH_INDEX|TORCH_PACKAGE|NO_DEPS_PACKAGES)=' \
                "$tree/setup/install_board.sh" 2>/dev/null
            cat "$tree/setup/requirements-board.txt" 2>/dev/null
        } | if command -v sha256sum >/dev/null 2>&1; then sha256sum; else shasum -a 256; fi
    )"
    echo "aura-env-${sum:0:12}"
}
AURA_VENV_DIR="$HOME/$(aura_environment_name "$AURA_REPO_DIR")"

# Every environment of the account's, of any tree: ~/aura-env of before and the named ones.
aura_environments() {
    local path
    for path in "$HOME"/aura-env "$HOME"/aura-env-*; do
        if [ -d "$path" ]; then echo "$path"; fi
    done
}
# What an installed unit's file names an environment by (grep).
AURA_ENVIRONMENT_PATTERN="aura-env[-0-9a-f]*"
