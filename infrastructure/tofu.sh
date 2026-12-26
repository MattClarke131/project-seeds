#!/usr/bin/env bash
# Runs tofu with secrets from the macOS Keychain. Setup: infrastructure/README.md
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

keychain() { security find-generic-password -a "$USER" -s "$1" -w; }

# Each root has its own bucket and key, so it can't reach another root's state.
name="$(sed -n 's/^ *bucket *= "labmatt-tofu-\(.*\)"$/\1/p' state.tf)"

TF_VAR_state_passphrase="$(keychain tofu-proxmox-state)"
AWS_ACCESS_KEY_ID="$(keychain "tofu-$name-r2-access-key-id")"
AWS_SECRET_ACCESS_KEY="$(keychain "tofu-$name-r2-secret-access-key")"
AWS_ENDPOINT_URL_S3="$(keychain tofu-r2-endpoint)"
export TF_VAR_state_passphrase AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_ENDPOINT_URL_S3

exec tofu "$@"
