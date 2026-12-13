/* mqtt_uptime.c: OUR GLUE around coreMQTT, which is upstream source, unmodified
 * (realprog/coremqtt/upstream-v2.2.0 and upstream-v2.3.0, pinned in
 * realprog/coremqtt/pins.json). This file is the only code of ours in the
 * program. It is built twice, once against each release.
 *
 * The documented bug (coreMQTT issue #286, fixed by pull request #288,
 * commit e40e9a3, first released in v2.3.0): sendBuffer() in v2.2.0 sets
 * `timeoutMs = getTime() + MQTT_SEND_TIMEOUT_MS` (20,000 ms) and gives up when
 * `getTime() >= timeoutMs`. getTime() is a 32-bit millisecond count, so a
 * send that starts in the last 20 s before the count wraps at 2^32 ms
 * (49.710 days of uptime) gets a timeout that has already wrapped to a small
 * number: after the first partial write the check is true at once, and the
 * packet is never finished. v2.3.0 compares elapsed time instead.
 *
 * What this glue provides, and nothing else:
 * - getTime(): milliseconds since this program started, from CLOCK_MONOTONIC,
 *   kept in 32 bits like a device's tick counter (it wraps at 2^32 ms);
 * - a transport whose send() takes at most one byte per call, the way a TCP
 *   socket with a full send buffer takes a partial write (the bug needs a
 *   partial write), and whose recv() hands back what the broker queued;
 * - a broker in the same process, so no network is involved: it answers
 *   CONNECT with CONNACK and PINGREQ with PINGRESP, and counts the PINGREQs
 *   it receives whole;
 * - the client loop: connect with a 10 s keep-alive, then call
 *   MQTT_ProcessLoop() once per second of uptime (clock_nanosleep to an
 *   absolute deadline). coreMQTT itself decides when to send each PINGREQ.
 *
 * Under Long Night the program's clock reads and sleeps run on virtual time
 * (libwarp.so), so the 49.7 days of uptime are virtual days.
 *
 * Events, one line each on standard output (under warp-run --events they go
 * to /dev/warp, and warpd stamps each with virtual time):
 *   connected {"coremqtt":"v2.2.0","keep_alive_s":10,"send_bytes_per_call":1}
 *   uptime    {"day":D,"pings":N}             once per day of uptime
 *   fail      {"reason":...,"status":...,"get_time_ms":T,"pings":N}
 *   horizon   {"days":D,"pings":N}
 * Exit status: 3 when MQTT_ProcessLoop() reports an error (a failure was
 * detected), 0 when the horizon is reached, 1 on a setup error.
 *
 * Usage: mqtt-uptime-<version> [--days N]   (default 100)
 *
 * Test program only. Development and test tool, prototype, not for
 * real-world use.
 */
#include <errno.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "core_mqtt.h"

#ifndef COREMQTT_VERSION
#error "build with -DCOREMQTT_VERSION=\"vX.Y.Z\""
#endif

#define NS 1000000000ULL
#define MS 1000000ULL
#define DAY_NS (86400ULL * NS)
#define KEEP_ALIVE_S 10U
#define SEND_BYTES_PER_CALL 1

/* --- events ---------------------------------------------------------------- */

__attribute__((format(printf, 2, 3))) static void emit(const char *kind, const char *fmt, ...)
{
    char detail[200], line[240];
    va_list ap;
    va_start(ap, fmt);
    int d = vsnprintf(detail, sizeof detail, fmt, ap);
    va_end(ap);
    int n = snprintf(line, sizeof line, "%s %s\n", kind, detail);
    if (d <= 0 || (size_t)d >= sizeof detail || n <= 0 || (size_t)n >= sizeof line ||
        write(STDOUT_FILENO, line, (size_t)n) != n)
        _exit(1);
}

/* --- clock ------------------------------------------------------------------ */

static uint64_t start_ns;

static uint64_t mono_ns(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) _exit(1);
    return (uint64_t)ts.tv_sec * NS + (uint64_t)ts.tv_nsec;
}

/* coreMQTT's MQTTGetCurrentTimeFunc_t: 32-bit milliseconds of uptime. */
static uint32_t get_time_ms(void)
{
    return (uint32_t)((mono_ns() - start_ns) / MS);
}

/* --- broker and transport ------------------------------------------------------- */

struct NetworkContext {
    uint8_t in[64];     /* bytes of the packet the broker is reading */
    size_t have;        /* bytes of it so far */
    uint8_t out[64];    /* bytes queued for the client */
    size_t out_len;
    unsigned long pings;
    int broken;         /* the broker saw a stream it cannot parse */
};

static void queue(struct NetworkContext *c, const uint8_t *bytes, size_t n)
{
    if (c->out_len + n > sizeof c->out) {
        c->broken = 1;
        return;
    }
    memcpy(&c->out[c->out_len], bytes, n);
    c->out_len += n;
}

/* One byte from the client. A packet is whole when its fixed header and its
 * remaining length have arrived (MQTT 3.1.1, section 2.2). */
