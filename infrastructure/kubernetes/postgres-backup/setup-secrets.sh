#!/usr/bin/env bash
# Create the Secrets the backup jobs need. Prompts for the R2 values and prints none of them.
# Role passwords are generated once and kept on later runs.
set -euo pipefail

NAMESPACE=postgres-backup

ask() {
  local value
  read -rsp "$1: " value < /dev/tty
  echo > /dev/tty
  if [ -z "$value" ]; then
    echo "$1 is empty" >&2
    exit 1
  fi
  printf '%s' "$value"
}

# CloudNativePG reads the Secret beside the cluster. The jobs read a copy in their own namespace.
role_secret() { # <cluster namespace> <secret name>
  if kubectl get secret -n "$1" "$2" > /dev/null 2>&1 &&
    kubectl get secret -n "$NAMESPACE" "$2" > /dev/null 2>&1; then
    echo "$2 already exists, keeping it"
    return
  fi
  local password ns
  password=$(openssl rand -hex 32)
  for ns in "$1" "$NAMESPACE"; do
    kubectl create secret generic "$2" -n "$ns" --type=kubernetes.io/basic-auth \
      --from-env-file=<(printf 'username=backup\npassword=%s\n' "$password") \
      --dry-run=client -o yaml | kubectl apply -f -
  done
}

kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply -f -

role_secret database postgres-backup-role
role_secret immich immich-db-backup-role

endpoint=$(ask "R2 endpoint (https://<account id>.r2.cloudflarestorage.com)")
access_key_id=$(ask "R2 access key ID")
secret_access_key=$(ask "R2 secret access key")
passphrase=$(ask "Encryption passphrase (from Bitwarden)")

kubectl create secret generic r2-credentials -n "$NAMESPACE" \
  --from-env-file=<(printf 'endpoint=%s\naccess-key-id=%s\nsecret-access-key=%s\nencryption-passphrase=%s\n' \
    "$endpoint" "$access_key_id" "$secret_access_key" "$passphrase") \
  --dry-run=client -o yaml | kubectl apply -f -
