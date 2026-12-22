#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Isolate dump files from the regular regression. A failed test stops the render.
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
export DEMO_DIR="$root/build/traces"
mkdir -p "$DEMO_DIR"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
cp -r src programs tools host "$scratch/"
mkdir -p "$scratch/test"
cp test/{test.py,Makefile,tb.v} scripts/record_demo.py "$scratch/test/"
cd "$scratch/test"
for t in autonomous_replay scheduled_fault trigger_timeout uart_tx spi_master i2c_master ps2_device usb_data_packet capture_roll; do
    export DEMO_CASE="$t"
    make -B COCOTB_TEST_MODULES=record_demo > "$DEMO_DIR/$t.log" 2>&1 || { tail -25 "$DEMO_DIR/$t.log"; exit 1; }
    python -m cocotb_tools.check_results results.xml
    test -s "$DEMO_DIR/$t.bin"
done
cd "$root"
python scripts/render_demo.py
