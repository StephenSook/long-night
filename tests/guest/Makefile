# On-target test programs. Build inside the qnx-dev container:
#   source ~/qnx800/qnxsdp-env.sh && make -C tests/guest
# Output goes to build-qnx/tests/ (gitignored, never committed).

OUT    := ../../build-qnx/tests
CC     := qcc -Vgcc_ntox86_64
CFLAGS := -std=c11 -D_QNX_SOURCE -O2 -Wall -Wextra -Werror -fPIE

all: $(OUT)/planted_reserved $(OUT)/planted_uncovered $(OUT)/wraptest $(OUT)/planted_signal $(OUT)/planted_thread $(OUT)/planted_deadtimer \
     $(OUT)/planted_wait $(OUT)/planted_intruder $(OUT)/planted_utf8 $(OUT)/planted_spawn $(OUT)/planted_short_thread \
     $(OUT)/planted_timed_reply $(OUT)/planted_lost $(OUT)/planted_signal_worker \
     $(OUT)/planted_pingpong $(OUT)/diag_close $(OUT)/mp_group $(OUT)/ability_probe

$(OUT):
	mkdir -p $@

$(OUT)/%: %.c | $(OUT)
	$(CC) $(CFLAGS) -pie -o $@ $<

.PHONY: all
