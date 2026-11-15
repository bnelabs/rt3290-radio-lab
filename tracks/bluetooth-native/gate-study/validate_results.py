#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check the saved experiment matrix independently, using only the Python stdlib."""
import argparse
import hashlib
import json
from pathlib import Path

EXPECTED_HASHES = {
    '3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b',
    'ffb56e6f3950ec0368e4d4bf492cf7f6964c12fe9054d4671b49530c7be7a706',
}


def require(value, message):
    if not value:
        raise ValueError(message)


def validate(result):
    require(not result['native_helper_executed'] and not result['hardware_accessed'] and not result['firmware_executed'], 'Wrong experiment class')
    require({s['sha256'] for s in result['inputs']} == EXPECTED_HASHES, 'Expected both pinned helpers')
    require(result['comparison']['identical_outside_firmware_span'], 'Unexpected helper-code difference')
    require(result['comparison']['differing_byte_count'] == 39797, 'Unexpected firmware byte difference count')
    seen = set()
    for case in result['cases']:
        seed, mode, variant = case['synthetic_seed'], case['mode'], case['variant']
        key = (case['helper_sha256'], mode, variant, seed['le_flag'], seed['asic_word'])
        require(key not in seen, 'Duplicate scenario')
        seen.add(key)
        asic = int(seed['asic_word'], 16)
        enabled = seed['le_flag']
        if mode == 'BthInitializeAdapter':
            require(asic in (0x32900002, 0x32900003, 0x32900010, 0x32900011, 0x3290001d), 'Unexpected modeled ASIC')
            enabled = int((asic & 0xffff) > 0x10)
        if variant == 'original' and mode != 'tables-only':
            enabled = 0
        actual, dispatch = case['initialized'], case['dispatch']
        require(actual['le_flag'] == enabled, 'Wrong LE gate outcome')
        expected_asic = 0x32900003 if mode != 'tables-only' and variant != 'keep-asic-and-le' else asic
        require(int(actual['asic_word'], 16) == expected_asic, 'ASIC word was not preserved as specified')
        require(actual['hci_version'] == actual['lmp_version'] == (6 if enabled else 4), 'Wrong version table')
        features, commands = bytes.fromhex(actual['lmp_features']), bytes.fromhex(actual['supported_commands'])
        require(bool(features[4] & 0x40) == bool(enabled), 'Wrong LMP LE capability bit')
        require(bool(commands[25] & 4) == bool(enabled), 'Wrong LE Read Features bit')
        require((commands[26] & 12) == (12 if enabled else 0), 'Wrong legacy scan command bits')
        require(dispatch['return_status'] == (0 if enabled else 12), 'Wrong dispatcher status')
        if enabled:
            require(len(dispatch['events']) == 1, 'Expected one synthetic data-unit event')
            require(dispatch['events'][0]['return_parameters'] == '00 01 00 00 00 00 00 00 00', 'Wrong LE feature response')
        else:
            require(not dispatch['events'], 'Disabled gate reached the completion handler')
        require(case['on_air_reception'] is None, 'Emulation cannot establish radio reception')
    require(len(seen) == 36, 'Expected 18 distinct scenarios per helper')
    for helper in EXPECTED_HASHES:
        for mode, variant, flag, asic in (
            [('tables-only', 'original', f, 0x3290001d) for f in (0, 1)] +
            [('BT_Initialise', v, f, 0x3290001d) for v in ('original', 'keep-le', 'keep-asic-and-le') for f in (0, 1)] +
            [('BthInitializeAdapter', v, 0, a) for v in ('original', 'keep-asic-and-le') for a in (0x32900002, 0x32900003, 0x32900010, 0x32900011, 0x3290001d)]
        ):
            require((helper, mode, variant, flag, hex(asic)) in seen, 'Missing required matrix cell')
    return {'passed': True, 'cases': len(seen), 'helpers': len(EXPECTED_HASHES),
            'native_helper_executed': False, 'hardware_accessed': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    args = parser.parse_args()
    raw = args.input.read_bytes()
    result = validate(json.loads(raw))
    result['input_sha256'] = hashlib.sha256(raw).hexdigest()
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
