/* SPDX-License-Identifier: GPL-2.0-only */
/* Shared by the real kernel helper and offline fault-injection harness.
 * Caller serializes lifetime and holds the .0 device lock. No PHY, RF, PBF,
 * DMA-enable, IRQ-enable, driver-resume or reset operation exists here.
 */
#ifndef RT3290_DEFERRED_TRIGGER_H
#define RT3290_DEFERRED_TRIGGER_H
#define LAB_BYTES 32768
#define LAB_MAC 0x1004
#define LAB_DMA 0x0208
#define LAB_IRQ 0x0204
#define LAB_CAP 0x0440
#define LAB_RX 8U
#define LAB_TX 4U
#define LAB_CAPTURE (1U << 30)
#define LAB_TRIGGER (1U << 29)

enum lab_state { LAB_NEW, LAB_PREPARING, LAB_READY, LAB_RUNNING, LAB_DONE, LAB_FAILED };
struct lab_guard {
	unsigned int dma, irq, mac, cap, reason, observed;
};
struct lab_trigger {
	enum lab_state state;
	unsigned int mac, cap, attempts, completed, stop_verified;
	int error;
	struct lab_guard guard;
};
struct lab_io {
	void *opaque;
	unsigned int (*read)(void *, unsigned int);
	void (*write)(void *, unsigned int, unsigned int);
	int (*poll_stopped)(void *, unsigned int *);
	void (*delay20)(void *);
	void (*copy_after)(void *);
};

static void lab_sample_guard(struct lab_guard *g, const struct lab_io *io)
{
	/* Read ALL controls, even if the first is unsafe. No short-circuit loss. */
	g->dma = io->read(io->opaque, LAB_DMA);
	g->irq = io->read(io->opaque, LAB_IRQ);
	g->mac = io->read(io->opaque, LAB_MAC);
	g->cap = io->read(io->opaque, LAB_CAP);
	g->reason = ((g->dma & 5U) ? 1U : 0U) | ((g->dma & 10U) ? 2U : 0U) |
		    (g->irq ? 4U : 0U) | ((g->mac & (LAB_RX | LAB_TX)) ? 8U : 0U);
	g->observed = 1;
}

static void lab_quiesce_mac_idle(const struct lab_io *io)
{
	/* Preparation ONLY, while BT is absent. Never used by trigger/cleanup. */
	io->write(io->opaque, LAB_MAC, io->read(io->opaque, LAB_MAC) & ~0x0cU);
}

static int lab_trigger_once(struct lab_trigger *s, const struct lab_io *io)
{
	unsigned int value;
	int ret;
	if (s->state != LAB_READY || s->attempts)
		return -EALREADY;
	/* Consume before validation or writes. Failure never permits a retry. */
	s->attempts++;
	s->state = LAB_RUNNING;
	s->completed = s->stop_verified = 0;
	lab_sample_guard(&s->guard, io);
	if (s->guard.reason) {
		ret = -EBUSY;
		goto failed_without_enable;
	}
	io->write(io->opaque, LAB_MAC, (s->mac & ~0x0cU) | LAB_RX);
	io->write(io->opaque, LAB_CAP, (s->cap & 0x1fff0000U) | LAB_CAPTURE);
	io->delay20(io->opaque);
	io->write(io->opaque, LAB_CAP,
		  (s->cap & 0x1fff0000U) | LAB_CAPTURE | LAB_TRIGGER);
	ret = io->poll_stopped(io->opaque, &value);
	s->completed = !ret;
	/* End RX and request capture stop on success AND timeout. No restore. */
	io->write(io->opaque, LAB_MAC, s->mac & ~0x0cU);
	io->write(io->opaque, LAB_CAP, s->cap & 0x9fff0000U);
	if (io->poll_stopped(io->opaque, &value)) {
		ret = -EIO;
	} else {
		s->stop_verified = 1;
		io->copy_after(io->opaque);
	}
	/* Preserve disabled state, never restore original DMA or IRQ values. */
	io->write(io->opaque, LAB_DMA, io->read(io->opaque, LAB_DMA) & ~5U);
	io->write(io->opaque, LAB_IRQ, 0);
failed_without_enable:
	s->error = ret;
	s->state = ret ? LAB_FAILED : LAB_DONE;
	return ret;
}
#endif
