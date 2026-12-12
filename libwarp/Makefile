# libwarp.so plus one mutant per wrapper, for the coverage register's red
# runs. A mutant leaves out the wrapper and every libwarp wrapper that libc's
# own version of that call reaches (chains.mk, from docs/coverage-chains.json;
# docs/PREREG.md, 2026-12-11 amendment). Build inside the qnx-dev container:
#   source ~/qnx800/qnxsdp-env.sh && make -C libwarp
# Output goes to build-qnx/libwarp/ (gitignored, never committed).

include chains.mk

OUT     := ../build-qnx/libwarp
CC      := qcc -Vgcc_ntox86_64
CFLAGS  := -std=c11 -D_QNX_SOURCE -O2 -Wall -Wextra -Werror -fPIC -fvisibility=hidden
SRCS    := warp_core.c warp_clock.c warp_sleep.c warp_timer.c warp_tt.c warp_wait.c
HDRS    := warp_internal.h ../engine/include/warp_proto.h chains.mk
WRAPPERS := clock_gettime time gettimeofday ClockTime ClockTime_r \
            clock_nanosleep nanosleep sleep usleep delay \
            timer_create timer_settime timer_gettime timer_getoverrun timer_delete \
            TimerTimeout TimerTimeout_r \
            sem_timedwait sem_clockwait sem_timedwait_np sem_timedwait_monotonic \
            mq_timedreceive mq_clockreceive mq_timedreceive_monotonic \
            mq_timedsend mq_clocksend mq_timedsend_monotonic \
            poll ppoll select pselect pthread_cond_timedwait pthread_cond_clockwait
MUTANTS := $(foreach w,$(WRAPPERS),$(OUT)/mutants/libwarp-no-$(w).so)
# Planted failure (tests/guest/planted_p5g.py register): timer_create without
# its MsgRegisterEvent, so warpd's MsgDeliverEvent at the expiry is refused.
PLANTED := $(OUT)/planted/libwarp-no-register.so

all: $(OUT)/libwarp.so $(MUTANTS) $(PLANTED)

$(OUT) $(OUT)/mutants $(OUT)/planted:
	mkdir -p $@

$(OUT)/planted/libwarp-no-register.so: $(SRCS) $(HDRS) | $(OUT)/planted
	$(CC) $(CFLAGS) -DWARP_PLANTED_NO_REGISTER -shared -Wl,-soname,libwarp.so -o $@ $(SRCS)

$(OUT)/libwarp.so: $(SRCS) $(HDRS) | $(OUT)
	$(CC) $(CFLAGS) -shared -Wl,-soname,libwarp.so -o $@ $(SRCS)

# A wrapper with no chain entry would build a mutant that leaves out nothing:
# refuse instead.
$(OUT)/mutants/libwarp-no-%.so: $(SRCS) $(HDRS) | $(OUT)/mutants
	$(if $(CHAIN_$*),,$(error no CHAIN_$* in chains.mk))
	$(CC) $(CFLAGS) -Wno-unused-function -Wno-unused-variable -Wno-unused-parameter \
	  $(foreach o,$(CHAIN_$*),-DWARP_OMIT_$(o)) -shared -Wl,-soname,libwarp.so -o $@ $(SRCS)

.PHONY: all
