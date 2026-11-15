# Demonstrated active Wi-Fi uses

The internal RT3290 and separate USB adapter now have an owned-phone test beyond
host-local software checks. The evidence is [ap-client-004](results/live-ap/ap-client-004/result.json),
the user's stored Cellular Data-off confirmation, and a reproduced 29/29 final
recovery audit. [LIVE_AP.md](LIVE_AP.md) keeps earlier zero-client trials separate.

| Use | What succeeded | Practical limit |
| --- | --- | --- |
| Temporary internal 2.4 GHz AP alongside a USB 5 GHz uplink | NM activated channel six, and the user saw/joined the SSID; one associated station was recorded | No independent beacon/handshake packet capture; no multi-device or long-term coverage test |
| Known-data phone/laptop exchange | The diagnostic page downloaded and returned 1 MiB intact; server content/hash checks and consistent non-host events passed | Generated test data only; no production file-sharing/authentication service or sustained throughput result |
| IPv4 Internet relay for the phone | User confirmed Cellular Data off and Internet PASS; browser report correlated with 2,212 outbound and 4,193 established-inbound packets | One bounded functional test; no endpoint-body audit or separate detailed client DHCP/DNS trace |
| Temporary setup and recovery | In-memory profile and runtime PSK removed; dnsmasq exited; saved sysctls/firewall/profile state restored; 29/29 checks passed | USB roams occurred during the successful trial; endpoint recovery is not a continuity guarantee |

The workflow uses the installed stock Wi-Fi stack, NetworkManager, supplicant
and dnsmasq. It needs no persistent NM profile, boot setting or driver
installation. Client mode installs only a scoped session-owned TCP/8765 accept
rule for the local diagnostic page and removes it exactly; it does not disable
UFW or open a broad forwarding/input policy.

Use [the coordinator runbook](AP_RUNBOOK.md) to plan a future owned-device
session. The runner defaults to PLAN. Hardware setup, any transmission and
recovery require the coordinator's parent-held shared lock. This is a temporary
lab service: peer-isolation enforcement, broader guest-network policy, other
client devices, performance and unattended operation remain separate work.

Normal AP/relay success does not validate raw ADC layout, sample clock, a CSI
exporter, a Bluetooth transport or custom PHY waveform control. Earlier RSSI,
channel-counter and offline feedback tooling remains in [REPORT.md](REPORT.md).

## New implementation: temporary file drop

The page now provides a file picker backed by raw `POST /drop` and opaque-ID
downloads. It accepts up to 4 MiB per file, eight files / 32 MiB per session,
and returns size, SHA-256 and a download link. Files are created exclusively
under private session storage; filenames and request paths cannot select host
files. See [the file-drop workflow](AP_RUNBOOK.md#new-file-drop-section-loopback-tested-not-phone-validated).

This feature has meaningful loopback HTTP and JavaScript-fixture coverage,
including limits, concurrent uploads, interruptions, collisions and symlink/
path rejection. It has **not** been validated with an owned phone or over RF.
The earlier AP004 evidence remains limited to its generated 1 MiB diagnostic
and Internet test; it is not relabeled as validation of the new picker.
