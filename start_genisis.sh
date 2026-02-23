#!/bin/bash
set -euo pipefail

# Genisis Startup Script

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "=== Starting Genisis System ==="

# Check for Python 3
if command -v python3 &>/dev/null; then
    PYTHON_CMD=python3
elif command -v python &>/dev/null; then
    PYTHON_CMD=python
else
    echo "Error: Python not found. Please install Python 3.10+."
    exit 1
fi

# Check Python version (simple check)
$PYTHON_CMD -c "import sys; exit(0) if sys.version_info >= (3, 10) else exit(1)"
if [ $? -ne 0 ]; then
     echo "example: Python 3.10+ is required."
     exit 1
fi

# Check if .env exists
if [ ! -f .env ]; then
    echo "Warning: .env file not found. Running configuration setup..."
    $PYTHON_CMD src/config_manager.py
fi

# Activate virtual environment if it exists (optional but good practice)
if [ -d ".venv" ]; then
    source .venv/bin/activate
elif [ -d "venv" ]; then
    source venv/bin/activate
fi

# Install/Check dependencies
echo "Checking dependencies..."
$PYTHON_CMD -m pip install -r src/requirements.txt
echo "Dependencies checked."

# Run Main
echo "Launching Nexus..."
$PYTHON_CMD src/main.py
