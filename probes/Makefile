# Day-one probes (P1 to P10), and P11, added before the multi-process counted runs.
# Build inside the qnx-dev container:
#   source ~/qnx800/qnxsdp-env.sh && make -C probes
# Binaries go to build-qnx/probes/ (gitignored).
# P1 used guest shell checks such as uname -a and reads of the image files.
# P2 compared probe imports with guest library exports. See docs/ASSUMPTIONS.md
# for the checks, including the tools/symdiff.py cross-check for p3_calls.
# P7 uses the runmask thread in p4_subject. P8 uses run_p8.sh on the guest.

OUT    := ../build-qnx/probes
CC     := qcc -Vgcc_ntox86_64
CXX    := q++ -Vgcc_ntox86_64_cxx
CFLAGS := -std=gnu11 -D_QNX_SOURCE -O2 -Wall -Wextra -fPIE
CXXFLAGS := -std=c++20 -D_QNX_SOURCE -O2 -Wall -Wextra -fPIE

BINS := $(OUT)/p3_calls $(OUT)/libp3count.so $(OUT)/p4_subject $(OUT)/p4_inspect \
        $(OUT)/p5_event $(OUT)/p6_resmgr $(OUT)/p8_victim $(OUT)/p9_pingpong \
        $(OUT)/p10_slog $(OUT)/p10_shm $(OUT)/p11_hold

all: $(BINS)

$(OUT):
	mkdir -p $(OUT)

$(OUT)/p3_calls: p3_calls.cpp | $(OUT)
	$(CXX) $(CXXFLAGS) -pie -o $@ $<

$(OUT)/libp3count.so: p3_count.c | $(OUT)
	$(CC) -std=gnu11 -D_QNX_SOURCE -O2 -Wall -Wextra -fPIC -shared -o $@ $<

$(OUT)/p4_subject: p4_subject.c | $(OUT)
	$(CC) $(CFLAGS) -pie -o $@ $<

$(OUT)/p4_inspect: p4_inspect.c | $(OUT)
	$(CC) $(CFLAGS) -pie -o $@ $<

$(OUT)/p5_event: p5_event.c | $(OUT)
	$(CC) $(CFLAGS) -pie -o $@ $<

$(OUT)/p6_resmgr: p6_resmgr.c | $(OUT)
	$(CC) $(CFLAGS) -pie -o $@ $<

$(OUT)/p8_victim: p8_victim.c | $(OUT)
	$(CC) $(CFLAGS) -pie -o $@ $<

$(OUT)/p9_pingpong: p9_pingpong.c | $(OUT)
	$(CC) $(CFLAGS) -pie -o $@ $<

$(OUT)/p10_slog: p10_slog.c | $(OUT)
	$(CC) $(CFLAGS) -pie -o $@ $< -lslog2

$(OUT)/p10_shm: p10_shm.c | $(OUT)
	$(CC) $(CFLAGS) -pie -o $@ $<

clean:
	@echo "remove $(OUT) by hand"

.PHONY: all clean

$(OUT)/p11_hold: p11_hold.c | $(OUT)
	$(CC) $(CFLAGS) -pie -o $@ $<
