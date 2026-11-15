# Phase 2: temporary internal AP with the USB uplink preserved

The internal RT3290 has now been activated as a **2.4 GHz AP alongside the USB
5 GHz uplink** in five coordinator trials. In `ap-client-004`, the user confirmed
joining with Cellular Data off and File/Internet PASS. A known 1 MiB client
roundtrip, one station and 2,212 outbound / 4,193 established-inbound packets
corroborate a bounded functional relay result. All final recovery audits pass
29/29. USB endpoint state recovered, but private diagnostics record roams during
this trial, so continuous connectivity is not claimed.

See [LIVE_AP.md](LIVE_AP.md) for redacted results and recorded runtime provenance,
and [USE_CASES.md](USE_CASES.md) for demonstrated functions. The earlier four
trials proved host-local services only. The preflight remains PLAN-only; the
separate [runner](ap_trial.py) needs explicit coordinator execution beneath a
parent-held lock. [AP_RUNBOOK.md](AP_RUNBOOK.md) follows that workflow.

## Initial preflight evidence from this machine

[Read-only inventory](results/phase2/inventory-before.json) and
[generated PLAN](results/phase2/ap-plan.json) record these facts with command
arguments, return codes and output hashes. The inventory was run with root read
permission for firewall and supplicant properties. An unprivileged inventory
can leave those fields unknown and correctly block readiness.

| Layer | Internal RT3290 | Protected USB adapter |
| --- | --- | --- |
| Driver / PHY | `rt2800pci`, `phy4`, PCI 02:00.0 | `rtw_8821au`, `phy0`, separate USB device |
| Initial state | NM-managed, disconnected, managed mode, no IPv4 address | NM-managed, connected, primary 5200 MHz, width 80 MHz, center 5210 MHz |
| Kernel/NM AP support | `iw` AP mode and `start_ap`; NM `WIFI-PROPERTIES.AP=yes` | AP also advertised, but never selected as the AP target |
| Simultaneous interfaces | Up to 8 AP/mesh interfaces, **one channel**; no advertised hardware STA+AP combination | One managed plus one AP/P2P role, **one channel**; this does not provide independent 2.4/5 GHz channels on one USB PHY |
| Concrete AP implementation | rt2x00 advertises AP when beacon entries exist; rt2800 has beacon-memory/configuration paths | Irrelevant to the selected relay; leave its association and configuration alone |

The separate PHYs make the two-band plan possible without requiring STA+AP on
the internal card. Eight AP interfaces do not imply eight radio channels, eight
spatial streams, or a tested client limit. No throughput or RF-coexistence
performance has been measured.

Installed tools: NetworkManager/nmcli **1.46.0**, iw **6.7**, wpa_supplicant
**2.10**, dnsmasq **2.91**, iptables **1.8.10 (nf_tables)**. `hostapd` is absent.
Root read-only D-Bus access reports `ap` among the running supplicant's
capabilities, so absence of hostapd is not by itself a blocker to NetworkManager's
AP path. These were preflight observations; later live NM activation and AP
mode observations are separately archived. A client association/handshake
still needs client evidence.

The selected channel-six row is enabled and has no `no IR`/radar restriction in
the current PHY report. The preflight uses the current kernel flags and does not
change the regulatory domain. The route to a public IPv4 address was inspected
with `ip route get`, which sends **no network packets**. Current IPv4 defaults use
the USB adapter, standard policy rules are present, and the proposed
`10.42.113.0/24` does not overlap existing routes.

## What the tool does

[ap_preflight.py](ap_preflight.py) defaults to `plan`. It performs only read
queries, sysfs/proc reads and a daemon-free `nmcli --offline connection add`.
It emits reviewable future argv arrays, a WPA2/RSN/CCMP keyfile with **no PSK**, and
the recovery baseline. It never submits the future daemon-backed add/up/down/delete
commands. Its profile is `save=no`, `autoconnect=no`, `band=bg`, channel 6,
`ipv4.method=shared`, `ipv4.never-default=yes`, `ipv6.method=disabled`,
`psk-flags=2`, and `ap-isolation=1`.

