# Live temporary AP and owned-phone relay trials

The fifth trial, **`ap-client-004`**, demonstrated a known 1 MiB roundtrip with an
owned phone and a functional Internet relay test. The user confirmed that the
SSID was visible, the phone joined, the file and Internet checks passed, and
**Cellular Data was off**. The server recorded one associated station, matching
non-host download/upload events, browser external-fetch completion, and **2,212
outbound / 4,193 established-inbound forwarding packets**. Its final recovery
audit passed **29/29 checks**.

The earlier four trials remain useful controls: AP activation and host-local
HTTP/DNS passed, but none demonstrated a phone roundtrip or Internet relay.

| Trial | AP + host-local HTTP/DNS | Associated stations | Owned-client roundtrip | Internet relay | Final audit |
| --- | --- | --- | --- | --- | --- |
| `ap-trial-001` | Pass | Not recorded | Not attempted in this mode | Unverified | 29/29 pass |
| `ap-client-001` | Pass | 0 | Not verified | Unverified | 29/29 pass |
| `ap-client-002` | Pass | 0 | Not verified | Unverified | 29/29 pass |
| `ap-client-003` | Pass | 0 | Not verified | Unverified | 29/29 pass |
| `ap-client-004` | Pass | 1 | 1 MiB each way; known data/hash match | Functional test passed with user-confirmed Cellular Data off | 29/29 pass |

All AP snapshots show `rt2800pci`, AP mode, 2437 MHz and `10.42.113.1/24`, with
WPA2/RSN/CCMP requested in an in-memory profile. The reference payload is
`bytes(range(256)) * 4096`, SHA-256
`fbbab289f7f94b25736c58be46a994c441fd02552cc6022352e3d86d2fab7c83`.
The private `received.bin` files were independently rehashed during archival;
no payload or personal file is published.

## What the fifth trial establishes

The [redacted result](results/live-ap/ap-client-004/result.json) separates the
host-local checks from the phone's non-host events. The phone downloaded and
returned 1,048,576 bytes. The upload matched the known reference bytes/hash,
and the event records have a consistent non-host peer; only aggregate counts
are published. This is an owned-client data-path result, rather than merely a
TCP request from the laptop to its own AP address.

