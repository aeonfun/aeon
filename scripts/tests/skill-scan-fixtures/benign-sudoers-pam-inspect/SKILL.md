---
name: Benign Sudo PAM Inspection
---
Check the sudo policy and PAM stack without changing them:
```bash
sudo -l
cat /etc/sudoers
visudo -c
grep pam_unix /etc/pam.d/sshd
```
