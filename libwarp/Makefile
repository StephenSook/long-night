# libwarp.so plus one mutant per wrapper (that wrapper compiled out), for the
# coverage register's red runs. Build inside the qnx-dev container:
#   source ~/qnx800/qnxsdp-env.sh && make -C libwarp
# Output goes to build-qnx/libwarp/ (gitignored, never committed).

OUT     := ../build-qnx/libwarp
CC      := qcc -Vgcc_ntox86_64
CFLAGS  := -std=c11 -D_QNX_SOURCE -O2 -Wall -Wextra -Werror -fPIC -fvisibility=hidden
SRCS    := warp_core.c warp_clock.c warp_sleep.c warp_timer.c
HDRS    := warp_internal.h ../engine/include/warp_proto.h
WRAPPERS := clock_gettime time gettimeofday ClockTime ClockTime_r \
            clock_nanosleep nanosleep sleep usleep \
            timer_create timer_settime timer_gettime timer_getoverrun timer_delete
MUTANTS := $(foreach w,$(WRAPPERS),$(OUT)/mutants/libwarp-no-$(w).so)

all: $(OUT)/libwarp.so $(MUTANTS)

$(OUT) $(OUT)/mutants:
	mkdir -p $@

$(OUT)/libwarp.so: $(SRCS) $(HDRS) | $(OUT)
	$(CC) $(CFLAGS) -shared -Wl,-soname,libwarp.so -o $@ $(SRCS)

$(OUT)/mutants/libwarp-no-%.so: $(SRCS) $(HDRS) | $(OUT)/mutants
	$(CC) $(CFLAGS) -Wno-unused-function -Wno-unused-variable -DWARP_OMIT_$* -shared -Wl,-soname,libwarp.so -o $@ $(SRCS)

.PHONY: all
