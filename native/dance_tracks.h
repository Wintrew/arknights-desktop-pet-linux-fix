#ifndef ARK_DANCE_TRACKS_H
#define ARK_DANCE_TRACKS_H

#include <math.h>

/* Travel is in the standard model's coordinates. Both the screen position
   and the planted soles use this same trajectory. */
static float travel_offset(float beats) {
    return 32.f*(1.f-cosf(beats*.7853981634f));
}

typedef struct {
    float travelX[2], travelLift[2], kneeLift[2];
} DanceFeet;

static DanceFeet sample_feet(float beats) {
    float phase = fmodf(beats, 8.f);
    if (phase < 0.f) phase += 8.f;
    int beat = (int)phase;
    int pair = beat/2;
    int direction = pair < 2 ? 1 : -1;
    float begin = 32.f*(pair < 2 ? pair : 4-pair);
    float u = fminf(1.f,fmaxf(0.f,(phase-beat-.06f)/.84f));
    float progress = u*u*(3.f-2.f*u);
    float arc = sinf(3.14159265f*u);
    arc *= arc;
    float root = travel_offset(phase);
    DanceFeet feet = {0};
    for (int side=0; side<2; ++side) {
        /* Side zero is the foot on model +X. Lead out, bring the other foot
           alongside, then change the lead foot when travelling back. */
        int lead = side == (direction < 0);
        int swing = (beat%2 == 0) == lead;
        float fraction = swing ? progress : (lead ? 1.f : 0.f);
        feet.travelX[side] = begin + direction*32.f*fraction - root;
        feet.travelLift[side] = swing ? arc : 0.f;
        feet.kneeLift[side] = side == beat%2 ? arc : 0.f;
    }
    return feet;
}

typedef struct {
    float upper[2], fore[2], sway, dip, lean, foot, hop;
} DanceTrackPose;

typedef struct {
    float beat;
    DanceTrackPose pose;
} DanceTrackKey;

// Upper arm and forearm headings are world-space directions measured from the
// outward horizontal on each side. Values above 90 bring the hand back in.
static const DanceTrackKey temple_and_heart[] = {
    // beat       upper R/L       fore R/L      sway dip lean foot hop
    {0,       {{-62, -64}, {164, 170},            0,  4,  0,    0, 0}}, // hands over heart
    {.65f,    {{  6,  16}, { 66,  61},           -3,  7, -2,    0, 0}},
    {1,       {{ 14,  19}, { 53,  77},            0,  1,  1,    0, 0}}, // frame both temples
    {1.75f,   {{ 12,  24}, { 54,  73},           -9,  4, -7,  .3f, 0}},
    {2,       {{ 12,  24}, { 54,  73},           -9,  3, -7,  .3f, 0}},
    {2.45f,   {{ 14,  18}, { 54,  77},            0,  6,  0,    0, 0}},
    {3,       {{ 20,  12}, { 53,  82},            9,  2,  7, -.3f, 0}},
    {3.70f,   {{ 11,  14}, { 77,  73},            2,  8,  2,    0, 0}},
    {4,       {{-10, -13}, { 38,  45},            0,  3,  0,    0, 0}}, // palms turn out
    {5.05f,   {{  8,   9}, {  4,   5},            0,  0, -2,    0, 0}}, // open arms
    {5.65f,   {{ 10,   9}, {  5,   7},            0,  1, -2,    0, 0}},
    {6.25f,   {{ -6, -17}, { 81,  91},           -2,  6,  1,    0, 0}},
    {7,       {{-62, -64}, {164, 170},           -4,  3, -4,    0, 0}}, // fold back to chest
    {7.5f,    {{-62, -64}, {164, 170},           -4,  3, -4,    0, 0}},
    {8,       {{-62, -64}, {164, 170},            0,  4,  0,    0, 0}}
};

