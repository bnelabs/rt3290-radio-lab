#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Read-only iw observability snapshots and offline channel-counter differences.

No scans, interface changes, packet sockets, tuning, or module operations.
Python standard library only. Reported signal values are not calibrated power.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

SCHEMA = "sensing-observation-v1"
TOOL_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def field(text, name, unit="", signed=False):
    number = r"(-?\d+)" if signed else r"(\d+)"
    match = re.search(r"^\s*" + re.escape(name) + r":\s*" + number
                      + (r"\s*" + re.escape(unit) if unit else r"\b"), text, re.M)
    return int(match[1]) if match else None


def parse_info(text):
    mode = re.search(r"^\s*type\s+(\S+)", text, re.M)
    channel = re.search(r"^\s*channel\s+(\d+)\s+\((\d+) MHz\)", text, re.M)
    width = re.search(r"width:\s*(\d+) MHz", text)
    center = re.search(r"center1:\s*(\d+) MHz", text)
    phy = re.search(r"^\s*wiphy\s+(\d+)", text, re.M)
    return {"mode": mode[1] if mode else None,
            "phy": "phy" + phy[1] if phy else None,
            "channel": int(channel[1]) if channel else None,
            "primary_frequency_mhz": int(channel[2]) if channel else None,
            "width_mhz": int(width[1]) if width else None,
            "center1_mhz": int(center[1]) if center else None}


def parse_phy(text):
    modes = re.search(r"Supported interface modes:(.*?)(?=\n\s*Band \d+:|\Z)", text, re.S)
    return {"monitor_advertised": bool(modes and re.search(r"\* monitor\b", modes[1])),
            "vht_advertised": "VHT Capabilities" in text,
            "su_beamformee_advertised": bool(re.search(r"^\s*SU Beamformee\s*$", text, re.M)),
            "mu_beamformee_advertised": bool(re.search(r"^\s*MU Beamformee\s*$", text, re.M)),
            "frequencies_mhz": sorted(set(map(int, re.findall(r"\* (\d+)(?:\.0)? MHz", text))))}


def parse_stations(text):
    stations = []
    for block in re.split(r"(?=^Station )", text, flags=re.M):
        peer = re.match(r"Station ([0-9a-fA-F:]{17})\s", block)
        if not peer:
            continue
        signal = re.search(r"^\s*signal:\s*(-?\d+)(?:\s*\[([^]]+)\])?\s*dBm", block, re.M)
        avg = re.search(r"^\s*signal avg:\s*(-?\d+)(?:\s*\[[^]]+\])?\s*dBm", block, re.M)
        stations.append({
            # Stable identifier for keeping peers separate; not anonymization.
            "peer_sha256": digest(peer[1].lower().encode()),
            "reported_signal_dbm": int(signal[1]) if signal else None,
            "reported_chain_signal_dbm": list(map(int, re.findall(r"-?\d+", signal[2]))) if signal and signal[2] else None,
            "reported_signal_avg_dbm": int(avg[1]) if avg else None,
            "inactive_ms": field(block, "inactive time", "ms"),
            "rx_packets": field(block, "rx packets"),
            "connected_seconds": field(block, "connected time", "seconds"),
            "associated_at_boottime_seconds": _association_time(block),
            "signal_semantics": "cached last/averaged received-packet driver estimates; no sampling or calibration guarantee"})
    return stations


def _association_time(block):
    match = re.search(r"associated at \[boottime\]:\s*([0-9.]+)s", block)
    return float(match[1]) if match else None


def parse_survey(text):
    rows = []
    for block in text.split("Survey data from ")[1:]:
        frequency = field(block, "frequency", "MHz")
        if frequency is None:
            continue
        rows.append({"frequency_mhz": frequency,
                     "driver_in_use_flag": "[in use]" in block,
                     "active_ms": field(block, "channel active time", "ms"),
                     "busy_ms": field(block, "channel busy time", "ms"),
                     "noise_dbm": field(block, "noise", "dBm", signed=True)})
    return rows


def read_command(args):
    env = dict(os.environ, LC_ALL="C")
    completed = subprocess.run(args, capture_output=True, text=True, timeout=10, env=env, check=False)
    return {"argv": args, "returncode": completed.returncode,
            "stdout_sha256": digest(completed.stdout.encode()),
            "stderr_sha256": digest(completed.stderr.encode()),
            "empty_stdout": not bool(completed.stdout.strip())}, completed.stdout


def collect(interface, radio_label):
    if not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,15}", interface):
        raise ValueError("Invalid interface name")
    base = Path("/sys/class/net") / interface
    if not (base / "phy80211").exists():
        raise ValueError("Interface has no phy80211 sysfs link")
    phy = (base / "phy80211").resolve().name
    start = time.monotonic_ns()
    raw, commands = {}, {}
    # Fixed read-only allowlist. No user-supplied iw subcommand is accepted.
    queries = {"info_before": ["iw", "dev", interface, "info"],
               "phy": ["iw", "phy", phy, "info"],
               "stations": ["iw", "dev", interface, "station", "dump"],
               "survey": ["iw", "dev", interface, "survey", "dump"],
               "info_after": ["iw", "dev", interface, "info"]}
    for key, argv in queries.items():
        commands[key], raw[key] = read_command(argv)
    before, after = parse_info(raw["info_before"]), parse_info(raw["info_after"])
    stable = (commands["info_before"]["returncode"] == commands["info_after"]["returncode"] == 0
              and before == after and before["phy"] == phy)
    boot = Path("/proc/sys/kernel/random/boot_id").read_bytes().strip()
    return {"schema": SCHEMA, "evidence_kind": "read_only_driver_observation",
            "tool_sha256": TOOL_SHA256,
            "utc": datetime.now(timezone.utc).isoformat(),
            "monotonic_ns": start, "query_duration_ns": time.monotonic_ns() - start,
            "boot_id_sha256": digest(boot), "kernel_release": os.uname().release,
            "radio_label": radio_label, "interface": interface,
            "device_path": str((base / "device").resolve()),
            "driver": (base / "device/driver").resolve().name,
            "operstate": (base / "operstate").read_text().strip(),
            "info": after, "info_stable_during_query": stable,
            "capabilities": parse_phy(raw["phy"]) if commands["phy"]["returncode"] == 0 else None,
            "stations": parse_stations(raw["stations"]) if commands["stations"]["returncode"] == 0 else None,
            "survey": parse_survey(raw["survey"]) if commands["survey"]["returncode"] == 0 else None,
            "commands": commands,
            "sample_rate_hz": None, "iq_layout": None, "phase_coherence": None,
            "position_m": None, "motion_label": None,
            "note": "Sequential queries, not an atomic snapshot. Empty successful survey is not zero occupancy. No raw/CSI data collected."}


