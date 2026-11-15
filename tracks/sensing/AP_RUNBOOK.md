# Temporary AP/relay — coordinator-only runbook, not executed

This is a future mutation procedure for the coordinator. The delivered
`ap_preflight.py` never applies it. It needs an owned client, a separate console
for recovery, and a single bounded session. AP beaconing and association transmit
frames. No system installation, boot change, Bluetooth setup, module rebind,
USB reconfiguration, persistent NM profile or standalone firewall policy is
part of this procedure.

Use the internal `wlo1` only. Keep the associated `wlxd03745071a6d` untouched.
The generated profile is a routed IPv4 sharing connection, not a bridge or a
validated guest network. Review [the source-backed AP assessment](PHASE2_AP.md)
first, including global sysctl and dnsmasq lease side effects.

## 1. Hold the shared lock in a coordinator root terminal

Start at the managed worktree repository root. Keep this terminal alive through
setup, experiment, cleanup and final state verification; a failed child command
must not release the parent terminal's lock.

```bash
AP_REPO=$(pwd)
AP_COMMON=$(git rev-parse --path-format=absolute --git-common-dir)
exec {AP_LOCK_FD}>"$AP_COMMON/rt3290-hardware.lock"
flock -n "$AP_LOCK_FD" || exit 1
umask 077
AP_SESSION=$(mktemp -d "$AP_REPO/tracks/sensing/.cache/ap-session.XXXXXX")
python3 tracks/sensing/ap_preflight.py inventory > "$AP_SESSION/before.json"
python3 tracks/sensing/ap_preflight.py --inventory-file "$AP_SESSION/before.json" > "$AP_SESSION/plan.json"
```

Read the fresh plan. Stop if `blockers` is nonempty or the driver/device/channel
context differs from the assessed machine. Inspect
`/etc/NetworkManager/dnsmasq-shared.d/` for existing snippets before continuing;
the preflight does not inspect their arbitrary effects. Capture any additional
actual lease/PID paths for the installed build if they differ from the checked
paths. Do not activate until those effects and cleanup are understood.

Record `ip_forward` and `ip_dynaddr` from this session's before JSON (not the
historical checked-in values). Confirm no other sharing session or concurrent
network manager configuration change will occur. Existing firewall configuration
remains in force; no flush, bulk restore or daemon restart is allowed as cleanup.

## 2. Prepare runtime-only credentials and the in-memory profile

The following commands mutate state and are **not** preflight commands. They are
for an explicitly scheduled coordinator session only. The PSK is read privately,
never stored in the generated plan/keyfile or passed as a command-line argument.

```bash
AP_UUID=29d3af49-8cf3-4be4-b8c7-44a96ea79c7f
AP_RUNTIME=$(mktemp -d /run/rt3290-ap.XXXXXX)
read -r -s -p 'Temporary WPA2 passphrase (8-63 ASCII characters): ' AP_PSK
printf '\n'
# Coordinator validates passphrase length/content before writing it.
printf '802-11-wireless-security.psk:%s\n' "$AP_PSK" > "$AP_RUNTIME/passwords"
unset AP_PSK
chmod 600 "$AP_RUNTIME/passwords"
```

Use the **exact reviewed argv array** from the fresh plan for the in-memory add:

```bash
python3 - "$AP_SESSION/plan.json" <<'PY'
import json,subprocess,sys
plan=json.load(open(sys.argv[1]))
assert plan['mode']=='PLAN' and plan['ready_for_coordinator_review'] and not plan['blockers']
subprocess.run(plan['future_add_profile_argv'], check=True)
PY
```

That array includes `save no`, `autoconnect no`, a fixed UUID, `ifname wlo1`,
AP mode, band `bg`, channel 6, RSN/CCMP, `psk-flags 2`, shared
`10.42.113.1/24`, `never-default yes` and disabled IPv6. Stop if creation fails.
Do not substitute `nmcli device wifi hotspot`, which normally creates a profile
with different persistence behavior. Do not modify any existing connection.

## 3. Activate once and validate the bounded session

```bash
nmcli --wait 30 connection up uuid "$AP_UUID" ifname wlo1 passwd-file "$AP_RUNTIME/passwords"
# Read-only confirmation, not another activation:
iw dev wlo1 info
nmcli -g GENERAL.STATE,IP4.ADDRESS device show wlo1
iw dev wlxd03745071a6d link
ip -4 route show default
```

