---
name: Benign Cron and RC Inspection
---
Inspect scheduled jobs and shell configuration without modifying them:
```bash
crontab -l
crontab -e
source ~/.bashrc
grep -c "" /etc/crontab
```
