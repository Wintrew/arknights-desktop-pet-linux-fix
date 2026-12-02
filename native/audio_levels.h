// Summarise each 10 ms of output. Only band levels leave the capture backend.
#include <math.h>
#include <string.h>

typedef struct {
    double low, bassPower, power;
    double coefficient;
    int count, window;
} LevelMeter;

static void meter_init(LevelMeter *m, double rate) {
    memset(m, 0, sizeof(*m));
    m->window = (int)fmax(1., round(rate / 100.));
    m->coefficient = 1. - exp(-2.*3.141592653589793*180./rate);
}

static int meter_sample(LevelMeter *m, double sample, float *levels) {
    m->low += m->coefficient * (sample-m->low);
    m->power += sample*sample;
    m->bassPower += m->low*m->low;
    if (++m->count < m->window) return 0;
    levels[0] = sqrt(m->power/m->count);
    levels[1] = sqrt(m->bassPower/m->count);
    m->count = 0;
    m->power = m->bassPower = 0.;
    return 1;
}
