---
name: Benign Netcat Port Check
---
Check whether a service is reachable before running the build:
```bash
nc -vz localhost 5432
/usr/bin/nc -w 3 -vz localhost 6379
socat -u TCP-LISTEN:8080,fork TCP:localhost:80 &
```
