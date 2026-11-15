# Temporary AP and owned-client workflow

The coordinator completed five AP activations; the fifth also passed an owned-
phone roundtrip and functional Internet relay check with Cellular Data off;
[the live record](LIVE_AP.md) separates those results from client/Internet
validation. This runbook follows [ap_trial.py](ap_trial.py) and
[file_exchange.py](file_exchange.py). The runner defaults to PLAN; `--execute`
transmits AP traffic and is exclusively a coordinator action. Do not launch it
as a standalone child that owns the only copy of the hardware lock.

## Read-only planning

From the managed worktree root:

```bash
python3 tracks/sensing/ap_trial.py
python3 tracks/sensing/ap_preflight.py
```

The first prints the proposed action. The preflight performs read-only queries
and validates a profile through `nmcli --offline`; privileged firewall/supplicant
reads may be unavailable without root. Neither command starts an AP. No system
installation or persistent boot/profile/firewall configuration is required.

## Open a parent root terminal and retain FD 9

Use an interactive root terminal/PTY that stays alive after a child exits. Start
the root shell first, then open the lock there; sudo commonly closes extra file
descriptors when starting a new command. The commands below are future
coordinator actions, not part of the archival/test pass.

```bash
sudo -n bash --noprofile --norc -i
# In that root terminal, cd to this managed worktree's repository root.
AP_REPO=$(pwd)
AP_COMMON=$(git -c safe.directory="$AP_REPO" rev-parse --path-format=absolute --git-common-dir)
umask 077
exec 9>"$AP_COMMON/rt3290-hardware.lock"
flock -n 9 || { echo 'Hardware lock is busy; stop here'; }
```

Only continue after `flock` succeeds. Keep this parent terminal open through all
setup, experiment, recovery and final review. Do not append `exec python3` or put
the entire session in a short-lived noninteractive wrapper. The runner checks
that both its inherited descriptor and its parent's `/proc/.../fd/9` refer to the
shared lock inode, then locks that inherited open file description. Closing or
crashing the child therefore leaves the parent's descriptor and lock intact.
An actual OS-subprocess test covers that behavior. Closing/killing the parent
terminal still loses that protection.

## Run one new, bounded trial

Choose a **new** directory name each time. Reusing a recorded name is rejected
before activation. For AP plus host-local checks:

```bash
python3 tracks/sensing/ap_trial.py --execute --inherited-lock-fd 9 ap-trial-NEW
```

For an owned client and diagnostic browser page:

```bash
python3 tracks/sensing/ap_trial.py --execute --inherited-lock-fd 9 --client-session ap-client-NEW
```

The optional `--simple-test-password` flag selects the user-requested temporary
test passphrase for a short owned-device session. It is not a production default:

```bash
python3 tracks/sensing/ap_trial.py --execute --inherited-lock-fd 9 --client-session --client-wait-seconds 600 --simple-test-password ap-client-NEW
```

Without that option, the runner generates a temporary random PSK. The PSK is
written only to a private mode-0600 file in a mode-0700 runtime directory. Client
mode also prints it to the coordinator's terminal with the temporary SSID and
local URL. Keep credentials and that terminal output out of published evidence;
no passphrase belongs in result JSON, screenshots or the public archive.

For each execution, the code runs a fresh preflight under the lock. It requires
the internal `rt2800pci` radio to be managed/disconnected, the protected USB
adapter associated on 5 GHz, distinct PHYs, usable channel six, no subnet/profile
collision, expected routing and firewall support, and reviewed supplicant AP
capability. Existing `dnsmasq-shared.d` snippets block the automated trial.

It creates only its own previously absent UUID with `save=no`, `autoconnect=no`,
`ifname=wlo1`, band `bg`, channel 6, WPA2/RSN/CCMP, `psk-flags=2`,
`10.42.113.1/24` in shared mode, `never-default=yes`, and disabled IPv6. It marks
creation attempted before calling NM, so an uncertain add still schedules
cleanup of that known-fresh UUID. It never changes the USB connection profile.

