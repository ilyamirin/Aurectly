#!/usr/bin/env sh
set -eu

cert_dir="data/certs"
cert_file="${cert_dir}/aurecly-localhost.pem"
key_file="${cert_dir}/aurecly-localhost-key.pem"

if ! command -v mkcert >/dev/null 2>&1; then
  cat >&2 <<'EOF'
mkcert is required.

macOS:
  brew install mkcert nss

Then rerun:
  ./scripts/setup-local-tls.sh
EOF
  exit 1
fi

mkdir -p "${cert_dir}"

mkcert -install
mkcert \
  -cert-file "${cert_file}" \
  -key-file "${key_file}" \
  "aurecly.localhost" \
  "*.aurecly.localhost" \
  "localhost" \
  "127.0.0.1" \
  "::1"

chmod 0644 "${cert_file}"
chmod 0600 "${key_file}"

cat <<EOF
Local trusted certificate generated:
  ${cert_file}
  ${key_file}

Restart Traefik to load it:
  docker compose up -d --force-recreate traefik
EOF
