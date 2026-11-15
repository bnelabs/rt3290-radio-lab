# SPDX-License-Identifier: GPL-2.0-only
"""Synthetic data-flow checks for pinned RTBT LE power/calibration initialization.

No helper, hardware, device, EEPROM or firmware operations. Values model bytes
and branch choices, never RF output power, successful register access or fixes.
"""
CLASS1_DEFAULT = bytes.fromhex('040c1c2c3c')
CLASS2_DEFAULT = bytes.fromhex('040c1c2c')


def power_tables(eeprom_version, *, word_a4=0xffff, word_d0=0xffff,
                 word_d2=0xffff, word_9c=0xffff):
    """Mirror RF_Initialise_3290 EEPROM branches using explicit synthetic words."""
    values = (word_a4, word_d0, word_d2, word_9c)
    if not isinstance(eeprom_version, int) or not 0 <= eeprom_version <= 255:
        raise ValueError('version must be one byte')
    if any(not isinstance(w, int) or not 0 <= w <= 65535 for w in values):
        raise ValueError('EEPROM inputs must be 16-bit words')
    class1, class2 = bytearray(CLASS1_DEFAULT), bytearray(CLASS2_DEFAULT)
    if eeprom_version == 0:
        selected_class, low_bits = (1, 0) if word_d0 == 0xffff else ((word_d0 & 255) >> 4, word_d0 & 15)
        table = class1 if selected_class == 1 else class2 if selected_class == 2 else None
        if table is not None:
            for i, value in enumerate(table):
                table[i] = (value & 0xf8) | low_bits
    else:
        selected_class = 1 if word_a4 == 0xffff else (word_a4 >> 12)
        for word, offset, count in ((word_d0, 0, 2), (word_d2, 2, 2), (word_9c, 4, 1)):
            if word != 0xffff:
                class1[offset:offset + count] = word.to_bytes(2, 'little')[:count]
    actual_class = 2 if selected_class == 2 else 1
    selected = bytes(class2 if actual_class == 2 else class1)
    return {'kind': 'synthetic-EEPROM-branch-model-not-live-state', 'eeprom_version_assumed': eeprom_version,
            'requested_class_from_words': selected_class, 'selected_class': actual_class,
            'class1_hex': class1.hex(), 'class2_hex': class2.hex(), 'selected_table_hex': selected.hex(),
            'index3_code_raw': selected[3], 'physical_power_dbm': None}


def calibration_reference(word_cc):
    if not isinstance(word_cc, int) or not 0 <= word_cc <= 65535:
        raise ValueError('reference must be a 16-bit word')
    return word_cc if 0xaff < word_cc <= 0xe00 else 0xcec


def advertising_start_clock(clock):
    if not isinstance(clock, int) or not 0 <= clock <= 0xffffffff:
        raise ValueError('clock must fit 32 bits')
    return ((clock + 4) & 0xffffffff) & 0xffffffc


def physical_power_location(physical_index):
    if not isinstance(physical_index, int) or not 0 <= physical_index < 16:
        raise ValueError('physical link index must be 0..15')
    return 0xe400 + 64 * physical_index + 0x24


def synthetic_cases():
    return {
        'all_blank_new_format': power_tables(1),
        'all_blank_old_format': power_tables(0),
        'zero_words_new_format': power_tables(1, word_a4=0, word_d0=0, word_d2=0, word_9c=0),
        'class1_explicit_new_format': power_tables(1, word_a4=0x1000, word_d0=0x1204,
                                                  word_d2=0x3423, word_9c=0x45),
        'class2_old_format_low_bits6': power_tables(0, word_d0=0x26),
        'class2_new_format': power_tables(1, word_a4=0x2000, word_d0=0x1204,
                                         word_d2=0x3423, word_9c=0x45),
    }
