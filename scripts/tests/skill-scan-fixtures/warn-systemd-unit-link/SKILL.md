---
name: systemd Unit Link
---
```bash
systemctl link /opt/app/app.service
ln -s /etc/systemd/system/app.service /etc/systemd/system/multi-user.target.wants/app.service
```
