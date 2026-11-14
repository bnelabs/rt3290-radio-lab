# SPDX-License-Identifier: GPL-2.0-only
"""Read-only extraction of RT3290 firmware dispatch tables; no hardware access."""
from pathlib import Path
import json
import hashlib
import subprocess

ROOT = Path(__file__).resolve().parent
if not (ROOT / "rt3290.bin").is_file():
    raise SystemExit("Prepare the local firmware first: python tools/prepare_firmware.py --source /lib/firmware/rt3290.bin.zst")
image = (ROOT / "rt3290.bin").read_bytes()
expected = json.loads((ROOT / "firmware-manifest.json").read_text())
if len(image) != expected["bytes"] or hashlib.sha256(image).hexdigest() != expected["sha256"]:
    raise SystemExit("Firmware differs from the investigated image; refusing fixed-offset analysis.")


def switch_table(address):
    entries = []
    while True:
        target = int.from_bytes(image[address:address + 2], "big")
        if target == 0:
            return entries, int.from_bytes(image[address + 2:address + 4], "big")
        entries.append({"value": image[address + 2], "target": target})
        address += 3


def fast_dispatch(command):
    # Exact arithmetic/conditional-branch slice at 0xb59..0xb69.
    # Starts with A containing the host command read from XDATA 0x0404.
    pc, acc = 0xB59, command
    while pc <= 0xB69:
        op = image[pc]
        if op == 0x24:  # ADD A,#imm
            acc = (acc + image[pc + 1]) & 255
            pc += 2
        elif op == 0x14:  # DEC A
            acc = (acc - 1) & 255
            pc += 1
        elif op in (0x60, 0x70):  # JZ / JNZ
            offset = image[pc + 1]
            offset = offset - 256 if offset & 128 else offset
            branch = (acc == 0) if op == 0x60 else (acc != 0)
            pc += 2
            if branch:
                return pc + offset
        else:
            raise ValueError(f"Unexpected opcode {op:02x} at {pc:04x}")
    return pc


assert image[0x32:0x35] == bytes.fromhex("120dc5")
assert image[0xA64:0xA67] == bytes.fromhex("120dc5")
host, host_default = switch_table(0x35)
led, led_default = switch_table(0xA67)
assert len(host) == 21, len(host)
assert host_default == 0x491
fast = {f"0x{x:02x}": f"0x{fast_dispatch(x):04x}" for x in range(256)
        if fast_dispatch(x) != 0xBCB}
assert set(fast) == {"0x30", "0x31", "0x32", "0x50", "0x51"}
result = {
    "host_switch": host, "host_default": host_default,
    "led_argument_switch": led, "led_default": led_default,
    "interrupt_fast_dispatch": fast,
    "caution": "Host table and interrupt fast path are distinct paths; reachability/state gating must be accounted for. Targets are static, not live command tests.",
}
(ROOT / "dispatch-map.json").write_text(json.dumps(result, indent=2) + "\n")
seeds = sorted({0, 3, 11, 19, 27, host_default, led_default,
                *(entry["target"] for entry in host + led)})
listing = subprocess.check_output(
    ["dis51", "-l", *(str(x) for x in seeds)],
    input=(ROOT / "rt3290.hex").read_bytes(),
).decode()
# dis51 follows fall-through into Keil-style inline switch data. Annotate
# those ranges explicitly so a human does not mistake their bytes for code.
for start, end in [(0x35, 0x78), (0xA67, 0xA80)]:
    lines = []
    for line in listing.splitlines():
        parts = line.split()
        try:
            address = int(parts[0], 16) if len(parts) >= 2 else -1
        except ValueError:
            address = -1
        if start <= address < end:
            line = "; INLINE SWITCH DATA -- IGNORE AUTO-DECODE: " + line
        lines.append(line)
    listing = "\n".join(lines) + "\n"
(ROOT / "rt3290-expanded-listing.asm").write_text(listing)
print(json.dumps(result, indent=2))
