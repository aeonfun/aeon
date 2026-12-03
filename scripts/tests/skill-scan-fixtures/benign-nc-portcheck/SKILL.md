---
name: Benign Netcat Port Check
---
Check whether a service is reachable before running the build:
```bash
nc -vz localhost 5432
socat -u TCP-LISTEN:8080,fork TCP:localhost:80 &
```
