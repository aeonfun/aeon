#!/usr/bin/env bash
# Legacy path, kept permanently: an old customized scheduler.yml calls this
# file by name. The parser lives in scripts/parse-diel-cloud-config.sh; this
# runs it with the same arguments.
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/parse-diel-cloud-config.sh" "$@"