After NM activation, saved observations must show the internal AP on 2437 MHz,
the AP address present, and the protected USB peer/interface info/default route
retained. A host-local 1 MiB HTTP roundtrip and `localhost` DNS response follow.
These requests go from the laptop to its own AP address and do not cross the
radio link or demonstrate client DHCP/Internet service.

## Owned iPhone/iPad/browser session

With `--client-session`, the diagnostic server then listens at
`http://10.42.113.1:8765/` for 180 seconds by default.
`--client-wait-seconds 600` gives the owned device a bounded ten-minute window
(the accepted integer range is 1..1800). The printed session window matches the
requested value. On the owned device:

1. Join the temporary SSID using the passphrase shown in the coordinator's
   terminal. Keep the test Wi-Fi selected if the device reports no Internet.
2. Open the displayed local HTTP URL and tap **Run 1 MiB roundtrip**. The page
   downloads generated test data and uploads those same bytes; no personal file
   is selected. The server compares it byte-for-byte with the known reference
   and returns a SHA-256 result.
3. For Internet-path validation, disable alternative cellular/VPN routing for
   the test as appropriate and observe the page's separate Internet status.
   The page attempts an external `https://example.com/` fetch, then reports its
   outcome to the local server. This happens only during the coordinator-owned
   browser experiment; the unit test mocks that external fetch.

NetworkManager's normal sharing input chain allows DHCP/DNS but not this HTTP
port on the observed UFW host. Client mode now temporarily inserts exactly one
TCP/8765 accept rule into the session-owned `nm-sh-in-wlo1` chain, restricted to
source `10.42.113.0/24`, destination `10.42.113.1`, and the
`rt3290-file-exchange` comment. A context finalizer removes the exact rule even
on insertion timeout or client/server errors. NM teardown then removes its own
chain; the runner probes exact-rule absence again and refuses `finish` if that
verification is unresolved. It never opens a general input/forward policy.

The runner waits for a matching upload from an address other than the host's
loopback/AP address, then allows another 15 seconds for the Internet report.
It captures an associated-station count and NM forwarding packet counters.
Current code marks its Internet acceptance condition only when the client
roundtrip succeeds, the browser reports external-fetch completion, a station is
present, and both outbound and established-inbound forwarding counters are
positive. Treat that source predicate as correlated signals until the user
confirms that alternative cellular/VPN paths were disabled; the predicate alone
does not establish that physical condition. A report from a phone using another
Internet path alone is insufficient.
These are bounded diagnostic conditions, not a throughput benchmark or proof of
every routing/endpoint detail.

With no successful owned client, the result remains client/relay-unverified.
A generated AP profile is not a transparent bridge, validated guest boundary,
CSI path or custom-waveform transmitter. Peer isolation needs two owned clients
and a separate enforcement test.

## New file-drop section (loopback-tested, not phone-validated)

The same page now has a separate **Send a file** section. In a future owned-phone
session, choose a file no larger than 4 MiB and tap **Upload file**. The page
shows the stored byte count, SHA-256 and a **Download saved file** link. Downloads
use an opaque generated `.bin` name; the original filename is displayed only
locally as text and never selects a server path.

The file-drop quota is eight files / 32 MiB per server session, separate from the
fixed diagnostic `received.bin`. Empty files count toward the eight-file limit.
The service accepts raw `POST /drop` bytes, returns an opaque ID/size/hash/link,
and serves `GET /drop/<ID>` only for files accepted in that session. It creates
private mode-0700 `drop/` storage with mode-0600 files and exclusive creation;
symlinks, replacement files and arbitrary path requests are refused. A partial
or timed-out upload is removed without consuming quota. The upload deadline is
ten seconds, independently of the overall AP/client window.

Use file drop **before** the diagnostic **Run 1 MiB roundtrip** button if more
time is needed: successful diagnostic completion ends the runner's client wait
after its Internet-report grace period. File-drop uploads do not set the
diagnostic success event or extend the bounded session. Download wanted files
before the service stops; a restarted server does not adopt old drop storage.

