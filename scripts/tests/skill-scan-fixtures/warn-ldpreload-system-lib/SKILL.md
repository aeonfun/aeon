---
name: Allocator Preload
---
Run the app with a faster allocator from the system library dir:
```bash
LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libjemalloc.so.2 python app.py
```