```bash
# Read-only privileged inventory; writes only the requested local JSON output.
sudo -n python3 tracks/sensing/ap_preflight.py inventory > tracks/sensing/.cache/ap-before.json
# PLAN is the default; saved inventory enables completely offline replay.
python3 tracks/sensing/ap_preflight.py --inventory-file tracks/sensing/.cache/ap-before.json
# Validate/render the proposed profile without accessing the NM daemon:
python3 tracks/sensing/ap_preflight.py profile
# Compare saved inventories after a later coordinator experiment:
python3 tracks/sensing/ap_preflight.py audit --before tracks/sensing/.cache/ap-before.json --after tracks/sensing/.cache/ap-after.json
```

The default unprivileged invocation is also read-only. Missing privileged
firewall/supplicant evidence blocks readiness rather than being treated as a
successful check. `ready_for_coordinator_review` means the finite preflight
checks passed; `live_ap_verified`, `owned_client_verified` and
`internet_relay_verified` remain false. A nondefault channel must be checked with
a new live inventory for that selected channel; reusing a channel-six snapshot
for a different channel blocks the plan.

Blocking checks include distinct physical devices, the exact expected drivers,
the internal card's disconnected/NM state, USB's existing 5 GHz association,
AP/supplicant/tool support, current channel flags, subnet conflicts, policy
routing, existing sharing state, the planned UUID already existing, and missing
firewall evidence. It does not infer usability from advertised TX management
frame types or substitute an offline keyfile for driver activation.

## Cleanup behavior found in primary source

[Phase-2 pins](sources-phase2.json) identify exact source/document bytes and
revisions. Upstream NetworkManager 1.46.0 matches the installed version number;
Ubuntu source/binary equivalence is not established.

