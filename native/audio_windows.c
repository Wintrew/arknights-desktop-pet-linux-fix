#define COBJMACROS
#include <windows.h>
#include <initguid.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <stdint.h>
#include "audio_levels.h"

static IMMDeviceEnumerator *enumerator;
static IMMDevice *device;
static IAudioClient *client;
static IAudioCaptureClient *capture;
static WAVEFORMATEX *format;
static int initialized, floating;
static LevelMeter meter;

void music_stop(void) {
    if (client) IAudioClient_Stop(client);
    if (capture) IAudioCaptureClient_Release(capture);
    if (client) IAudioClient_Release(client);
    if (device) IMMDevice_Release(device);
    if (enumerator) IMMDeviceEnumerator_Release(enumerator);
    CoTaskMemFree(format);
    capture=NULL; client=NULL; device=NULL; enumerator=NULL; format=NULL;
    if (initialized) CoUninitialize();
    initialized=0;
}

int music_start(void) {
    HRESULT hr = CoInitializeEx(NULL, COINIT_MULTITHREADED);
    if (FAILED(hr)) return hr;
    initialized=1;
    hr=CoCreateInstance(&CLSID_MMDeviceEnumerator,NULL,CLSCTX_ALL,&IID_IMMDeviceEnumerator,(void**)&enumerator);
    if (SUCCEEDED(hr)) hr=IMMDeviceEnumerator_GetDefaultAudioEndpoint(enumerator,eRender,eMultimedia,&device);
    if (SUCCEEDED(hr)) hr=IMMDevice_Activate(device,&IID_IAudioClient,CLSCTX_ALL,NULL,(void**)&client);
    if (SUCCEEDED(hr)) hr=IAudioClient_GetMixFormat(client,&format);
    if (SUCCEEDED(hr)) {
        DWORD tag=format->wFormatTag;
        if (tag==WAVE_FORMAT_EXTENSIBLE) tag=((WAVEFORMATEXTENSIBLE*)format)->SubFormat.Data1;
        floating=tag==WAVE_FORMAT_IEEE_FLOAT;
        int bits=format->wBitsPerSample;
        if (!((floating && bits==32) || (tag==WAVE_FORMAT_PCM && (bits==16 || bits==24 || bits==32))))
            hr=AUDCLNT_E_UNSUPPORTED_FORMAT;
    }
    if (SUCCEEDED(hr)) hr=IAudioClient_Initialize(client,AUDCLNT_SHAREMODE_SHARED,
        AUDCLNT_STREAMFLAGS_LOOPBACK,1000000,0,format,NULL);
    if (SUCCEEDED(hr)) hr=IAudioClient_GetService(client,&IID_IAudioCaptureClient,(void**)&capture);
    if (SUCCEEDED(hr)) {
        meter_init(&meter,format->nSamplesPerSec);
        hr=IAudioClient_Start(client);
    }
    if (FAILED(hr)) music_stop();
    return hr;
}

static double decode_sample(const BYTE *p) {
    if (floating) { float f; memcpy(&f,p,4); return f; }
    if (format->wBitsPerSample==16) { int16_t n; memcpy(&n,p,2); return n/32768.; }
    if (format->wBitsPerSample==24) {
        int32_t n=(int32_t)((uint32_t)p[2]<<24 | p[1]<<16 | p[0]<<8);
        return n/2147483648.;
    }
    int32_t n; memcpy(&n,p,4); return n/2147483648.;
}

int music_read(float *levels, int capacity) {
    int count=0;
    for (;;) {
        UINT32 frames;
        HRESULT hr=IAudioCaptureClient_GetNextPacketSize(capture,&frames);
        if (FAILED(hr)) return -1;
        if (!frames || count+(int)(frames/meter.window)+1>capacity) return count;
        BYTE *data; DWORD flags;
        hr=IAudioCaptureClient_GetBuffer(capture,&data,&frames,&flags,NULL,NULL);
        if (FAILED(hr)) return -1;
        for (UINT32 i=0; i<frames; ++i) {
            double mono=0;
            if (!(flags & AUDCLNT_BUFFERFLAGS_SILENT))
                for (int ch=0; ch<format->nChannels; ++ch)
                    mono+=decode_sample(data+i*format->nBlockAlign+ch*(format->wBitsPerSample/8));
            count+=meter_sample(&meter,mono/format->nChannels,levels+MUSIC_FEATURES*count);
        }
        IAudioCaptureClient_ReleaseBuffer(capture,frames);
    }
}
