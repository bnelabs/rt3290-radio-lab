#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Offline VHT SU compressed-feedback observability check; no radio operations.

Reads pcapng Enhanced Packet Blocks with radiotap (linktype 127). Only complete,
unfragmented, unprotected VHT SU feedback reports are accepted. Matrix angles
are not reconstructed. FCS-absent packets remain integrity-unverified.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import struct
import zlib

NS = ((52, 30, 16), (108, 58, 30), (234, 122, 62), (468, 244, 124))


def enhanced_packets(data):
    """Strict pcapng block framing, interface mapping and captured-length checks."""
    offset, endian, interfaces = 0, None, []
    while offset < len(data):
        if offset + 12 > len(data):
            raise ValueError("Truncated pcapng block")
        if data[offset:offset + 4] == b"\x0a\x0d\x0d\x0a":
            bom = data[offset + 8:offset + 12]
            if bom not in (b"\x4d\x3c\x2b\x1a", b"\x1a\x2b\x3c\x4d"):
                raise ValueError("Invalid pcapng byte-order magic")
            endian = "<" if bom[0] == 0x4d else ">"
            interfaces = []
        if endian is None:
            raise ValueError("Missing pcapng section header")
        kind, size = struct.unpack_from(endian + "II", data, offset)
        if size < 12 or size % 4 or offset + size > len(data):
            raise ValueError("Invalid pcapng block length")
        if struct.unpack_from(endian + "I", data, offset + size - 4)[0] != size:
            raise ValueError("pcapng block length mismatch")
        body = data[offset + 8:offset + size - 4]
        if kind == 0x0a0d0d0a:
            if size < 28:
                raise ValueError("Short section header")
        elif kind == 1:
            if len(body) < 8:
                raise ValueError("Short interface description")
            interfaces.append(struct.unpack_from(endian + "H", body)[0])
        elif kind == 6:
            if len(body) < 20:
                raise ValueError("Short enhanced packet block")
            interface, _, _, captured, original = struct.unpack_from(endian + "IIIII", body)
            if interface >= len(interfaces) or captured > original or 20 + ((captured + 3) & ~3) > len(body):
                raise ValueError("Invalid enhanced packet lengths/interface")
            yield interfaces[interface], body[20:20 + captured], captured == original
        elif kind in (2, 3):
            raise ValueError("Legacy/simple packet blocks are unsupported; export as enhanced packets")
        offset += size


def radiotap(packet):
    if len(packet) < 8 or packet[0] != 0:
        raise ValueError("Invalid radiotap header")
    length, first = struct.unpack_from("<HI", packet, 2)
    if length < 8 or length > len(packet):
        raise ValueError("Invalid radiotap length")
    offset, present = 8, first
    while present & 0x80000000:
        if offset + 4 > length:
            raise ValueError("Truncated radiotap presence map")
        present = struct.unpack_from("<I", packet, offset)[0]
        offset += 4
    result = {"flags": None, "frequency_mhz": None, "reported_signal_dbm": None}
    for bit, alignment, size in ((0, 8, 8), (1, 1, 1), (2, 1, 1), (3, 2, 4), (4, 2, 2), (5, 1, 1)):
        if not first & (1 << bit):
            continue
        offset += (-offset) % alignment
        if offset + size > length:
            raise ValueError("Truncated radiotap field")
        if bit == 1:
            result["flags"] = packet[offset]
        elif bit == 3:
            result["frequency_mhz"] = struct.unpack_from("<H", packet, offset)[0]
        elif bit == 5:
            result["reported_signal_dbm"] = struct.unpack_from("<b", packet, offset)[0]
        offset += size
    return result, packet[length:]