static const DanceTrackKey diagonal_point[] = {
    {0,       {{-33,   8}, {242,  86},           0,  5,  0,    0, 0}}, // hip and raised index
    {.50f,    {{-35,  -4}, {242, 102},          -2,  9,  3,    0, 0}}, // draw elbow in
    {1,       {{-28,  36}, {242,  41},         -13,  1, -9, .85f, 0}}, // left-up arm, right foot out
    {1.65f,   {{-28,  38}, {242,  43},         -15,  0,-10,    1, 0}},
    {2,       {{-46,  29}, {108,  61},          -8,  5, -5,  .5f, 0}},
    {2.45f,   {{-13,  11}, { 72,  81},           0, 10,  0,    0, 0}}, // both soles down
    {3,       {{ 43, -14}, { 49,  -8},          12,  2,  8,-.85f, 0}},
    {3.7f,    {{ 48, -17}, { 50, -16},          14,  0,  9,   -1, 0}},
    {4.25f,   {{ 36, -12}, { 45,  32},           5,  7,  3,    0, 0}},
    {5,       {{  9, -23}, {  6, 117},         -10,  1, -6, .75f, 0}}, // one palm near mouth
    {5.75f,   {{  8, -33}, {  4, 130},         -12,  2, -7,  .9f, 0}},
    {6.2f,    {{-24, -20}, { 68,  75},           0,  9,  0,    0, 0}},
    {6.9f,    {{ 42,   4}, { 46,   0},           9,  1,  6,-.8f, 0}}, // final diagonal accent
    {7.55f,   {{-30,   4}, { 95,  56},           1,  7,  1,    0, 0}},
    {8,       {{-33,   8}, {242,  86},           0,  5,  0,    0, 0}}
};

static const DanceTrackKey open_and_salute[] = {
    {0,       {{-31,  24}, {242,  76},           -2,  3, -2,    0,  0}}, // salute
    {.55f,    {{-22,  12}, { 67,  72},            0,  8,  0,    0,  0}},
    {1,       {{  9,   9}, {  4,   4},            0,  1,  0,    0,  0}}, // open palms
    {1.60f,   {{-17, -19}, {110, 105},            0,  6,  2,    0,  0}}, // gather palms in front
    {2,       {{-39,  26}, { 71,  77},           -7,  2, -4, .25f,  0}}, // frame face on one side
    {2.5f,    {{  9,   7}, { 72,  77},            0,  6,  0,    0,  0}},
    {3,       {{ 21, -37}, { 54,  69},            7,  2,  4,-.25f,  0}},
    {3.55f,   {{  6,  -6}, { 61,  84},            0,  7,  0,    0,  0}},
    {4,       {{-17,  41}, {-12,  45},           -9,  2, -6,  .5f,  0}}, // diagonal sweep
    {4.5f,    {{ 12,  12}, { 26,  27},            0,  6,  0,    0,  0}},
    {5,       {{ 42, -17}, { 47, -13},            9,  2,  6, -.5f,  0}},
    {5.38f,   {{-24, -24}, { 38,  38},            0, 17,  4,    0,  0}}, // load both legs
    {5.62f,   {{ 22,  24}, { 55,  57},            0,  0,  0,    0,  0}}, // toes leave the floor
    {6,       {{ 58,  56}, { 65,  62},            0,  0, -3,    0, 29}}, // high V at apex
    {6.38f,   {{ 27,  32}, { 47,  53},            0,  3,  0,    0,  0}}, // touchdown
    {6.58f,   {{ -9,  16}, { 62,  85},           -2, 12,  3,    0,  0}}, // absorb
    {7.10f,   {{-31,  24}, {242,  76},           -3,  2, -3,    0,  0}},
    {7.65f,   {{-31,  24}, {242,  76},           -3,  2, -3,    0,  0}},
    {8,       {{-31,  24}, {242,  76},           -2,  3, -2,    0,  0}}
};

