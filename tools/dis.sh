#!/usr/bin/env bash
# Disassemble PEN-F 3101 decoded main component by CPU address (base 0x60021020).
# Usage: ./tools/dis.sh 0x604f45a6 0x604f4640
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OBJDUMP="$ROOT/toolchains/mn10300/bin/mn10300-elf-objdump"
MAIN="$ROOT/analysis/penf_3101/00_0100_403a0020.decoded.bin"

if [ $# -lt 2 ]; then
  echo "Usage: $0 START_HEX STOP_HEX" >&2
  exit 1
fi

"$OBJDUMP" -D -b binary -m am33-2 --adjust-vma=0x60021020 \
  --start-address="$1" --stop-address="$2" "$MAIN"