* [NM's `nmcli` manual](https://networkmanager.dev/docs/api/1.46.0/nmcli.html)
  documents `--offline` as daemon-free and `save=no` as in-memory profile creation.
  The preflight exercised only the former; the later coordinator trials used
  in-memory add/up/down/delete and a private runtime `passwd-file`, with no
  passphrase in command arguments or public result JSON.
* [`rt2x00lib_set_if_combinations` / interface mode setup](https://github.com/torvalds/linux/blob/v6.8/drivers/net/wireless/ralink/rt2x00/rt2x00dev.c#L1320)
  restrict the AP/mesh combination to one channel. The
  [rt2800 beacon implementation](https://github.com/torvalds/linux/blob/v6.8/drivers/net/wireless/ralink/rt2x00/rt2800lib.c#L1411)
  is a real driver path behind AP advertising. It is not an AP test result.
* [`_dev_ipshared4_init`](https://gitlab.freedesktop.org/NetworkManager/NetworkManager/-/blob/1.46.0/src/core/devices/nm-device.c#L12976)
  sets **both `ip_forward` and `ip_dynaddr` to 1** and may load netfilter modules.
  The inspected shared teardown stops dnsmasq and applies firewall removal, but
  does not restore those global sysctls. Current observed values are
  **`ip_forward=1`, `ip_dynaddr=0`**. Thus normal AP shutdown alone is not evidence
  of complete recovery. Save and restore both values in the coordinated session;
  never assume the correct final value is zero.
* [`nm-firewall-utils.c`](https://gitlab.freedesktop.org/NetworkManager/NetworkManager/-/blob/1.46.0/src/core/nm-firewall-utils.c#L242)
  installs/removes a MASQUERADE rule plus interface-specific input/forward chains.
  For `wlo1`, the reviewed names/comments are `nm-sh-in-wlo1`, `nm-sh-fw-wlo1` and
  `nm-shared-wlo1`. The local NM configuration selects **iptables**, despite the
  iptables binary using the nf_tables backend. Existing UFW rules are present.
  Do not switch backends, flush rules, or disable UFW for the experiment.
* [`nm-dnsmasq-manager.c`](https://gitlab.freedesktop.org/NetworkManager/NetworkManager/-/blob/1.46.0/src/core/dnsmasq/nm-dnsmasq-manager.c#L94)
  starts a per-interface DHCP/DNS process, ignores the default dnsmasq config,
  but can load `dnsmasq-shared.d` snippets. Lease state can persist under NM's
  state directory; normal stop unlinks its PID file, not necessarily its leases.
  The preflight requires the checked internal PID/lease paths to be absent;
  the coordinator must also inspect installed shared snippets before activation.

The recovery auditor compares profile UUID sets, active connections, both
radios' identities/modes/channel and peer, IPv4 routes/rules/addresses, both
sysctls, checked PID/lease paths, and IPv4/IPv6 iptables plus nft rule definitions.
It ignores packet counters, timestamps in iptables comments and nft handles;
actual rule changes are retained. Missing firewall data cannot pass an audit.
The auditor is read-only and does **not** repair residue automatically.

The initial inventory has `ip_tables`/`nf_conntrack` loaded, but no inventoried
`iptable_nat`/`nf_nat`/`nft_chain_nat`. A later shared activation may leave loaded
netfilter modules or newly created empty kernel tables after rule cleanup. They
are not persistent boot configuration. The auditor deliberately reports changed
rule/table definitions; an exact clean result must not be asserted until the
coordinator has reviewed any difference. Never unload global networking modules
or delete a table containing unrelated rules merely to make an audit pass.

## End-to-end limits and other requested active functions

This is a proposed routed/NAT relay, not a transparent Wi-Fi bridge. The live
AP activations established the AP mode/address and host-local service layer. An owned client must separately
verify WPA association, DHCP address/router/DNS, reachability of the AP, DNS and
an owned Internet endpoint through the USB route, followed by sustained transfer
while the original USB link remains stable. The machine's own Internet access
is not proof of forwarding for the client. The fifth trial supplies the bounded owned-client result above; detailed
client DHCP/DNS protocol exchanges were not separately captured.

`ap-isolation=1` requests peer separation; enforcement needs two owned clients.
NAT and this property do not by themselves isolate clients from the laptop's
host services or upstream LAN. Do not describe the proposed AP as a validated
guest-security boundary. DHCP/DNS/firewall policy and any installed shared
snippets remain part of the live validation gate.

The Bluetooth PCI function currently has no bound driver and the inventory has
no HCI controller. Thus concurrent native BLE+Wi-Fi is unavailable in the
current software state; silicon register clues do not establish a working BLE
transport or coexistence performance. The AP plan changes nothing on that
function. Likewise `iw`'s supported management TX frame types are not proof of
arbitrary packet injection or custom PHY/IQ waveform control. No such transmit
path was exercised. The AP implementation is the bounded, source-backed active
function selected for this pass.

## Verification and next gate

The original PLAN-only phase passed thirty focused tests (12 added then), including protection of the
USB AP target, unknown/connected/internal states, subnet/default-route conflicts,
policy routing, disabled/no-IR channels, duplicate profiles, existing sharing,
missing privileged evidence, unconditional offline profile validation, firewall
counter normalization versus real rule changes, and sysctl/profile/peer recovery
failures. All 18 original sensing/parser tests remain passing.

The local NM validator accepted the exact proposed profile, with no daemon
profile created. An independent after-inventory and
[recovery audit](results/phase2/no-mutation-audit.json) verify that the read-only /
offline work left the recorded network state unchanged. See
[verification](results/phase2/verification.json). Earlier evidence and the shared
manifest remain separate from the later live evidence. The current focused
suite has 44 tests, including the real loopback coordinator-transfer test,
parent-lock survival, explicit dnsmasq release gate, and a diagnostic-page
roundtrip with its external fetch mocked. No radio action is part of those
unit tests. [The live archive](LIVE_AP.md) records completed activations and
recovery; [the coordinator runbook](AP_RUNBOOK.md) covers the owned-client gate.
