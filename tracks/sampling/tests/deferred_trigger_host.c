/* SPDX-License-Identifier: GPL-2.0-only */
/* Executes the EXACT header used by trigger_store, with fake MMIO only. */
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include "deferred_trigger.h"
struct fake {
	unsigned int dma, irq, mac, cap, writes, copies, polls, delay;
	unsigned int regs[16], vals[16];
	unsigned int reads[4];
	int capture_timeout, stop_timeout;
};
static unsigned int rd(void *opaque, unsigned int reg)
{
	struct fake *f = opaque;
	switch (reg) {
	case LAB_DMA: f->reads[0]++; return f->dma;
	case LAB_IRQ: f->reads[1]++; return f->irq;
	case LAB_MAC: f->reads[2]++; return f->mac;
	case LAB_CAP: f->reads[3]++; return f->cap;
	default: assert(0); return 0;
	}
}
static void wr(void *opaque, unsigned int reg, unsigned int val)
{
	struct fake *f = opaque;
	assert(f->writes < 16);
	f->regs[f->writes] = reg; f->vals[f->writes++] = val;
	switch (reg) {
	case LAB_DMA: assert(!(val & 5)); f->dma = val; break;
	case LAB_IRQ: assert(!val); f->irq = val; break;
	case LAB_MAC: assert(!(val & LAB_TX)); f->mac = val; break;
	case LAB_CAP: f->cap = val; break;
	default: assert(0); /* No PHY/RF/PBF/clock/reset/restore write permitted. */
	}
}
static int poll(void *opaque, unsigned int *value)
{
	struct fake *f = opaque;
	int fail = f->polls++ == 0 ? f->capture_timeout : f->stop_timeout;
	*value = fail ? LAB_CAPTURE : 0;
	return fail ? -ETIMEDOUT : 0;
}
static void delay(void *opaque) { ((struct fake *)opaque)->delay++; }
static void copy(void *opaque) { ((struct fake *)opaque)->copies++; }
static void trial(int capture_timeout, int stop_timeout)
{
	struct fake f = { .capture_timeout = capture_timeout, .stop_timeout = stop_timeout };
	struct lab_io io = { &f, rd, wr, poll, delay, copy };
	struct lab_trigger s = { .state = LAB_READY, .mac = 0x0c, .cap = 0 };
	int expected = stop_timeout ? -EIO : capture_timeout ? -ETIMEDOUT : 0;
	assert(lab_trigger_once(&s, &io) == expected);
	assert(s.state == (expected ? LAB_FAILED : LAB_DONE));
	assert(s.attempts == 1 && s.completed == !capture_timeout);
	assert(s.stop_verified == !stop_timeout);
	assert(f.copies == !stop_timeout && f.delay == 1 && f.polls == 2);
	assert(f.regs[0] == LAB_MAC && f.vals[0] == LAB_RX);
	assert(f.regs[1] == LAB_CAP && f.vals[1] == LAB_CAPTURE);
	assert(f.regs[2] == LAB_CAP && f.vals[2] == (LAB_CAPTURE | LAB_TRIGGER));
	assert(f.mac == 0 && f.dma == 0 && f.irq == 0);
	unsigned int writes = f.writes;
	assert(lab_trigger_once(&s, &io) == -EALREADY);
	assert(f.writes == writes && s.attempts == 1);
}
int main(void)
{
	for (int capture = 0; capture < 2; capture++)
		for (int stop = 0; stop < 2; stop++)
			trial(capture, stop);
	for (int bad = 0; bad < 4; bad++) {
		struct fake f = { .dma = bad == 0 ? 5 : bad == 3 ? 10 : 0,
			.irq = bad == 1, .mac = bad == 2 ? LAB_TX : 0 };
		struct lab_io io = { &f, rd, wr, poll, delay, copy };
		struct lab_trigger s = { .state = LAB_READY };
		assert(lab_trigger_once(&s, &io) == -EBUSY);
		assert(s.state == LAB_FAILED && s.attempts == 1 && !f.writes && !f.copies);
		assert(s.guard.observed && s.guard.dma == f.dma && s.guard.irq == f.irq &&
		       s.guard.mac == f.mac && s.guard.cap == f.cap);
		for (int i = 0; i < 4; i++) assert(f.reads[i] == 1);
		assert(lab_trigger_once(&s, &io) == -EALREADY);
	}
	for (int state = LAB_NEW; state <= LAB_FAILED; state++) {
		if (state == LAB_READY) continue;
		struct fake f = {0};
		struct lab_io io = { &f, rd, wr, poll, delay, copy };
		struct lab_trigger s = { .state = state };
		assert(lab_trigger_once(&s, &io) == -EALREADY);
		assert(!f.writes && !s.attempts);
	}
	{
		struct fake f = { .mac = 0xa500000c };
		struct lab_io io = { &f, rd, wr, poll, delay, copy };
		struct lab_guard post_wake = {0}, prepared = {0};
		lab_sample_guard(&post_wake, &io);
		assert(post_wake.mac == 0xa500000c && post_wake.reason == 8);
		lab_quiesce_mac_idle(&io);
		lab_sample_guard(&prepared, &io);
		assert(prepared.mac == 0xa5000000 && prepared.reason == 0 && f.writes == 1);
		/* Model later re-enable AFTER preparation. Trigger MUST NOT clear it. */
		f.mac |= LAB_RX | LAB_TX;
		struct lab_trigger s = { .state = LAB_READY, .mac = prepared.mac };
		assert(lab_trigger_once(&s, &io) == -EBUSY);
		assert(s.guard.mac == 0xa500000c && s.guard.reason == 8 && f.writes == 1);
	}
	puts("15 actual-C trigger/preparation cases passed: complete diagnostic reads, idle-only RX/TX clear preserving other bits, strict late-state rejection, timeouts, no retry or post-BT busy clearing.");
	return 0;
}
