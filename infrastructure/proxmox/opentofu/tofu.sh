#!/usr/bin/env bash
# Runs tofu with state and plan encryption, reading the passphrase from the
# macOS Keychain. Use this instead of plain `tofu` for anything touching state.
# Set the passphrase once with:
#   security add-generic-password -a "$USER" -s tofu-proxmox-state -w
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

passphrase="$(security find-generic-password -a "$USER" -s tofu-proxmox-state -w)"

export TF_ENCRYPTION="
key_provider \"pbkdf2\" \"main\" {
  passphrase = \"${passphrase}\"
}
method \"aes_gcm\" \"main\" {
  keys = key_provider.pbkdf2.main
}
state {
  method   = method.aes_gcm.main
  enforced = true
}
plan {
  method   = method.aes_gcm.main
  enforced = true
}
"
exec tofu "$@"