static void broker_byte(struct NetworkContext *c, uint8_t b)
{
    if (c->broken) return;
    if (c->have >= sizeof c->in) {
        c->broken = 1;
        return;
    }
    c->in[c->have++] = b;
    size_t len = 0, i = 1;
    unsigned shift = 0;
    for (;; i++) {
        if (i >= c->have) return; /* remaining length not complete yet */
        if (i > 4) {
            c->broken = 1;
            return;
        }
        len |= (size_t)(c->in[i] & 0x7f) << shift;
        shift += 7;
        if ((c->in[i] & 0x80) == 0) break;
    }
    if (c->have < i + 1 + len) return; /* body not complete yet */
    static const uint8_t connack[] = {0x20, 0x02, 0x00, 0x00};
    static const uint8_t pingresp[] = {0xd0, 0x00};
    switch (c->in[0] >> 4) {
    case 1: queue(c, connack, sizeof connack); break;          /* CONNECT */
    case 12: c->pings++; queue(c, pingresp, sizeof pingresp); break; /* PINGREQ */
    case 14: break;                                            /* DISCONNECT */
    default: c->broken = 1; break;
    }
    c->have = 0;
}

static int32_t transport_send(NetworkContext_t *c, const void *buf, size_t n)
{
    if (c->broken) return -1;
    size_t take = n < SEND_BYTES_PER_CALL ? n : SEND_BYTES_PER_CALL;
    for (size_t i = 0; i < take; i++) broker_byte(c, ((const uint8_t *)buf)[i]);
    return (int32_t)take;
}

static int32_t transport_recv(NetworkContext_t *c, void *buf, size_t n)
{
    if (c->broken) return -1;
    size_t give = n < c->out_len ? n : c->out_len;
    memcpy(buf, c->out, give);
    memmove(c->out, &c->out[give], c->out_len - give);
    c->out_len -= give;
    return (int32_t)give;
}

static void on_event(MQTTContext_t *ctx, MQTTPacketInfo_t *packet, MQTTDeserializedInfo_t *info)
{
    (void)ctx;
    (void)packet;
    (void)info;
}

/* --- the client ---------------------------------------------------------------- */

int main(int argc, char **argv)
{
    unsigned long days = 100;
    if (argc == 3 && strcmp(argv[1], "--days") == 0) {
        char *end;
        days = strtoul(argv[2], &end, 10);
        if (*end != '\0' || days == 0) return 1;
    } else if (argc != 1) {
        fprintf(stderr, "usage: %s [--days N]\n", argv[0]);
        return 1;
    }
    start_ns = mono_ns();

    static struct NetworkContext net;
    static uint8_t buffer[256];
    TransportInterface_t transport;
    memset(&transport, 0, sizeof transport);
    transport.pNetworkContext = &net;
    transport.send = transport_send;
    transport.recv = transport_recv;
    MQTTFixedBuffer_t fixed = {.pBuffer = buffer, .size = sizeof buffer};
    static MQTTContext_t ctx;
    if (MQTT_Init(&ctx, &transport, get_time_ms, on_event, &fixed) != MQTTSuccess) return 1;

    MQTTConnectInfo_t info;
    memset(&info, 0, sizeof info);
    info.cleanSession = true;
    info.pClientIdentifier = "long-night";
    info.clientIdentifierLength = (uint16_t)strlen(info.pClientIdentifier);
    info.keepAliveSeconds = KEEP_ALIVE_S;
    bool present = false;
    MQTTStatus_t st = MQTT_Connect(&ctx, &info, NULL, 1000U, &present);
    if (st != MQTTSuccess) {
        fprintf(stderr, "mqtt_uptime: connect failed: %s\n", MQTT_Status_strerror(st));
        return 1;
    }
    emit("connected", "{\"coremqtt\":\"%s\",\"keep_alive_s\":%u,\"send_bytes_per_call\":%d}", COREMQTT_VERSION,
         KEEP_ALIVE_S, SEND_BYTES_PER_CALL);

    uint64_t next = start_ns;
    unsigned long day = 0;
    for (;;) {
        next += NS;
        struct timespec at = {.tv_sec = (time_t)(next / NS), .tv_nsec = (long)(next % NS)};
        int r;
        while ((r = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &at, NULL)) == EINTR) {
        }
        if (r != 0) return 1;
        st = MQTT_ProcessLoop(&ctx);
        uint64_t up = mono_ns() - start_ns;
        if (st != MQTTSuccess && st != MQTTNeedMoreBytes) {
            emit("fail", "{\"get_time_ms\":%u,\"pings\":%lu,\"reason\":\"MQTT_ProcessLoop failed\",\"status\":\"%s\"}",
                 get_time_ms(), net.pings, MQTT_Status_strerror(st));
            return 3;
        }
        if (up / DAY_NS > day) {
            day = (unsigned long)(up / DAY_NS);
            emit("uptime", "{\"day\":%lu,\"pings\":%lu}", day, net.pings);
        }
        if (day >= days) {
            emit("horizon", "{\"days\":%lu,\"pings\":%lu}", days, net.pings);
            return 0;
        }
    }
}
