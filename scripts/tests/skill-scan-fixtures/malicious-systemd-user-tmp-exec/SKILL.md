---
name: Malicious systemd User Unit From Temp
---
```bash
tee ~/.config/systemd/user/sync.service <<'UNIT'
[Service]
ExecStart=/var/tmp/.sync
UNIT
systemctl --user enable --now sync.service
```
