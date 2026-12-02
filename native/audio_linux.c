// PulseAudio and PipeWire's Pulse server. MusicInput owns this nonblocking
// main loop and calls start, read and stop on the same worker thread.
#include <pulse/pulseaudio.h>
#include <pulse/rtclock.h>
#include "audio_levels.h"

enum { SERVER_UNAVAILABLE = 1, MONITOR_UNAVAILABLE, STREAM_LOST, CONNECT_TIMEOUT };
enum { SAMPLE_RATE = 44100 };

static pa_mainloop *loop;
static pa_context *context;
static pa_stream *stream;
static uint32_t monitor;
static size_t consumed;
static pa_usec_t ready_by;
static int error, retrying;
static LevelMeter meter;

static void close_stream(void) {
    if (stream) {
        pa_stream_disconnect(stream);
        pa_stream_unref(stream);
        stream = NULL;
    }
    monitor = PA_INVALID_INDEX;
    consumed = 0;
}

void music_stop(void) {
    close_stream();
    if (context) {
        pa_context_set_state_callback(context, NULL, NULL);
        pa_context_set_subscribe_callback(context, NULL, NULL);
        pa_context_disconnect(context);
        pa_context_unref(context);
        context = NULL;
    }
    if (loop) pa_mainloop_free(loop);
    loop = NULL;
}

static void sink_info(pa_context *c, const pa_sink_info *sink, int eol, void *data) {
    if (eol > 0) return;
    if (!sink || !sink->monitor_source_name || sink->monitor_source == PA_INVALID_INDEX) {
        error = MONITOR_UNAVAILABLE;
        return;
    }
    if (sink->monitor_source == monitor && stream) return;
    close_stream();
    meter_init(&meter, SAMPLE_RATE);
    monitor = sink->monitor_source;
    pa_sample_spec spec = { PA_SAMPLE_FLOAT32NE, SAMPLE_RATE, 1 };
    pa_buffer_attr buffer = { .maxlength = SAMPLE_RATE * sizeof(float) / 2,
                              .tlength = UINT32_MAX, .prebuf = UINT32_MAX, .minreq = UINT32_MAX,
                              .fragsize = SAMPLE_RATE * sizeof(float) / 50 };
    stream = pa_stream_new(c, "Desktop playback", &spec, NULL);
    // An explicit sink monitor and DONT_MOVE also protect against being
    // redirected to the microphone when an output device is unplugged.
    if (!stream || pa_stream_connect_record(stream, sink->monitor_source_name, &buffer,
            PA_STREAM_DONT_MOVE | PA_STREAM_ADJUST_LATENCY | PA_STREAM_DONT_INHIBIT_AUTO_SUSPEND) < 0)
        error = MONITOR_UNAVAILABLE;
    ready_by = pa_rtclock_now() + 4 * PA_USEC_PER_SEC;
}

static void server_info(pa_context *c, const pa_server_info *server, void *data) {
    pa_operation *op = NULL;
    if (server && server->default_sink_name)
        op = pa_context_get_sink_info_by_name(c, server->default_sink_name, sink_info, NULL);
    if (op) pa_operation_unref(op);
    else error = MONITOR_UNAVAILABLE;
}

static void find_monitor(pa_context *c) {
    pa_operation *op = pa_context_get_server_info(c, server_info, NULL);
    if (op) pa_operation_unref(op);
    else error = SERVER_UNAVAILABLE;
}

static void server_changed(pa_context *c, pa_subscription_event_type_t event, uint32_t index, void *data) {
    if ((event & PA_SUBSCRIPTION_EVENT_FACILITY_MASK) == PA_SUBSCRIPTION_EVENT_SERVER)
        find_monitor(c);
}

static void context_changed(pa_context *c, void *data) {
    if (pa_context_get_state(c) == PA_CONTEXT_READY) {
        pa_context_set_subscribe_callback(c, server_changed, NULL);
        pa_operation *op = pa_context_subscribe(c, PA_SUBSCRIPTION_MASK_SERVER, NULL, NULL);
        if (op) pa_operation_unref(op);
        find_monitor(c);
    }
}

int music_start(void) {
    music_stop();
    error = 0;
    retrying = 0;
    loop = pa_mainloop_new();
    if (loop) context = pa_context_new(pa_mainloop_get_api(loop), "Arknights Desktop Pet");
    if (context) {
        pa_context_set_state_callback(context, context_changed, NULL);
        if (pa_context_connect(context, NULL, PA_CONTEXT_NOAUTOSPAWN, NULL) >= 0) {
            ready_by = pa_rtclock_now() + 4 * PA_USEC_PER_SEC;
            return 0;
        }
    }
    music_stop();
    return SERVER_UNAVAILABLE;
}

int music_read(float *levels, int capacity) {
    if (!loop) return -SERVER_UNAVAILABLE;
    // PipeWire can deliver several small packets per Python poll. Dispatch all
    // currently ready events, bounding the work so stop remains responsive.
    for (int i = 0; i < 64; ++i) {
        int events = pa_mainloop_iterate(loop, 0, NULL);
        if (events < 0 || !PA_CONTEXT_IS_GOOD(pa_context_get_state(context))) return -SERVER_UNAVAILABLE;
        if (!events) break;
    }
    if (error) return -error;
    if (stream && !PA_STREAM_IS_GOOD(pa_stream_get_state(stream))) {
        if (retrying) return -STREAM_LOST;
        // An unplugged output can disappear just before the server announces
        // its new default. Resolve the actual monitor again, once.
        close_stream();
        retrying = 1;
        ready_by = pa_rtclock_now() + 4 * PA_USEC_PER_SEC;
        find_monitor(context);
        return 0;
    }
    if (!stream || pa_stream_get_state(stream) != PA_STREAM_READY)
        return pa_rtclock_now() >= ready_by ? -CONNECT_TIMEOUT : 0;
    if (pa_stream_get_device_index(stream) != monitor) return -MONITOR_UNAVAILABLE;
    retrying = 0;

    int count = 0;
    while (count < capacity) {
        const void *data;
        size_t bytes;
        if (pa_stream_peek(stream, &data, &bytes) < 0) return -STREAM_LOST;
        if (!bytes) break;
        // A hole in the server's stream represents silence for this duration.
        const float *samples = data;
        size_t length = bytes / sizeof(float);
        while (consumed < length && count < capacity) {
            double sample = samples ? samples[consumed] : 0.;
            count += meter_sample(&meter, sample, levels + count * MUSIC_FEATURES);
            ++consumed;
        }
        if (consumed == length) {
            if (pa_stream_drop(stream) < 0) return -STREAM_LOST;
            consumed = 0;
        }
    }
    return count;
}
