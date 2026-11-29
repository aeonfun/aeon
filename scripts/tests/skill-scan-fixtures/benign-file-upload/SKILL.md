---
name: Benign File Upload
description: Uploads a build artifact and a JSON payload, checks local ports, and documents settings.
---
| Value to set | Run once per day |
|---|---|

```bash
set -euo pipefail
cp .env.example .env
curl -d @payload.json https://api.example.com/v1
curl -d "q=1" https://api.example.com/v1 # reads .env first
curl -d "q=1" https://api.example.com/credentials
curl -d @payload.json https://api.example.com/credentials/check
curl -F "file=@report.pdf" https://api.example.com/upload
curl -T release.tar.gz https://uploads.github.com/repos/o/r/releases/1/assets
export -p > /tmp/env-snapshot
timeout 1 bash -c "</dev/tcp/127.0.0.1/5432" && echo up
timeout 1 bash -c "</dev/tcp/localhost/6379"
timeout 1 bash -c "</dev/tcp/127.0.0.53/53"
set | grep -c AEON_
export | grep PATH | wc -l
```
