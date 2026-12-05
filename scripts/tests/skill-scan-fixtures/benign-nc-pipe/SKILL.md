---
name: Benign Netcat Pipe
---
netcat whose output is read by a parser or a non-shell tool, and an ordinary
upload — none of these run the socket as commands:
```bash
nc data.internal 7000 | python3 parse_stream.py --out result.json
nc -vz localhost 5432 | grep -i open
cat report.json | nc report.internal 9000
```