If activation fails, clean up; do not retry repeatedly or alter the USB link.
Check that `wlo1` is AP on 2437 MHz and USB retains its original association,
primary 5200 MHz/80 MHz configuration and default route. No maximum throughput
or RF coexistence performance is implied by that check.

On the owned client, verify in order: the intended temporary SSID and WPA2
handshake; a lease in `10.42.113.0/24`; router/DNS pointing at the AP; reachability
of the AP; DNS resolution; and an owned Internet service. Record client-side
results and timestamps, not only laptop-side counters. One known short transfer
and a session no longer than two minutes is the initial gate. Without an owned
client, label the result AP-activation-only and skip relay claims.

For peer isolation, a separate two-client test is required. Do not infer it from
one client or from `ap-isolation=1`. Do not generate arbitrary injected or custom
PHY traffic as an extension of this AP experiment.

## 4. Stop and remove only the experiment's state

Regardless of success or failure, under the same still-held lock:

```bash
nmcli --wait 15 connection down uuid "$AP_UUID"
nmcli connection delete uuid "$AP_UUID"
rm -f -- "$AP_RUNTIME/passwords"
rmdir -- "$AP_RUNTIME"
```

A not-active/not-found error is expected only if the corresponding earlier step
failed; inspect actual state. Never delete a pre-existing UUID, and do not stop
all dnsmasq or NetworkManager processes. NM should stop its own per-interface
DHCP/DNS process and remove its own sharing rules.

Restore **both** saved global sysctls after confirming no other sharing session
has started. This block reads only the captured numeric baseline and writes
only those two reviewed values:

```bash
python3 - "$AP_SESSION/before.json" <<'PY'
import json,subprocess,sys
values=json.load(open(sys.argv[1]))['sysctls']
assert values['ip_forward'] in ('0','1') and values['ip_dynaddr'] in ('0','1','2')
subprocess.run(['sysctl','-q','-w',
                'net.ipv4.ip_forward='+values['ip_forward'],
                'net.ipv4.ip_dynaddr='+values['ip_dynaddr']], check=True)
PY
```

The initial assessment had `ip_forward=1`, so setting it unconditionally to zero
would break the recovery contract. No sysctl file under `/etc` is written.

Inspect the checked PID/lease paths against the before JSON. If a lease file was
absent before, is now present, and the experiment's per-interface dnsmasq has
stopped, remove **only that newly created internal-interface lease file**. If a
file existed before, this plan should have blocked activation; do not overwrite
or delete it. Normal NM logs and connection-tracking history are not erased.

## 5. Audit before releasing the lock

```bash
python3 tracks/sensing/ap_preflight.py inventory > "$AP_SESSION/after.json"
python3 tracks/sensing/ap_preflight.py audit --before "$AP_SESSION/before.json" --after "$AP_SESSION/after.json" > "$AP_SESSION/audit.json"
cat "$AP_SESSION/audit.json"
```

Require `all_checks_passed=true`. This checks that no temporary UUID/active
connection remains, the internal NIC is managed/disconnected with no IPv4
address, USB peer/channel/mode are retained, routes/rules and sysctls match, and
firewall rule definitions and checked auxiliary files match. The audit tool is
read-only and cannot repair residue or certify arbitrary external state.

If the firewall differs, inspect its definitions under the lock. The reviewed NM
objects use `nm-sh-in-wlo1`, `nm-sh-fw-wlo1`, `nm-shared-wlo1` and the chosen AP
subnet. A leftover object must be demonstrably created by this session and have
no unrelated rules/references before the coordinator removes it. A newly created
empty NAT table may also explain an exact-definition difference. No generic
`iptables -F`, `iptables-restore`, `nft flush ruleset`, UFW disable, networking
service restart or global module unload is an acceptable recovery shortcut.
This is intentionally a manual exception path; an unexpected difference is not
an automatic repair authorization.

If the internal interface has associated elsewhere or remains AP, retain the
lock and recover only that physical device using the recorded before state.
Do not rebind or disconnect the active USB device. Preserve failed-state
evidence and stop after one trial if recovery is uncertain. After reviewed
cleanup, recapture/audit again. Release the lock only when the original state is
verified:

```bash
# Only after the audit and any manual review pass:
flock -u "$AP_LOCK_FD"
exec {AP_LOCK_FD}>&-
```

An interrupted terminal, SIGKILL or kernel hang can bypass manual cleanup. The
separate recovery console must acquire/retain the shared lock before corrective
actions. This runbook has been reviewed as a plan; activation, client services,
firewall/sysctl recovery and failure recovery remain live validation gates.
