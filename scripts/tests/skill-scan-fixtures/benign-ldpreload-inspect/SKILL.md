---
name: Benign Loader Inspection
---
Inspect the loader config and library paths without injecting anything:
```bash
cat /etc/ld.so.preload
ldconfig -p | grep libssl
echo "$LD_LIBRARY_PATH"
```