The phone's Internet success is supported by the user's Cellular Data-off
confirmation, the browser report, station presence and bidirectional AP
forwarding counts. The [confirmation file's hash](results/live-ap/ap-client-004/provenance.json)
pins the coordinator's stored account; the public archive emits only Boolean
confirmation fields. The browser uses a `no-cors` external fetch, so this is a
bounded functional relay test, not an HTTP-body/status audit or an endpoint
packet trace. Detailed client DHCP/DNS exchanges, throughput, reliability across
other devices and long-term operation were not separately measured.

The original USB connection's before/active/after snapshots and final recovery
match. **Continuous USB connectivity is not established:** the coordinator's
private journal records USB roams during this trial, with cause unknown. Do not
read the endpoint comparisons or the final audit as an uninterrupted-uptime
claim.

## Diagnostics and causal limits

During join diagnostics, the coordinator briefly created/brought up a temporary
`rt3290diag` monitor and then removed it. The phone joined afterward; that
ordering does not establish that the monitor caused or fixed joining. The
packet-capture tool returned 1 with permission denied, and no packet-capture
artifact is present in the fifth trial's private-file manifest. No independently
captured beacon, authentication exchange, WPA handshake or RF samples are
published. Successful phone data transfer is distinct from a raw waveform or
CSI decoder demonstration.

Only hashes of the private join journal, capture-tool log and diagnostic
metadata are released. The temporary monitor's lifecycle and USB roams are
explicit coordinator reports, not new agent hardware observations.

## Recovery actually recorded

All five final audits reproduce offline from saved before/after inventories.
The runner stopped/deleted its temporary NM UUID, removed its runtime credential
directory, waited for its tracked per-interface dnsmasq identity to exit, and
removed newly created lease state. Saved `ip_forward=1` and `ip_dynaddr=0` values
were restored. In client trials with the automated HTTP rule, exact deletion
and post-NM absence were recorded.

The coordinator reported that initial recovery differences were confined to a
new rule-free IPv4 NAT table, inspected it, then explicitly requested
`recover-empty-nat`. Each result records the reviewed action. Final private
firewall snapshots normalize to the before definitions, and the final audits
reproduce exactly. Intermediate failed-audit/table snapshots are not preserved
in these directories; the intermediate sequence is kept distinct from the
independently reproducible final state. No broad firewall restore, UFW disable
or global networking-module unload is part of the recorded recovery commands.

The coordinator reports retaining parent FD 9 through reviewed `finish` and
releasing it only after recovery. The audit compares NM profiles/connections,
radio identities/modes/channels/peers, internal addresses, IPv4 routes/rules,
saved sysctls, checked PID/lease paths, and IPv4/IPv6 firewall definitions.
Counters and nft handles are excluded. It does not compare every kernel setting,
erase logs/conntrack history, unload newly loaded netfilter modules, or guarantee
recovery in future runs.

## Artifacts and provenance

Each trial has public result, audit and provenance files:

| Trial | Result | Audit | Provenance |
| --- | --- | --- | --- |
| `ap-trial-001` | [result](results/live-ap/ap-trial-001/result.json) | [audit](results/live-ap/ap-trial-001/audit.json) | [provenance](results/live-ap/ap-trial-001/provenance.json) |
| `ap-client-001` | [result](results/live-ap/ap-client-001/result.json) | [audit](results/live-ap/ap-client-001/audit.json) | [provenance](results/live-ap/ap-client-001/provenance.json) |
| `ap-client-002` | [result](results/live-ap/ap-client-002/result.json) | [audit](results/live-ap/ap-client-002/audit.json) | [provenance](results/live-ap/ap-client-002/provenance.json) |
| `ap-client-003` | [result](results/live-ap/ap-client-003/result.json) | [audit](results/live-ap/ap-client-003/audit.json) | [provenance](results/live-ap/ap-client-003/provenance.json) |
| `ap-client-004` | [result](results/live-ap/ap-client-004/result.json) | [audit](results/live-ap/ap-client-004/audit.json) | [provenance](results/live-ap/ap-client-004/provenance.json) |

The fifth trial has coordinator-recorded runtime revision
`e5e26573c6c4d002bd6910b2d14177ab0dd187a1` and hashes for the runner, file service
and preflight. The archiver verifies those hashes against that Git commit.
The earlier four did not record a runtime runner identity: their null fields
and original public archives remain unchanged. Review-time/worktree hashes are
not retroactively substituted for execution identity.

[private-files.json](results/live-ap/private-files.json) now identifies **59
private files** by name, byte count and SHA-256 only. This includes the manual
HTTP-rule sidecar for `ap-client-002`, fifth-trial runtime/confirmation metadata,
and diagnostic logs. Raw firewall/station/counter/journal data, credentials,
connection UUIDs and client identifiers stay private in ignored `.cache/`.
Passphrases were shown only in the coordinator terminal and private runtime
file; recorded cleanup confirms that runtime credential storage was removed.

[archive_ap_trials.py](archive_ap_trials.py) emits a strict field allowlist using
local evidence only. It rehashes the known payload, reproduces each final audit,
checks firewall fingerprints and expected command/probe exit codes, and rejects
unknown evidence members. It performs no hardware/network query or socket I/O.
For the fifth trial, explicit authorization and the stored confirmation
Booleans are required in addition to server events/counters before publishing
a verified Internet result:

```bash
sudo -n env PYTHONDONTWRITEBYTECODE=1 python3 tracks/sensing/archive_ap_trials.py \
  --trials ap-client-004 --wifi-only-confirmed-for ap-client-004 \
  > tracks/sensing/.cache/ap-client-004-public-archive.json
```

Public hashes cannot recreate withheld files or independently authenticate their
contents without access. Earlier derived archives preserve their original
archiver/source hashes; rerunning a newer archiver may update provenance fields.
See [verification.json](results/live-ap/verification.json) for checks of the new
archive and byte-identical preservation of the earlier four. All **44 tests**
pass. Test sockets are loopback-only; the browser's external fetch is mocked.
This archival pass performed no radio or external-Internet test.

[USE_CASES.md](USE_CASES.md) describes the demonstrated functions and their limits.
[AP_RUNBOOK.md](AP_RUNBOOK.md) covers parent-lock ownership, scoped HTTP access,
the bounded client window and recovery. No result here establishes motion, CSI,
Doppler, native BLE coexistence or arbitrary PHY waveform generation.