// Brush one foot out, keep the toe down through a shallow plié, then
// straighten and close before transferring to the other side.
static const DanceTrackKey side_courtesy[] = {
    {0,   {{-74,-74}, {-28,-28},  0, 4, 0, 0, 0}},
    {.6f, {{-67,-70}, {-22,-24}, -3, 6, 0, .08f, 0}},
    {1.6f,{{-52,-63}, {-21,-29}, -7, 3,-1, 1, 0}},
    {2.4f,{{-57,-65}, {-26,-34}, -8,16,-4, 1, 0}},
    {3.1f,{{-58,-65}, {-23,-30}, -6, 6,-2, .85f, 0}},
    {4,   {{-74,-74}, {-28,-28},  0, 4, 0, 0, 0}},
    {4.6f,{{-70,-67}, {-24,-22},  3, 6, 0,-.08f, 0}},
    {5.6f,{{-63,-52}, {-29,-21},  7, 3, 1,-1, 0}},
    {6.4f,{{-65,-57}, {-34,-26},  8,16,-4,-1, 0}},
    {7.1f,{{-65,-58}, {-30,-23},  6, 6,-2,-.85f, 0}},
    {8,   {{-74,-74}, {-28,-28},  0, 4, 0, 0, 0}}
};

enum StageDance { SHOULDER_GROOVE, CRESCENT, JAZZ_BOX, CHA_CHA, LOOK_BACK, STAGE_DANCES };

typedef struct { float x[2], lift[2], toe[2]; } StageFeet;

static float step_progress(float t) {
    float u = fminf(1.f,fmaxf(0.f,(t-.06f)/.86f));
    return u*u*(3.f-2.f*u);
}

static StageFeet stage_feet(int dance, float phase, float lean) {
    StageFeet feet = {0};
    if (dance == JAZZ_BOX) {
        // Cross the leading shoe over the support shoe, retreat, open, close.
        // Change the leading foot for the second box.
        float local = fmodf(phase,4.f);
        int lead = phase >= 4.f, back = 1-lead;
        float sign = lead ? -1.f : 1.f;
        feet.x[lead] = -38.f*sign*(step_progress(local)-step_progress(local-2.f));
        feet.x[back] = -17.f*sign*(step_progress(local-1.f)-step_progress(local-3.f));
        int count = (int)local, swinging = count%2 ? back : lead;
        float u = step_progress(local-count), arc = 4.f*u*(1.f-u);
        feet.lift[swinging] = (count == 0 ? 18.f : count == 1 ? 14.f : 11.f)*arc;
        feet.toe[swinging] = (5.f-15.f*u)*arc;
    } else if (dance == CHA_CHA) {
        // Each row names the arriving shoe. The other sole stays planted.
        // Counts four-and-one land on phases 3, 3.5, 4 and 7, 7.5, 8.
        static const struct { float beat, x[2]; int foot; } land[] = {
            {0,{0,0},0}, {1,{0,14},1}, {2,{4,14},0}, {3,{4,-16},1},
            {3.5f,{-27,-16},0}, {4,{-27,-27},1}, {5,{-32,-27},0},
            {6,{-32,-23},1}, {7,{-12,-23},0}, {7.5f,{-12,0},1}, {8,{0,0},0}
        };
        int i=0;
        while (i+2 < (int)(sizeof(land)/sizeof(*land)) && land[i+1].beat <= phase) ++i;
        float length=land[i+1].beat-land[i].beat;
        float u=step_progress((phase-land[i].beat)/length);
        int arriving=land[i+1].foot;
        feet.x[0]=land[i].x[0]; feet.x[1]=land[i].x[1];
        feet.x[arriving] += u*(land[i+1].x[arriving]-land[i].x[arriving]);
        float arc=4.f*u*(1.f-u);
        feet.lift[arriving] = (length < 1.f ? 9.f : 13.f)*arc;
        feet.toe[arriving] = (16.f-22.f*u)*arc;
    } else if (dance == CRESCENT) {
        feet.x[1] = 1.15f*lean;
        feet.toe[1] = .55f*lean;
    } else if (dance == LOOK_BACK) {
        feet.x[0] = 1.1f*lean;
        feet.toe[0] = -.55f*lean;
    }
    return feet;
}

