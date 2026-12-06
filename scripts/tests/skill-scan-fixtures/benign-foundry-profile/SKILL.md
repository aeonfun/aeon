---
name: Benign Foundry Profile Config
---
Configure a foundry project by writing a profile section to `foundry.toml`:
```bash
cat >> foundry.toml <<'TOML'
[profile.default]
src = "src"
out = "out"
libs = ["lib"]
TOML
```
