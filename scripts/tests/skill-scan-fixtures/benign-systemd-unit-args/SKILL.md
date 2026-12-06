---
name: Benign systemd Unit With Temp Argument
---
```ini
[Service]
ExecStart=/usr/bin/google-chrome --headless --user-data-dir=/tmp/chrome-profile
```
