# SPDX-License-Identifier: GPL-2.0-only
"""Measure channel occupancy on the idle RT3290; never sends probe frames."""
import json
from pathlib import Path
import re
import subprocess
import time

ROOT = Path(__file__).resolve().parent
INTERFACE = "wlo1"
MONITOR = "rt3290probe"


def run(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT)


def sample(freq):
    raw = run("iw", "dev", MONITOR, "survey", "dump")
    for block in raw.split("Survey data from "):
        if re.search(rf"frequency:\s+{freq} MHz", block):
            values = {}
            for key, pattern in [("active_ms", r"channel active time:\s+(\d+)"),
                                 ("busy_ms", r"channel busy time:\s+(\d+)")]:
                match = re.search(pattern, block)
                values[key] = int(match[1]) if match else None
            return values
    raise RuntimeError("Requested frequency missing from survey")


state = run("nmcli", "-g", "GENERAL.STATE", "device", "show", INTERFACE)
if not state.startswith("30 "):
    raise SystemExit("Expected disconnected internal adapter; refusing to interrupt it")
phy = (Path("/sys/class/net") / INTERFACE / "phy80211").resolve().name
results = {"interface": INTERFACE, "phy": phy, "measurements": [],
           "note": "CCA busy counters, not raw samples or protocol identification. Channels overlap; these are sequential observations."}
try:
    run("nmcli", "device", "set", INTERFACE, "managed", "no")
    run("ip", "link", "set", INTERFACE, "down")
    run("iw", "phy", phy, "interface", "add", MONITOR, "type", "monitor")
    run("ip", "link", "set", MONITOR, "up")
    for channel in (1, 6, 11):
        freq = 2407 + 5 * channel
        run("iw", "dev", MONITOR, "set", "channel", str(channel), "HT20")
        time.sleep(.2)
        before = sample(freq)
        start = time.monotonic()
        time.sleep(2)
        after = sample(freq)
        delta = {key: after[key] - before[key] for key in before}
        valid = delta["active_ms"] > 0 and 0 <= delta["busy_ms"] <= delta["active_ms"]
        results["measurements"].append({
            "channel": channel, "frequency_mhz": freq,
            "elapsed_seconds": round(time.monotonic() - start, 3),
            "before": before, "after": after, "delta": delta,
            "valid": valid,
            "busy_percent": round(100 * delta["busy_ms"] / delta["active_ms"], 2) if valid else None,
        })
finally:
    cleanup = subprocess.run(["iw", "dev", MONITOR, "del"], capture_output=True, text=True)
    restore = subprocess.run(["nmcli", "device", "set", INTERFACE, "managed", "yes"], capture_output=True, text=True)
    results["monitor_cleanup_ok"] = cleanup.returncode == 0
    results["management_restore_ok"] = restore.returncode == 0
    (ROOT / "passive-survey.json").write_text(json.dumps(results, indent=2) + "\n")
print(json.dumps(results, indent=2))
