# SPDX-License-Identifier: GPL-2.0-only
"""Offline same-card BLE reference study: plans, known-payload fits and controls.

No command in this program opens a radio, HCI socket, device node or sysfs file.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform

import numpy as np

from bt_calibrate import analyze, synthetic_capture
from bt_reference import advertised_commands, advertising, dtm, hci_plan
from sampling_models import ROOT, encode_pair, words_from_bytes

HERE = Path(__file__).resolve().parent


def source_hashes():
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in
            (HERE / 'analyze_bt_reference.py', HERE / 'bt_calibrate.py', HERE / 'bt_reference.py',
             HERE / 'sampling_models.py', ROOT / 'waveform_layout.py')}


def selfcheck():
    d, a, b = dtm(), advertising('A'), advertising('B')
    rng = np.random.default_rng(329018)
    cases = []
    def add(name, raw, reference, should_pass, **truth):
        cases.append((name, raw, reference, should_pass, truth))
    for name, ratio, cfo, sign in [('uniform', .5, 1e6, 1), ('gapped', .125, -1e6, -1),
                                   ('duplicate', 0., 0., 1), ('reversed_pair', -.5, 1e6, -1)]:
        add('dtm_' + name, synthetic_capture(d, ratio=ratio, cfo_hz=cfo, sign=sign), d, True,
            word_rate_generated_hz=10e6, delay_over_stride_generated=ratio,
            cfo_generated_hz=cfo, spectral_sign_generated=sign)
    add('advertisement_fractional_word_rate', synthetic_capture(a, word_rate=10.012e6, ratio=.125,
        cfo_hz=-1e6), a, True, word_rate_generated_hz=10.012e6, delay_over_stride_generated=.125)
    add('word_address_interleave', synthetic_capture(d, ratio=.125, order='strided_2'), d, True,
        inverse_order_expected='contiguous_2')
    bad_crc = a.wire_bits().copy()
    bad_crc[-1] ^= 1
    add('single_bad_crc_bit', synthetic_capture(a, wire_bits_override=bad_crc), a, False)
    add('different_valid_advertisement', synthetic_capture(b), a, False)
    n = np.arange(8192)
    tone = np.exp(2j * np.pi * .1 * n)
    add('unmodulated_tone', encode_pair(65 * tone, 65 * tone), d, False)
    envelope = 20 + 40 * ((n % 6250) < 2080)
    add('packet_length_am_envelope_without_bits', encode_pair(envelope * tone, envelope * tone), d, False)
    add('frozen_words', bytes([48, 56, 48, 56]) * 8192, d, False)
    noise = lambda: 25 * (rng.normal(size=8192) + 1j * rng.normal(size=8192))
    add('white_noise', encode_pair(noise(), noise()), d, False)
    words = words_from_bytes(synthetic_capture(d))
    add('whole_word_shuffle', words[rng.permutation(len(words))].astype(np.int8).tobytes(), d, False)
    add('reverse_all_words', words[::-1].astype(np.int8).tobytes(), d, False)
    controls = []
    for name, raw, reference, expected, truth in cases:
        result = analyze(raw, reference)
        good = [h for h in result['hypotheses'] if h['known_reference_crc_valid_on_both_lanes']]
        if bool(good) != expected:
            raise RuntimeError('Synthetic control failed: ' + name)
        injected = None
        if expected:
            target_order = truth.get('inverse_order_expected', 'memory')
            injected = next((h for h in good if h['word_order'] == target_order and h['pairing'] == '01_23'), None)
            if injected is None:
                raise RuntimeError('Injected address model not recovered: ' + name)
            if 'delay_over_stride_generated' in truth and abs(
                    injected['within_word_delay_over_stride_candidate'] - truth['delay_over_stride_generated']) > .03:
                raise RuntimeError('Injected relative lane timing not recovered: ' + name)
        best = max(result['hypotheses'], key=lambda h: h['first_lane']['score'])
        controls.append({'name': name, 'evidence_kind': 'synthetic_only',
                         'input_sha256': hashlib.sha256(raw).hexdigest(), 'truth': truth,
                         'expected_known_reference_gate': expected,
                         'qualified_hypothesis_count': len(good),
                         'best_first_lane_fit': best, 'injected_model_fit': injected,
                         'multiple_compatible_rate_order_models': result['multiple_compatible_rate_order_models'],
                         'nominal_word_rate_families_hz': result['nominal_word_rate_families_hz'],
                         'qualified_hypotheses': good})
    corpus = []
    for filename in ('locked-capture/runs/1794724624306307477/after.bin',
                     'locked-capture/runs/1794724625027775764/after.bin',
                     'capture-runs/1794683648463241194/capture-buffer-after.bin'):
        path = ROOT / filename
        raw = path.read_bytes()
        result = analyze(raw, d)
        corpus.append({'path': filename, 'sha256': hashlib.sha256(raw).hexdigest(),
                       'evidence_kind': 'earlier_immutable_uncontrolled_recording',
                       'qualified_hypothesis_count': result['qualified_hypothesis_count'],
                       'maximum_first_lane_correlation': max(h['first_lane']['score'] for h in result['hypotheses']),
                       'limit': 'No controlled DTM transmitter was present; a negative fit is not an absence-of-BLE claim.'})
    return {
        'schema': 'rt3290-same-card-bt-reference-study-v1',
        'reproduction_command': 'OPENBLAS_NUM_THREADS=1 tracks/sampling/.venv/bin/python tracks/sampling/analyze_bt_reference.py selfcheck',
        'runtime': {'python': platform.python_version(), 'numpy': np.__version__},
        'source_sha256': source_hashes(),
        'references': {'dtm_prbs9_16': d.manifest(), 'advertisement_A': a.manifest(), 'advertisement_B': b.manifest()},
        'offline_hci_plans': {'dtm_2436': hci_plan(d), 'dtm_2438': hci_plan(d, 18), 'advertisement_A': hci_plan(a)},
        'search': {'word_rate_seeds_hz': [5e6, 10e6, 20e6, 40e6],
                   'refinement': 'around best lane-a seed: +/-1% step .2%, then +/- .2% step .02%',
                   'orders': ['memory', 'contiguous_2', 'strided_2'], 'pairings': ['01_23', '23_01'],
                   'gaussian_model': {'BT': .5, 'modulation_index': .5, 'samples_per_assumed_symbol': 64},
                   'minimum_correlation_for_decode_acceptance': .8,
                   'crc_and_exact_known_pdu_required_on_both_lanes': True,
                   'fractional_delay_method': 'three-point peak interpolation; model-dependent candidate only'},
        'synthetic_controls': controls, 'recorded_corpus_diagnostics': corpus,
        'common_clock_counterexample': [
            {'assumed_common_clock_error_ppm': ppm, 'actual_generated_word_rate_hz': 10e6 * (1 + ppm / 1e6),
             'actual_generated_symbol_rate_hz': 1e6 * (1 + ppm / 1e6),
             'observed_words_per_symbol': 10., 'nominal_rate_derived_with_1m_assumption_hz': 10e6}
            for ppm in (-30, 0, 30)],
        'physical_sample_rate_hz': None, 'physical_layout_verified': False,
        'absolute_clock_calibrated': False, 'same_card_transmission_demonstrated': False,
        'simultaneous_bt_adc_safety_verified': False, 'native_or_hardware_operations_executed': False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='operation', required=True)
    plan = sub.add_parser('plan', help='Print fixed H4 command bytes for review; never send')
    record = sub.add_parser('analyze', help='Fit supplied raw words offline')
    check = sub.add_parser('selfcheck', help='Run reproducible synthetic and recorded-corpus comparisons')
    saved = sub.add_parser('commands', help='Decode supported-command bits from saved H4 event JSON')
    saved.add_argument('input', type=Path)
    check.add_argument('--output', type=Path, default=HERE / 'bt-reference-results.json')
    for command in (plan, record):
        command.add_argument('--kind', choices=('dtm', 'advertising'), default='dtm')
        command.add_argument('--label', choices=('A', 'B'), default='A')
        command.add_argument('--channel', choices=(37, 38, 39), type=int, default=38)
        command.add_argument('--length', type=int, default=16)
        command.add_argument('--payload-type', type=int, choices=(0, 1, 2), default=0)
    plan.add_argument('--rf-channel', choices=(17, 18), type=int, default=17)
    record.add_argument('input', type=Path)
    record.add_argument('--word-sps', default='5,10,20,40')
    record.add_argument('--orders', default='memory,contiguous_2,strided_2')
    record.add_argument('--pairings', default='01_23,23_01')
    record.add_argument('--no-refine', action='store_true', help='Fix supplied word/symbol seeds for held-out content')
    args = parser.parse_args()
    try:
        if args.operation == 'selfcheck':
            if not args.output.resolve().is_relative_to(HERE):
                raise ValueError('Output must stay inside the sampling track')
            result = selfcheck()
            args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + '\n')
            print(json.dumps({'synthetic_controls': len(result['synthetic_controls']),
                              'synthetic_positives': sum(c['expected_known_reference_gate'] for c in result['synthetic_controls']),
                              'recorded_buffers': len(result['recorded_corpus_diagnostics']),
                              'qualified_recorded_hypotheses': sum(c['qualified_hypothesis_count'] for c in result['recorded_corpus_diagnostics'])}, indent=2))
            return
        if args.operation == 'commands':
            raw = args.input.read_bytes()
            print(json.dumps({'evidence_kind': 'offline_decoding_of_saved_HCI_reply',
                              'input_sha256': hashlib.sha256(raw).hexdigest(),
                              'advertised_commands': advertised_commands(json.loads(raw)['events']),
                              'successful_transmit_command_observed': False}, indent=2))
            return
        reference = dtm(args.length, args.payload_type) if args.kind == 'dtm' else advertising(args.label, args.channel)
        if args.operation == 'plan':
            result = {'reference': reference.manifest(), 'hci_plan': hci_plan(reference, args.rf_channel),
                      'simultaneous_bt_adc_gate': 'NOT READY: reviewed combined lifecycle and source-off-before-rebind hook required; see BT_REFERENCE.md.'}
        else:
            raw = args.input.read_bytes()
            result = analyze(raw, reference, seeds=tuple(map(float, args.word_sps.split(','))),
                             orders=tuple(args.orders.split(',')), pairings=tuple(args.pairings.split(',')),
                             refine=not args.no_refine)
            result.update(input_sha256=hashlib.sha256(raw).hexdigest(), source_sha256=source_hashes(),
                          evidence_kind='offline_fit_of_caller_supplied_bytes_not_new_live_RF')
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
