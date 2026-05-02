# Security Hooks

This repository uses local git hooks from `.githooks/`.

The pre-commit hook runs `scripts/security_check.sh --staged` before every commit.
It blocks:

- staged `.env` files except `.env.example` style templates;
- private key files such as `.pem`, `.key`, `.p12`, `.pfx`, `id_rsa`, and `id_ed25519`;
- likely secrets detected by `gitleaks`.

Manual checks:

```sh
./scripts/security_check.sh --staged
./scripts/security_check.sh --all
```

If a generated example intentionally contains placeholder credentials, use obvious placeholder text such as `CHANGE_ME_OPENROUTER_API_KEY`.

