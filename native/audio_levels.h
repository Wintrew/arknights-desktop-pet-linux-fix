// Summarise each 10 ms of output. Only band levels leave the capture backend.
#include <math.h>
#include <string.h>

enum { CHROMA_NOTES = 36, MUSIC_FEATURES = 15 };

typedef struct {
    double coef[CHROMA_NOTES], delay1[CHROMA_NOTES], delay2[CHROMA_NOTES];
    float chroma[12];
    double lowpass1, lowpass2, antialias;
    int decimation, skip, pitchCount, pitchWindow;
    double low, mid, bassPower, treblePower, power;
    double coefficient, midCoefficient;
    int count, window;
} LevelMeter;

static void meter_init(LevelMeter *m, double rate) {
    memset(m, 0, sizeof(*m));
    m->decimation = (int)fmax(1., round(rate/4000.));
    double pitchRate = rate/m->decimation;
    m->pitchWindow = (int)round(.35*pitchRate);
    m->antialias = 1. - exp(-2.*3.141592653589793*1000./rate);
    for (int i=0; i<CHROMA_NOTES; ++i) {
        double frequency=130.81278265*exp2(i/12.);
        m->coef[i]=2.*cos(2.*3.141592653589793*frequency/pitchRate);
    }
    m->window = (int)fmax(1., round(rate / 100.));
    m->midCoefficient = 1. - exp(-2.*3.141592653589793*2200./rate);
    m->coefficient = 1. - exp(-2.*3.141592653589793*180./rate);
}

// Goertzel bins over C3–B5, folded into twelve pitch classes. The 350 ms
// Hann window resolves neighbouring semitones without an FFT dependency.
static void meter_pitch(LevelMeter *m, double sample) {
    m->lowpass1 += m->antialias*(sample-m->lowpass1);
    m->lowpass2 += m->antialias*(m->lowpass1-m->lowpass2);
    if (++m->skip < m->decimation) return;
    m->skip=0;
    double x=m->lowpass2*(.5-.5*cos(2.*3.141592653589793*m->pitchCount/m->pitchWindow));
    for (int i=0; i<CHROMA_NOTES; ++i) {
        double next=x+m->coef[i]*m->delay1[i]-m->delay2[i];
        m->delay2[i]=m->delay1[i];
        m->delay1[i]=next;
    }
    if (++m->pitchCount < m->pitchWindow) return;
    m->pitchCount=0;
    memset(m->chroma, 0, sizeof(m->chroma));
    for (int i=0; i<CHROMA_NOTES; ++i) {
        double a=m->delay1[i], b=m->delay2[i];
        m->chroma[i%12] += sqrt(fmax(0.,a*a+b*b-m->coef[i]*a*b))/m->pitchWindow;
        m->delay1[i]=m->delay2[i]=0.;
    }
}

static int meter_sample(LevelMeter *m, double sample, float *levels) {
    meter_pitch(m, sample);
    m->low += m->coefficient * (sample-m->low);
    m->mid += m->midCoefficient*(sample-m->mid);
    double high = sample-m->mid;
    m->treblePower += high*high;
    m->power += sample*sample;
    m->bassPower += m->low*m->low;
    if (++m->count < m->window) return 0;
    levels[0] = sqrt(m->power/m->count);
    levels[1] = sqrt(m->bassPower/m->count);
    levels[2] = sqrt(m->treblePower/m->count);
    memcpy(levels+3, m->chroma, sizeof(m->chroma));
    m->treblePower = 0.;
    m->count = 0;
    m->power = m->bassPower = 0.;
    return 1;
}
