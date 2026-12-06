---
name: Benign Persistence Prose
---
> authorized_keys must be mode 600.
> /etc/cron.d holds the system jobs.

We guarantee authorized_keys stay private. Use crontab - it schedules jobs.

<ul>
<li><a href=".bashrc">.bashrc</a></li>
<li><a href=".profile">.profile</a></li>
</ul>

```bash
cp a.txt out/ && ls /etc/cron.daily
cp /etc/cron.d/job backup/
crontab -l > backup.cron
```
