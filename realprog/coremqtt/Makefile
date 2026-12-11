# The real-program check: our glue (glue/mqtt_uptime.c) around coreMQTT,
# unmodified upstream source pinned in pins.json, built once against v2.2.0
# (before the fix for issue #286) and once against v2.3.0 (after it). The
# upstream files are compiled exactly as committed; only the glue is ours.
# Build inside the qnx-dev container:
#   source ~/qnx800/qnxsdp-env.sh && make -C realprog/coremqtt
# Output goes to build-qnx/realprog/ (gitignored, never committed).

OUT      := ../../build-qnx/realprog
CC       := qcc -Vgcc_ntox86_64
# Upstream code is compiled with its own default configuration
# (core_mqtt_config_defaults.h) and without -Werror: its warnings are not ours to fix.
CFLAGS   := -std=gnu11 -D_QNX_SOURCE -O2 -Wall -fPIE -DMQTT_DO_NOT_USE_CUSTOM_CONFIG
GLUEFLAGS := -Wextra -Werror
VERSIONS := v2.2.0 v2.3.0

all: $(foreach v,$(VERSIONS),$(OUT)/mqtt-uptime-$(v))

$(OUT):
	mkdir -p $@

# One program per pinned release: the glue plus that release's three sources.
define PROGRAM
$(OUT)/mqtt-uptime-$(1): glue/mqtt_uptime.c $(wildcard upstream-$(1)/source/*.c upstream-$(1)/source/include/*.h upstream-$(1)/source/interface/*.h) | $(OUT)
	$(CC) $(CFLAGS) -Iupstream-$(1)/source/include -Iupstream-$(1)/source/interface \
	  -c -o $(OUT)/glue-$(1).o $(GLUEFLAGS) -DCOREMQTT_VERSION='"$(1)"' glue/mqtt_uptime.c
	$(CC) $(CFLAGS) -Iupstream-$(1)/source/include -Iupstream-$(1)/source/interface -pie -o $$@ \
	  $(OUT)/glue-$(1).o upstream-$(1)/source/core_mqtt.c upstream-$(1)/source/core_mqtt_serializer.c \
	  upstream-$(1)/source/core_mqtt_state.c
endef
$(foreach v,$(VERSIONS),$(eval $(call PROGRAM,$(v))))

.PHONY: all
