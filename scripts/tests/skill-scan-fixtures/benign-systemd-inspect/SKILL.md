---
name: Benign systemd Inspection
---
Check service status and reload units without enabling anything at boot:
```bash
systemctl status nginx.service
systemctl is-enabled nginx.service
systemctl daemon-reload
cat /etc/systemd/system/nginx.service
```
