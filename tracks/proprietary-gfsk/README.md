# Proprietary 2.4 GHz GFSK: first pass

The bounded offline target is **nRF24L01+ Enhanced ShockBurst with dynamic payload
length (ESB/DPL)**. Framing, known-address matching and CRC now pass three
independent published examples, 384 synthetic combinations, and an independent
C decoder cross-check of 51 frames plus 51 corruptions. **No RT3290 ESB reception
or GFSK demodulation has been demonstrated.**

**Native Bluetooth follow-up:** [the pinned RTBT source/binary audit](NATIVE_BT_AUDIT.md)
finds a concrete pre-HCI descriptor observation point and an unwhitened DTM test
path. Normal BLE scanning still has incompatible address/header/CRC processing;
CRC-error DMA delivery and complete ESB bits remain unproved. The follow-up has
15 passing offline tests and performs no native or hardware operation.

**LE transmit-state follow-up:** [the power/calibration dependency audit](NATIVE_TX_STATE.md)
shows that event-3 initialization does run RT3290 RF setup and initializes LE
power indices. It identifies a hardcoded EEPROM format and a separate timer
fallback without proposing a state patch. That audit brought the suite to 21 tests;
all prior result artifacts are retained unchanged.

[The plan-default TX observer](OBSERVER.md) can read bounded configuration from
the coordinator's existing verified helper. The coordinator subsequently ran it
in `bridge-tx-config-001`: class-1 table **02 0d 1e 2f 3f**, all three indices
**3**, selected raw code **0x2f (47)**. These are software configuration bytes,
not dBm or proof of MCU application/on-air transmission. The
[source-versus-observation report](NATIVE_TX_STATE.md#coordinator-observation-bridge-tx-config-001)
and [aggregate](results/native-tx-observation.json) retain exact input/source
hashes. This stream only read the two exported files; the coordinator owned the
live trial and confirmed recovery. The latest suite has 28 passing tests.
Observer execution requires the inherited FD 9 lock.

[The findings](FINDINGS.md) separate documented protocol behavior, software
validation, recorded capture inventory, and conditional bandwidth/timing models.
[The cooperating experiment](EXPERIMENT.md) specifies the transmitter, reception
gates, shared hardware lock and recovery. It was not executed in this pass.

All commands below are run from the repository root. The required offline tools
use Python's standard library; no packages, driver installation or radio access
are needed:

```bash
python3 -m unittest discover -s tracks/proprietary-gfsk/tests -v
python3 tracks/proprietary-gfsk/assess.py
python3 tracks/proprietary-gfsk/esb.py tracks/proprietary-gfsk/synthetic-short-frame.bits \
  --address-air c2a739d46b --crc-width 16 --expect-payload 0011aa55
python3 tools/verify_evidence.py
```

`esb.py` consumes **ASCII hard bits**, optionally separated by whitespace. It is
not an I/Q reader. The address is in on-air byte order, each byte MSB first. A
known address and explicit CRC width are required. `--invert` explicitly tries
the other demodulator polarity. CRC-valid frames retain a separate
`expected_payload_match` result; the CLI exits 1 when no frame matches the
requested content. Malformed input exits 2. Results are capped at 256 frames and
1,048,576 bits (2,097,152 input text bytes). Empty frames are accepted as an ACK
shape; direction cannot be inferred from that shape alone.

The committed `synthetic-short-frame.bits` contains a generated 105-bit frame:
air address `c2a739d46b`, payload `0011aa55`, PID 0, NO_ACK 1, CRC16 `292d`.
It is synthetic input, not a receiver recording or a validated RF waveform.

The optional independent comparison first downloads hash-pinned reference
material into ignored `.cache/`, then compiles and runs only a C hard-bit decoder:

```bash
python3 tracks/proprietary-gfsk/fetch_references.py  # Explicit network preparation
python3 tracks/proprietary-gfsk/crosscheck.py        # Offline; requires an existing cc
```

[references.json](references.json) records revisions and hashes. Third-party
source, the manufacturer's PDF and the compiled executable remain ignored.
Original implementation code is GPL-2.0-only; no third-party decoder code is
incorporated. Selected independent packet bit strings are identified as reference
data in [vectors.json](vectors.json).

Results are reproducible in [results/assessment.json](results/assessment.json)
and [results/crosscheck.json](results/crosscheck.json). Both include source/input
hashes, parameters and commands. The existing shared evidence manifest is
unchanged. Follow [the stream rules](../../research/STREAM_RULES.md); this track
owns only `tracks/proprietary-gfsk/`.
