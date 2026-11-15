# RF sensing and spatial measurements

Live AP evidence: [five coordinator trials](LIVE_AP.md) and
[demonstrated uses](USE_CASES.md). The fifth trial passed an owned-phone 1 MiB
roundtrip and functional Internet relay check with user-confirmed Cellular Data
off. One station and bidirectional forwarding counts corroborate the result.
All final audits pass 29/29; USB endpoint state recovered, with roams during
the successful trial and no uninterrupted-connectivity claim.

New: a bounded **Send a file** picker and opaque-ID API, verified over loopback
and JavaScript fixtures. [Usage and limits](AP_RUNBOOK.md#new-file-drop-section-loopback-tested-not-phone-validated);
phone/RF validation of this new UI remains unperformed.
[Loopback verification](results/file-drop/verification.json): 55 focused tests pass.

Phase 2: [AP capability/preflight assessment](PHASE2_AP.md) and the current
[parent-lock/client-session runbook](AP_RUNBOOK.md).
[ap_preflight.py](ap_preflight.py) has no apply mode;
[ap_trial.py](ap_trial.py) defaults to PLAN and requires explicit coordinator
execution under a root parent retaining FD 9.

First pass complete: [source-backed report and validation gates](REPORT.md).
The RT3290 and active 5 GHz USB adapter remain separate measurement paths;
no local motion, CSI, Doppler or 3D result is claimed.

* [Read-only RSSI/channel snapshot tool](measure.py) — fixed `iw` queries;
  offline counter differences preserve missing/invalid values.
* [Offline VHT SU feedback observability parser](feedback.py) — pcapng/radiotap,
  explicit CRC and report-size checks; validated on synthetic controls and a
  pinned external recording, not local USB reception.
* [Results](results/) and [source pins](sources.json) — input/tool hashes and
  explicit evidence classes. External source trees/recordings stay ignored.
* [Future coordinator capture/recovery plan](coordinator_capture.sh) — not run;
  requires an additional dedicated monitor adapter to preserve the active USB link.

```bash
python3 -m unittest discover -s tracks/sensing/tests -v
python3 tracks/sensing/replay_recorded.py
# Optional network fetch, then external-corpus replay:
python3 tracks/sensing/fetch_sources.py
python3 tracks/sensing/feedback.py tracks/sensing/.cache/11ac_SU_3x1_40.pcapng --evidence-kind third_party_recording
```

Only this folder is changed, on `research/stream-sensing`, for a draft PR to
`research/capability-streams`. Hardware mutations remain coordinator-owned under
[the shared rules](../../research/STREAM_RULES.md).
