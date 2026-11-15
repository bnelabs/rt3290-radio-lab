/* SPDX-License-Identifier: GPL-2.0-only
 * Inert ABI layout probe. Field types match Linux 6.8 sockaddr_l2/hci definitions.
 * It contains no socket calls or Bluetooth/device operations.
 */
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
struct l2_layout { uint16_t family, psm; uint8_t address[6]; uint16_t cid; uint8_t kind; };
struct hci_layout { uint16_t family, device, channel; };
int main(void) {
    printf("{\"sockaddr_l2_size\":%zu,\"address_offset\":%zu,\"cid_offset\":%zu,\"address_type_offset\":%zu,\"sockaddr_hci_size\":%zu}\n",
        sizeof(struct l2_layout), offsetof(struct l2_layout,address), offsetof(struct l2_layout,cid),
        offsetof(struct l2_layout,kind), sizeof(struct hci_layout));
    return 0;
}