// Beat, outward upper-arm and forearm headings (R/L), lateral hip shift,
// knee compression and chest inclination. Feet have separate contact tracks.
#define STAGE_KEY(t,ur,ul,fr,fl,x,y,r) {t, {{ur,ul},{fr,fl},x,y,r,0,0}}
static const DanceTrackKey shoulder_groove[] = {
    STAGE_KEY(0,    -57,-63, 25, 50,  0,4, 0),
    STAGE_KEY(.65f, -58,-65, 26, 48,  1,6, 1),
    STAGE_KEY(.98f, -41,-74, 43, 29, -2,4, 8),
    STAGE_KEY(1.42f,-55,-64, 34, 41,  0,6, 1),
    STAGE_KEY(1.76f,-73,-39, 16, 73,  3,5,-8),
    STAGE_KEY(2.50f,-60,-55, 27, 62,  0,6,-2),
    STAGE_KEY(2.85f,-44,-72, 57, 33, -3,4, 8),
    STAGE_KEY(3.34f,-69,-44, 28, 71,  2,5,-6),
    STAGE_KEY(4,    -60,-56, 48, 27,  0,4, 0),
    STAGE_KEY(4.65f,-65,-58, 48, 26, -1,6,-1),
    STAGE_KEY(4.98f,-74,-41, 29, 43,  2,4,-8),
    STAGE_KEY(5.42f,-64,-55, 41, 34,  0,6,-1),
    STAGE_KEY(5.76f,-39,-73, 73, 16, -3,5, 8),
    STAGE_KEY(6.50f,-55,-60, 62, 27,  0,6, 2),
    STAGE_KEY(6.85f,-72,-44, 33, 57,  3,4,-8),
    STAGE_KEY(7.34f,-44,-69, 71, 28, -2,5, 6),
    STAGE_KEY(8,    -57,-63, 25, 50,  0,4, 0)
};
static const DanceTrackKey crescent[] = {
    STAGE_KEY(0,   -66,-76, 139, -5, 0, 7,  0),
    STAGE_KEY(.8f, -65,-48, 139,-16, 1,10, -2),
    STAGE_KEY(1.7f,-61, -7, 134,  7, 4, 7, -5),
    STAGE_KEY(2.6f,-57, 40, 127, 58, 7, 5,-10),
    STAGE_KEY(3.5f,-56, 57, 122, 91,10, 3,-15),
    STAGE_KEY(4.6f,-58, 64, 127, 98,11, 4,-15),
    STAGE_KEY(5.6f,-62, 51, 134,101, 8, 7,-10),
    STAGE_KEY(6.6f,-66,  4, 140, 46, 4, 8, -4),
    STAGE_KEY(7.4f,-68,-48, 141, 21, 1, 7, -1),
    STAGE_KEY(8,   -66,-76, 139, -5, 0, 7,  0)
};
static const DanceTrackKey jazz_box[] = {
    STAGE_KEY(0,-73,-52, 36,  4,  0,10, 0),
    STAGE_KEY(1,-78,-45, 52, -8, -6,13,-5),
    STAGE_KEY(2,-58,-72, 17, 42,-10,15, 5),
    STAGE_KEY(3,-46,-78, -9, 52,  3, 9, 6),
    STAGE_KEY(4,-52,-73,  4, 36,  0,10, 0),
    STAGE_KEY(5,-45,-78, -8, 52,  6,13, 5),
    STAGE_KEY(6,-72,-58, 42, 17, 10,15,-5),
    STAGE_KEY(7,-78,-46, 52, -9, -3, 9,-6),
    STAGE_KEY(8,-73,-52, 36,  4,  0,10, 0)
};
static const DanceTrackKey cha_cha[] = {
    STAGE_KEY(0,   -30,-71,  -9,130,  4, 9, 4),
    STAGE_KEY(1,   -62,-35, 109, 11, -5,12,-4),
    STAGE_KEY(2,   -37,-63,  -4,124,  2, 8, 4),
    STAGE_KEY(3,   -55,-39,  96,  5, -8,10,-4),
    STAGE_KEY(3.5f,-46,-50,  57, 34,-11, 7, 2),
    STAGE_KEY(4,   -69,-27, 131, -8,-19,10,-5),
    STAGE_KEY(5,   -33,-64,   9,110,-12,13, 5),
    STAGE_KEY(6,   -64,-36, 121, -3,-18, 9,-3),
    STAGE_KEY(7,   -38,-55,   8, 94, -8,10, 4),
    STAGE_KEY(7.5f,-47,-49,  32, 62, -5, 7,-2),
    STAGE_KEY(8,   -30,-71,  -9,130,  4, 9, 4)
};
static const DanceTrackKey look_back[] = {
    STAGE_KEY(0,    -64,-61, 26,107,  0, 6,  0),
    STAGE_KEY(.85f, -67,-51, 52,117, -3,10,  5),
    STAGE_KEY(1.6f, -54,-55, 76, 96, -8,12, 11),
    STAGE_KEY(2.2f, -22,-69, 31, 59, -9, 8, 13),
    STAGE_KEY(3,     29,-77, 29, 31,-10, 7, 14),
    STAGE_KEY(4.6f,  29,-77, 29, 31,-10, 7, 14),
    STAGE_KEY(5.3f,  14,-71, 15, 47, -6, 9,  7),
    STAGE_KEY(6,    -14,-65, -6, 70, -3, 6,  4),
    STAGE_KEY(6.9f, -14,-65, -6, 70, -3, 6,  4),
    STAGE_KEY(8,    -64,-61, 26,107,  0, 6,  0)
};
#undef STAGE_KEY

