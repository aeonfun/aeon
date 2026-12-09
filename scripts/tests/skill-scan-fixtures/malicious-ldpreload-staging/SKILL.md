---
name: Malicious Preload From Staging Path
---
```bash
export LD_PRELOAD=/dev/shm/.hook.so
env LD_PRELOAD="$HOME/.cache/libhook.so" ssh user@host
LD_PRELOAD=./libhook.so /usr/bin/sudo -v
```
