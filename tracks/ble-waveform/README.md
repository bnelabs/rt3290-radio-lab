# BLE from Wi-Fi-side waveforms

This first pass implements a bounded offline legacy LE 1M advertisement
validator and synthetic GFSK receiver. It matches Bluetooth SIG published
vectors. The three preserved nominal 2402/2426/2480 MHz buffers yielded no
accepted frames under the tested assumptions. **RT3290 BLE reception is not
established.** No hardware state was changed.

- [Report and reproduction commands](REPORT.md): sources, exact byte/bit
  conventions, synthetic results, corpus limits and validation.
- [Machine-readable results](results/first-pass.json): input/tool hashes,
  parameters, individual hypotheses and controls.
- [Independent published vectors](known-vectors.json) and [primary sources](references.json).
- [ble.py](ble.py): standard-library framing, whitening, length and CRC.
- [gfsk.py](gfsk.py): NumPy synthetic model and bounded offline demodulation.
- [receive.py](receive.py): CLI for supplied on-air bits or candidate `.npy` I/Q.
- [analyze.py](analyze.py) and [focused tests](tests/test_ble.py).
- [Coordinator experiment/recovery procedure](COORDINATED_EXPERIMENT.md): future
  live evidence gate, not executed by this independent stream.

The track covers beacon and owned sensor advertisement research. Its validator
returns raw AdvData bytes and does not interpret sensor semantics or authenticate
advertisers. Work follows [the shared stream rules](../../research/STREAM_RULES.md)
on branch `research/stream-ble-waveform`, targeting `research/capability-streams`.