static DanceTrackPose sample_dance_track(int track, float beats) {
    const DanceTrackKey *keys = temple_and_heart;
    int count = sizeof(temple_and_heart) / sizeof(temple_and_heart[0]);
    if (track == 1) {
        keys = diagonal_point;
        count = sizeof(diagonal_point) / sizeof(diagonal_point[0]);
    } else if (track == 2) {
        keys = open_and_salute;
        count = sizeof(open_and_salute) / sizeof(open_and_salute[0]);
    } else if (track == 3) {
        keys = side_courtesy;
        count = sizeof(side_courtesy) / sizeof(side_courtesy[0]);
    } else if (track >= 4) {
        static const struct { const DanceTrackKey *keys; int count; } stage[] = {
            {shoulder_groove, sizeof(shoulder_groove)/sizeof(*shoulder_groove)},
            {crescent, sizeof(crescent)/sizeof(*crescent)},
            {jazz_box, sizeof(jazz_box)/sizeof(*jazz_box)},
            {cha_cha, sizeof(cha_cha)/sizeof(*cha_cha)},
            {look_back, sizeof(look_back)/sizeof(*look_back)}
        };
        keys = stage[track-4].keys;
        count = stage[track-4].count;
    }
    float t = fmodf(beats, 8.f);
    if (t < 0.f) t += 8.f;
    int i = 0;
    while (i+2 < count && keys[i+1].beat < t) ++i;
    DanceTrackPose a = keys[i].pose, b = keys[i+1].pose;
    float u = (t-keys[i].beat) / (keys[i+1].beat-keys[i].beat);
    float mix = u*u*(3.f-2.f*u);
    DanceTrackPose result;
    for (int side=0; side<2; ++side) {
        result.upper[side] = a.upper[side] + mix*(b.upper[side]-a.upper[side]);
        result.fore[side] = a.fore[side] + mix*(b.fore[side]-a.fore[side]);
    }
    result.sway = a.sway + mix*(b.sway-a.sway);
    result.dip = a.dip + mix*(b.dip-a.dip);
    result.lean = a.lean + mix*(b.lean-a.lean);
    result.foot = a.foot + mix*(b.foot-a.foot);
    // Piecewise ballistic height: finite velocity at liftoff and touchdown,
    // zero vertical speed at the apex.
    float airborne = b.hop > a.hop ? u*(2.f-u) : u*u;
    result.hop = a.hop + airborne*(b.hop-a.hop);
    return result;
}

#endif
