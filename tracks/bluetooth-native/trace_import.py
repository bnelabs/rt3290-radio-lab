# SPDX-License-Identifier: GPL-2.0-only
"""GDB entrypoint for the explicitly reviewed measured-state import experiment."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from trace_helper import run_gdb
run_gdb(mode='import')
