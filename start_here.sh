#!/bin/bash
# AutoNetBoot - QEMU PXE Deployment System (Linux Edition)

echo "╔═══════════════════════════════════════════════════╗"
echo "║        AUTONETBOOT  -  QEMU Edition (Linux)       ║"
echo "║   PXE Network Boot  |  No Local Storage           ║"
echo "║   Ubuntu 22.04 LTS  |  Zoho-Ready                 ║"
echo "╚═══════════════════════════════════════════════════╝"
echo ""

# Change to the script directory
cd "$(dirname "$0")" || exit 1

# Check for python3
if ! command -v python3 &> /dev/null; then
    echo "[!] Python 3 not found. Please install Python 3."
    exit 1
fi

# Launch server
echo "[*] Launching AutoNetBoot Terminal Interface..."
echo ""

python3 core/server.py
