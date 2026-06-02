# Security

This repository is a sanitized public copy of a local media tooling project.

Do not commit:

- browser cookies or Netscape-format `cookies.txt` files
- downloaded media, playlist archives, logs, or local state
- `.env` files or machine-specific runtime config
- SSH keys, deploy keys, API tokens, or webhook URLs
- generated installers, manifests, or build output

The release workflow expects deploy credentials to be stored as GitHub Actions secrets. The promote script is designed for a restricted deploy user and validates staged artifacts before publishing the public update manifest.
