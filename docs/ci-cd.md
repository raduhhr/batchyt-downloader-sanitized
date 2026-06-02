# BatchYT CI/CD

This repo has two GitHub Actions workflows:

- `Sanity`: runs on pushes and pull requests. It does a lightweight Python compile check only.
- `Release To VPS`: runs on `v*` tags or manually. It builds the installer, uploads artifacts to VPS staging, promotes the installer first and `update.json` last, then verifies the public manifest hash.

Production releases should normally be tag based:

```powershell
$version = (Get-Content -Raw VERSION).Trim()
git tag "v$version"
git push origin "v$version"
```

The release workflow refuses tag pushes where `vX.Y.Z` does not match the `VERSION` file.

## Public Repo Bootstrap

This sanitized repo can be pushed as a public project because runtime state, cookies, downloaded media, local archives, and private configs are intentionally excluded.

## GitHub Secrets

Create these repository secrets:

- `BATCHYT_VPS_HOST`: VPS host, for example `updates.raduhhr.xyz`
- `BATCHYT_VPS_USER`: restricted deploy user, for example `batchyt-deploy`
- `BATCHYT_VPS_SSH_KEY`: private key for that deploy user
- `BATCHYT_VPS_PORT`: optional SSH port; defaults to `22` if empty

Optional repository variable:

- `BATCHYT_VPS_STAGING_DIR`: defaults to `/srv/batchyt-update-staging`

## VPS Security Model

Do not use root or the general Ansible user from GitHub Actions.

Create a dedicated deploy user that can only:

- write to `/srv/batchyt-update-staging`
- run `sudo /usr/local/bin/batchyt-promote-update`
- publish into `/var/www/updates.raduhhr.xyz/batchyt` through that promote script

Install the promote script from this repo or from your infrastructure automation:

```bash
install -m 0755 ops/batchyt-promote-update.sh /usr/local/bin/batchyt-promote-update
```

Your infrastructure automation should also install a narrow sudoers rule. The deploy user does not own the public update directory.

The promotion script verifies:

- the staging path is inside the staging root
- both expected files exist
- `update.json.sha256` matches the installer SHA256
- the manifest is moved into place only after the installer is in place

That ordering keeps the desktop updater from seeing a manifest that points at an installer that has not finished uploading.
