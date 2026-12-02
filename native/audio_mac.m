#import <Foundation/Foundation.h>
#import <CoreAudio/CoreAudio.h>
#import <CoreAudio/CATapDescription.h>
#import <CoreAudio/AudioHardwareTapping.h>
#include <stdatomic.h>
#include "audio_levels.h"

static AudioObjectID tap, device;
static AudioDeviceIOProcID proc;
static LevelMeter meter;
static float ring[512][MUSIC_FEATURES];
static _Atomic unsigned head, tail;

static OSStatus record(AudioObjectID id, const AudioTimeStamp *now, const AudioBufferList *input,
                       const AudioTimeStamp *inTime, AudioBufferList *output,
                       const AudioTimeStamp *outTime, void *context) {
    if (!input || !input->mNumberBuffers) return 0;
    AudioBuffer b = input->mBuffers[0];
    const float *pcm = b.mData;
    for (unsigned i=0; pcm && i<b.mDataByteSize/sizeof(float); ++i) {
        float levels[MUSIC_FEATURES];
        if (meter_sample(&meter, pcm[i], levels)) {
            unsigned h = atomic_load_explicit(&head, memory_order_relaxed);
            if (h-atomic_load_explicit(&tail, memory_order_acquire) < 512) {
                memcpy(ring[h%512], levels, sizeof(levels));
                atomic_store_explicit(&head, h+1, memory_order_release);
            }
        }
    }
    return 0;
}

void music_stop(void) {
    if (proc) {
        AudioDeviceStop(device, proc);
        AudioDeviceDestroyIOProcID(device, proc);
        proc = NULL;
    }
    if (device) AudioHardwareDestroyAggregateDevice(device);
    if (tap) AudioHardwareDestroyProcessTap(tap);
    device = tap = 0;
}

int music_start(void) {
    @autoreleasepool {
        CATapDescription *desc = [[CATapDescription alloc] initMonoGlobalTapButExcludeProcesses:@[]];
        desc.name = @"明日方舟桌宠 · 随音乐起舞";
        desc.privateTap = YES;
        OSStatus err = AudioHardwareCreateProcessTap(desc, &tap);
        if (err) { [desc release]; return err; }
        NSDictionary *config = @{
            @kAudioAggregateDeviceNameKey: @"Arknights Music Tap",
            @kAudioAggregateDeviceUIDKey: NSUUID.UUID.UUIDString,
            @kAudioAggregateDeviceIsPrivateKey: @YES,
            @kAudioAggregateDeviceTapAutoStartKey: @YES,
            @kAudioAggregateDeviceTapListKey: @[@{@kAudioSubTapUIDKey: desc.UUID.UUIDString}]
        };
        AudioStreamBasicDescription format = {0};
        UInt32 size = sizeof(format);
        AudioObjectPropertyAddress address = { kAudioTapPropertyFormat, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain };
        err = AudioObjectGetPropertyData(tap, &address, 0, NULL, &size, &format);
        if (!err && (!(format.mFormatFlags & kAudioFormatFlagIsFloat) || format.mBitsPerChannel != 32 ||
                     format.mChannelsPerFrame != 1 || format.mSampleRate <= 0)) err = kAudioHardwareUnsupportedOperationError;
        if (!err) err = AudioHardwareCreateAggregateDevice((CFDictionaryRef)config, &device);
        if (!err) err = AudioDeviceCreateIOProcID(device, record, NULL, &proc);
        if (!err) {
            head = tail = 0;
            meter_init(&meter, format.mSampleRate);
            err = AudioDeviceStart(device, proc);
        }
        [desc release];
        if (err) music_stop();
        return err;
    }
}

int music_read(float *levels, int capacity) {
    unsigned t = atomic_load_explicit(&tail, memory_order_relaxed);
    unsigned n = atomic_load_explicit(&head, memory_order_acquire)-t;
    if (n > capacity) n = capacity;
    for (unsigned i=0; i<n; ++i) memcpy(levels+MUSIC_FEATURES*i, ring[(t+i)%512], sizeof(ring[0]));
    atomic_store_explicit(&tail, t+n, memory_order_release);
    return (int)n;
}