def difference(before, after):
    """Only same-context current-channel differences; never use historical in-use flags."""
    result = {"schema": "sensing-difference-v1", "valid": False,
              "busy_percent": None, "active_ms": None, "busy_ms": None,
              "station_differences": [], "motion_label": None, "position_m": None}
    for key in ("schema", "evidence_kind", "boot_id_sha256", "kernel_release", "radio_label", "interface", "device_path", "driver"):
        if before.get(key) != after.get(key) or before.get(key) is None:
            result["reason"] = "context_changed_or_missing:" + key
            return result
    if before["schema"] != SCHEMA:
        raise ValueError("Unsupported observation schema")
    if after["monotonic_ns"] <= before["monotonic_ns"]:
        result["reason"] = "nonincreasing_time"
        return result
    result["elapsed_seconds"] = (after["monotonic_ns"] - before["monotonic_ns"]) / 1e9
    # Stations remain per-peer and per-association; signal subtraction is in dB.
    old = {s["peer_sha256"]: s for s in before.get("stations") or []}
    for station in after.get("stations") or []:
        prior = old.get(station["peer_sha256"])
        if not prior:
            continue
        row = {"peer_sha256": station["peer_sha256"], "rx_packets_delta": None,
               "reported_signal_change_db": None, "association_continuity_verified": False}
        association = station.get("associated_at_boottime_seconds")
        if association is not None and association == prior.get("associated_at_boottime_seconds"):
            row["association_continuity_verified"] = True
            if station.get("rx_packets") is not None and prior.get("rx_packets") is not None:
                delta = station["rx_packets"] - prior["rx_packets"]
                row["rx_packets_delta"] = delta if delta >= 0 else None
            if row["rx_packets_delta"] and station.get("reported_signal_dbm") is not None and prior.get("reported_signal_dbm") is not None:
                row["reported_signal_change_db"] = station["reported_signal_dbm"] - prior["reported_signal_dbm"]
        result["station_differences"].append(row)
    if not before.get("info_stable_during_query") or not after.get("info_stable_during_query"):
        result["reason"] = "unstable_interface_info"
        result["station_differences"] = []
        return result
    if before["info"] != after["info"]:
        result["reason"] = "channel_or_mode_changed"
        # Station differences across channel changes are not comparable either.
        result["station_differences"] = []
        return result
    frequency = after["info"]["primary_frequency_mhz"]
    result["primary_frequency_mhz"] = frequency
    if frequency is None:
        result["reason"] = "no_current_channel; historical_survey_not_comparable"
        return result
    for snapshot in (before, after):
        if snapshot.get("survey") is None:
            result["reason"] = "survey_query_failed"
            return result
    values = [[row for row in snap["survey"] if row["frequency_mhz"] == frequency] for snap in (before, after)]
    if any(len(rows) != 1 for rows in values):
        result["reason"] = "current_channel_survey_missing_or_ambiguous"
        return result
    first, last = (rows[0] for rows in values)
    if any(row.get(key) is None for row in (first, last) for key in ("active_ms", "busy_ms")):
        result["reason"] = "required_counter_missing"
        return result
    active, busy = last["active_ms"] - first["active_ms"], last["busy_ms"] - first["busy_ms"]
    if active <= 0 or not 0 <= busy <= active:
        result["reason"] = "counter_reset_stale_or_inconsistent"
        return result
    result.update(valid=True, reason="valid_counter_difference; no_source_or_motion_inference",
                  active_ms=active, busy_ms=busy, busy_percent=100 * busy / active)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    observe = sub.add_parser("observe", help="fixed read-only iw queries; no setup or scans")
    observe.add_argument("--interface", required=True)
    observe.add_argument("--radio-label", required=True)
    observe.add_argument("--count", type=int, default=1)
    observe.add_argument("--interval", type=float, default=1.0, help="seconds between successive query batches")
    diff = sub.add_parser("diff", help="offline comparison of two JSON observations")
    diff.add_argument("before", type=Path)
    diff.add_argument("after", type=Path)
    args = parser.parse_args()
    if args.operation == "observe":
        if not 1 <= args.count <= 1000 or not 0.1 <= args.interval <= 60:
            parser.error("count must be 1..1000 and interval 0.1..60 seconds")
        for index in range(args.count):
            if index:
                time.sleep(args.interval)
            print(json.dumps(collect(args.interface, args.radio_label), sort_keys=True), flush=True)
    else:
        print(json.dumps(difference(json.loads(args.before.read_text()), json.loads(args.after.read_text())), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
