# ventd (the demo target, with planted defects) and three planted surface
# violations that tools/surface_check.py must reject. Build inside the qnx-dev
# container:
#   source ~/qnx800/qnxsdp-env.sh && make -C ventd
# Output goes to build-qnx/ventd/ (gitignored, never committed).

OUT    := ../build-qnx/ventd
CC     := qcc -Vgcc_ntox86_64
CFLAGS := -std=c11 -D_QNX_SOURCE -O2 -Wall -Wextra -Werror -fPIE
PLANTED := $(OUT)/planted/clockcycles $(OUT)/planted/nanosleep $(OUT)/planted/thread

all: $(OUT)/ventd $(OUT)/ventd-fixed $(PLANTED)

$(OUT) $(OUT)/planted:
	mkdir -p $@

$(OUT)/ventd: ventd.c ../engine/include/ln_breath.h | $(OUT)
	$(CC) $(CFLAGS) -pie -o $@ ventd.c -lm

# The fixed build: the same file with both planted defects compiled out
# (VENTD_FIXED_BUILD). The bench's F key swaps the aged copy to it.
$(OUT)/ventd-fixed: ventd.c ../engine/include/ln_breath.h | $(OUT)
	$(CC) $(CFLAGS) -DVENTD_FIXED_BUILD -pie -o $@ ventd.c -lm

$(OUT)/planted/%: planted/%.c | $(OUT)/planted
	$(CC) $(CFLAGS) -pie -o $@ $<

.PHONY: all
