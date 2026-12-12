# warpd, warp-run, warpctl, the watchdog lnwatch, the bridge lnbridge and the boot check longnight. Build inside the qnx-dev container (python3 -I engine/build.py
# does the copy in, the build and the copy out):
#   source ~/qnx800/qnxsdp-env.sh && make -C engine
# Binaries go to build-qnx/engine/ (gitignored, never committed).

OUT      := ../build-qnx/engine
CC       := qcc -Vgcc_ntox86_64
CXX      := q++ -Vgcc_ntox86_64_cxx
CFLAGS   := -std=c11 -D_QNX_SOURCE -O2 -Wall -Wextra -Werror -fPIE
CXXFLAGS := -std=c++20 -D_QNX_SOURCE -O2 -Wall -Wextra -Werror -fPIE

all: $(OUT)/warpd $(OUT)/warp-run $(OUT)/warpctl $(OUT)/lnwatch $(OUT)/lnbridge $(OUT)/longnight \
     $(OUT)/planted/warpd-latest-first

$(OUT):
	mkdir -p $(OUT)

$(OUT)/planted:
	mkdir -p $@

# Planted failure (tests/guest/planted_p5g.py misorder): a warpd that releases
# the latest deadline first. Never the warpd any bench or counted run uses.
$(OUT)/planted/warpd-latest-first: warpd/main.cpp warpd/evlog.hpp warpd/sha256.hpp include/warp_proto.h \
                                    include/ln_slog.h | $(OUT)/planted
	$(CXX) $(CXXFLAGS) -DWARP_PLANTED_LATEST_FIRST -pie -o $@ warpd/main.cpp -lslog2

$(OUT)/warpctl: warpctl/warpctl.c include/warp_proto.h | $(OUT)
	$(CC) $(CFLAGS) -pie -o $@ warpctl/warpctl.c

$(OUT)/warpd: warpd/main.cpp warpd/evlog.hpp warpd/sha256.hpp include/warp_proto.h include/ln_slog.h | $(OUT)
	$(CXX) $(CXXFLAGS) -pie -o $@ warpd/main.cpp -lslog2

$(OUT)/warp-run: warp-run/warp-run.c include/warp_proto.h | $(OUT)
	$(CC) $(CFLAGS) -pie -o $@ warp-run/warp-run.c

$(OUT)/lnwatch: lnwatch/main.cpp include/ln_breath.h include/ln_slog.h | $(OUT)
	$(CXX) $(CXXFLAGS) -pie -o $@ lnwatch/main.cpp -lslog2

$(OUT)/longnight: longnight/main.cpp include/warp_proto.h warpd/sha256.hpp | $(OUT)
	$(CXX) $(CXXFLAGS) -pie -o $@ longnight/main.cpp

$(OUT)/lnbridge: lnbridge/main.cpp include/ln_breath.h warpd/sha256.hpp | $(OUT)
	$(CXX) $(CXXFLAGS) -pie -o $@ lnbridge/main.cpp -lsocket

.PHONY: all
