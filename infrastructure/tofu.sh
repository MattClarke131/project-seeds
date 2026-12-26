#!/usr/bin/env bash
# Runs tofu with encrypted state and plans, reading secrets from the macOS Keychain.
# Run it through a root's ./tofu.sh symlink. Setup: infrastructure/README.md
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

if [[ ! -f providers.tf ]]; then
  echo "Run this through a root's ./tofu.sh symlink, not directly." >&2
  exit 1
fi

keychain() {
  security find-generic-password -a "$USER" -s "$1" -w 2>/dev/null || {
    echo "Missing Keychain item '$1'. See infrastructure/README.md" >&2
    return 1
  }
}

passphrase="$(keychain tofu-proxmox-state)"

# Roots without a backend.tf keep their state on this machine.
if [[ -f backend.tf ]]; then
  AWS_ACCESS_KEY_ID="$(keychain tofu-r2-access-key-id)"
  AWS_SECRET_ACCESS_KEY="$(keychain tofu-r2-secret-access-key)"
  AWS_ENDPOINT_URL_S3="$(keychain tofu-r2-endpoint)"
  export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_ENDPOINT_URL_S3
fi

# Migration only: lets tofu read plaintext state. Everything it writes is encrypted.
plaintext_method="" fallback="" enforced="enforced = true"
if [[ "${TOFU_READ_PLAINTEXT_STATE:-}" == 1 ]]; then
  plaintext_method='method "unencrypted" "migrate" {}'
  fallback='fallback {
    method = method.unencrypted.migrate
  }'
  enforced=""
fi

export TF_ENCRYPTION="
key_provider \"pbkdf2\" \"main\" {
  passphrase = \"${passphrase}\"
}
method \"aes_gcm\" \"main\" {
  keys = key_provider.pbkdf2.main
}
${plaintext_method}
state {
  method = method.aes_gcm.main
  ${enforced}
  ${fallback}
}
plan {
  method   = method.aes_gcm.main
  enforced = true
}
"
exec tofu "$@"