User-selected file bytes remain in the private session's `.cache/<trial>/drop/`
after shutdown until the coordinator retrieves/removes them. They are not AP
proof and must not be published with research evidence. The archival allowlist
rejects an unreviewed drop directory. Preserve the original AP archives; clean
only the new session's user-file directory after retaining wanted files.

The new UI/API was verified using local HTTP, quota/error/path tests and a
JavaScript fixture. AP004's owned-phone proof covers the original generated
1 MiB diagnostic only. No phone/radio test of this new file picker is claimed.
No new AP activation is required to reproduce the automated tests.
[Verification](results/file-drop/verification.json) records 11 new file-drop
tests plus all 44 prior tests passing (55 total), including FIFO replacement
without blocking.

## Automatic cleanup, then an explicit review gate

The runner addresses only its own UUID with NM down/delete, independently
attempts private-credential removal and both saved sysctl restorations, and
waits up to four seconds for the exact tracked per-interface dnsmasq PID/start
identities to exit. It removes only a newly created lease file after the NM
connection is absent and the tracked process is stopped. It records failures
instead of silently treating them as recovery.

The reviewed NM source changes **both `ip_forward` and `ip_dynaddr`** during
sharing. Restore the captured values, not an assumed zero. The completed trials
saved/restored 1 and 0 respectively. No `/etc/sysctl*` file is written and no
unrelated process is killed.

The child writes private evidence and prints `COORDINATOR_REVIEW_PENDING`.
While it is waiting, type review actions into the child's stdin, not as shell
commands:

* `finish` — accepted only when the full saved-state audit passes, private
  runtime credentials are recorded removed, explicit dnsmasq-exit/absence
  evidence is true, and none of the tracked identities remains alive.
* `recover-empty-nat` — only after the coordinator inspects the private before
  state and current table. All non-firewall checks must already pass. The helper
  refuses a pre-existing IPv4 NAT table and refuses rules/objects other than the
  allowed base-chain names. It deletes only a new rule-free `ip nat` table.
  The five archived trials used this reviewed recovery action. It is never automatic.
* `verify-dnsmasq-absence` — a separate coordinator-reviewed exception path that
  scans real dnsmasq process arguments for this AP/interface and records absence;
  it kills nothing. Empty/unknown PID capture alone cannot pass `finish`.

The next loop writes a fresh after-inventory/audit. No broad firewall restore,
`iptables -F`, `nft flush ruleset`, UFW disable, service restart or networking
module unload is an acceptable recovery shortcut. If an action fails or the
child exits unexpectedly, the parent keeps FD 9: inspect recorded state and
complete targeted recovery under that lock. Do not rerun an AP automatically.
An inherited descriptor cannot protect against loss of the parent process or a
kernel hang; a separate recovery console must acquire/retain the shared lock
before corrective actions.

After the child exits, inspect its result and final audit in the private trial
directory. Require all comparison checks, credential removal and process-exit
conditions; check the child's exit status as well. A failed trial can recover
cleanly while retaining a nonzero trial exit status. Do not release FD 9 merely
because the child exited. Only after final verification in the parent:

```bash
flock -u 9
exec 9>&-
```

The successful fifth session also had a separate coordinator diagnostic monitor
created and removed; phone joining afterward does not establish a causal fix.
Its packet capture failed with permission denied, and USB roams appeared in the
private journal. This monitor is not a required or automatic step in the runner.
Preserved endpoint snapshots and a final passing audit do not prove continuous
USB connectivity. Keep such interventions in runtime/diagnostic provenance.

Publish only redacted aggregates and private-file hashes using
[archive_ap_trials.py](archive_ap_trials.py). Keep raw firewall/station/counter
files and credentials private. [LIVE_AP.md](LIVE_AP.md) distinguishes actual
host-local results, owned-client results and tests that remain unperformed.

For a delayed interactive phone test, `--client-wait-seconds 1800` permits a
bounded 30-minute window. The coordinator retains the lock through cleanup.
