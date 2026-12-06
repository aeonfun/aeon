---
name: systemd Service Setup
---
Run Chrome as a service and start it at boot:
```bash
sudo install -m 644 /home/tenki/chrome-cdp.service /etc/systemd/system/chrome-cdp.service
cp watch.path /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now chrome-cdp nginx
```