def inspect_packet(packet, complete=True):
    meta, frame = radiotap(packet)
    result = {"eligible_for_angle_decode": False, "reason": None, **meta,
              "fcs_verified": None, "sample_rate_hz": None, "motion_label": None}
    if not complete:
        result["reason"] = "capture_truncated"
        return result
    if len(frame) < 24:
        result["reason"] = "short_mac_header"
        return result
    control, = struct.unpack_from("<H", frame)
    if control & 0x00ff not in (0x00d0, 0x00e0):  # Action or Action No Ack.
        result["reason"] = "not_management_action"
        return result
    if control & 0x4000:
        result["reason"] = "protected_action"
        return result
    if control & 0x0400 or struct.unpack_from("<H", frame, 22)[0] & 0xf:
        result["reason"] = "fragmented_action"
        return result
    flags = meta["flags"]
    if flags is not None and flags & 0x40:
        result["fcs_verified"] = False
        result["reason"] = "radiotap_bad_fcs"
        return result
    if flags is not None and flags & 0x10:
        if len(frame) < 28:
            result["reason"] = "short_fcs"
            return result
        result["fcs_verified"] = zlib.crc32(frame[:-4]) == struct.unpack_from("<I", frame, len(frame) - 4)[0]
        frame = frame[:-4]
        if not result["fcs_verified"]:
            result["reason"] = "fcs_mismatch"
            return result
    header = 28 if control & 0x8000 else 24
    body = frame[header:]
    if len(body) < 2 or body[:2] != b"\x15\x00":
        result["reason"] = "not_vht_compressed_feedback"
        return result
    if len(body) < 5:
        result["reason"] = "short_mimo_control"
        return result
    mimo = int.from_bytes(body[2:5], "little")
    nc, nr = (mimo & 7) + 1, ((mimo >> 3) & 7) + 1
    width, grouping = (mimo >> 6) & 3, (mimo >> 8) & 3
    codebook, mu = (mimo >> 10) & 1, (mimo >> 11) & 1
    result.update(nc=nc, nr=nr, width_code=width, grouping_code=grouping,
                  feedback_type="MU" if mu else "SU", codebook=codebook,
                  sounding_dialog_token=(mimo >> 18) & 63,
                  first_segment=bool(mimo & 0x8000), remaining_segments=(mimo >> 12) & 7)
    if grouping == 3 or nc > nr or mimo & 0x030000:
        result["reason"] = "invalid_or_reserved_mimo_control"
        return result
    if mu:
        result["reason"] = "mu_report_unsupported"
        return result
    if not result["first_segment"] or result["remaining_segments"]:
        result["reason"] = "segmented_report_unsupported"
        return result
    phi, psi = (6, 4) if codebook else (4, 2)
    pairs = nc * (2 * nr - nc - 1) // 2
    angles_bytes = (NS[width][grouping] * pairs * (phi + psi) + 7) // 8
    expected = 5 + nc + angles_bytes
    result.update(reported_subcarrier_count=NS[width][grouping],
                  angle_pair_count_per_subcarrier=pairs,
                  phi_bits=phi, psi_bits=psi,
                  expected_action_body_bytes=expected, actual_action_body_bytes=len(body))
    if len(body) != expected:
        result["reason"] = "report_length_mismatch"
        return result
    result["snr_raw_signed"] = list(struct.unpack(f"{nc}b", body[5:5 + nc]))
    result["report_sha256"] = hashlib.sha256(body[5 + nc:]).hexdigest()
    if not result["fcs_verified"]:
        result["reason"] = "structural_candidate_fcs_unavailable"
    elif not pairs:
        result["reason"] = "valid_report_without_spatial_angles"
    else:
        result.update(eligible_for_angle_decode=True, reason="fcs_and_report_shape_verified")
    return result


def analyze(path, evidence_kind):
    data = path.read_bytes()
    counts, examples = Counter(), {}
    total = 0
    for linktype, packet, complete in enhanced_packets(data):
        total += 1
        if linktype != 127:
            reason, result = "unsupported_linktype", {"linktype": linktype}
        else:
            try:
                result = inspect_packet(packet, complete)
                reason = result["reason"]
            except ValueError as exc:
                reason, result = "invalid_radiotap", {"error": str(exc)}
        counts[reason] += 1
        if reason not in examples:
            examples[reason] = {"packet_index": total, **result}
    return {"schema": "vht-feedback-observability-v1", "evidence_kind": evidence_kind,
            "input_sha256": hashlib.sha256(data).hexdigest(), "input_bytes": len(data),
            "tool_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "enhanced_packets": total, "counts": dict(sorted(counts.items())),
            "first_example_per_reason": examples, "sample_rate_hz": None,
            "note": "Offline framing/FCS/report-shape check only. No V matrix reconstruction, phase, scene, RT3290 reception or live USB feedback established."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--evidence-kind", required=True,
                        choices=("synthetic_fixture", "third_party_recording", "coordinated_live_capture"))
    args = parser.parse_args()
    print(json.dumps(analyze(args.input, args.evidence_kind), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
