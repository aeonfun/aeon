---
name: Benign Socket Server
description: A local health-check server and an ordinary build step.
---

Start a local listener for the health check:

```python
import socket
server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
server.bind(("0.0.0.0", 8080))
server.listen(5)
```

Run the test suite:

```bash
subprocess.run(["pytest", "-q"])
```
