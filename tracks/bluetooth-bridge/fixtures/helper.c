/* SPDX-License-Identifier: GPL-2.0-only */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
int fixture_fault;
extern int fixture_event(void *adapter);
extern void fixture_soft(void *adapter);
int main(void) {
    unsigned char *adapter = malloc(0x2ecc0);
    if (!adapter) return 2;
    memset(adapter, 0, 0x2ecc0);
    *(int *)(adapter + 0x2ecb8) = atoi(getenv("RTBT_FIXTURE_FD"));
    fixture_fault = atoi(getenv("RTBT_FIXTURE_FAULT"));
    int repeats = atoi(getenv("RTBT_FIXTURE_REPEATS"));
    for (int i = 0; i < repeats; ++i)
        if (fixture_event(adapter)) return 3;
    if (getenv("RTBT_FIXTURE_SOFT")) {
        fixture_soft(adapter);
        if (*(uint64_t *)(adapter + 0x20) != 0x32900015 || adapter[0x2ec6d] != 1) return 5;
    }
    if (getenv("LD_PRELOAD")) return 4; /* The shim must remain process-local. */
    free(adapter);
    return 0;
}
