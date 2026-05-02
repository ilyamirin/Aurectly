#!/usr/bin/env sh
set -eu

mode="${1:---staged}"

if [ "${mode}" != "--staged" ] && [ "${mode}" != "--all" ]; then
  echo "Usage: $0 [--staged|--all]" >&2
  exit 2
fi

if ! command -v git >/dev/null 2>&1; then
  echo "security_check: git is required" >&2
  exit 1
fi

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "security_check: not inside a git work tree" >&2
  exit 1
fi

if [ "${mode}" = "--staged" ]; then
  staged_files="$(git diff --cached --name-only --diff-filter=ACMRT)"
  if [ -z "${staged_files}" ]; then
    echo "security_check: no staged files"
    exit 0
  fi

  forbidden_env="$(printf '%s\n' "${staged_files}" | grep -E '(^|/)\.env($|\.)' | grep -Ev '(^|/)\.env(\..*)?\.example$|(^|/)\.env\.example$' || true)"
  if [ -n "${forbidden_env}" ]; then
    echo "security_check: refusing to commit local env files:" >&2
    printf '%s\n' "${forbidden_env}" >&2
    exit 1
  fi

  forbidden_key_files="$(printf '%s\n' "${staged_files}" | grep -Ei '(\.pem|\.key|\.p12|\.pfx|id_rsa|id_ed25519)$' || true)"
  if [ -n "${forbidden_key_files}" ]; then
    echo "security_check: refusing to commit private key material:" >&2
    printf '%s\n' "${forbidden_key_files}" >&2
    exit 1
  fi
fi

if command -v gitleaks >/dev/null 2>&1; then
  if [ "${mode}" = "--staged" ]; then
    gitleaks protect --staged --redact --config .gitleaks.toml
  else
    gitleaks detect --redact --config .gitleaks.toml
  fi
else
  echo "security_check: gitleaks is not installed; running fallback staged pattern scan" >&2
  if [ "${mode}" = "--all" ]; then
    echo "security_check: --all requires gitleaks for reliable repository scanning" >&2
    exit 1
  fi
  if git diff --cached -U0 | grep -Ei '^\+.*(api[_-]?key|token|secret|password|passwd|private[_-]?key|client[_-]?secret).{0,20}[:=].{8,}' >/dev/null; then
    echo "security_check: fallback scan found a likely secret in staged diff" >&2
    exit 1
  fi
fi

echo "security_check: passed"

