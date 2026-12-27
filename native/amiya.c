#include <spine/spine.h>
#include <spine/extension.h>
#include <math.h>
#include <float.h>
#include <stdio.h>
#include <ctype.h>
#include <string.h>
#include <stdint.h>
#include "dance_tracks.h"

enum FacePart { FACE_NONE, EYELID, BROW, MOUTH };
enum { DANCE_AUTO_FACE = 7 };

// These rigs use one attachment per expression. The painted face can be
// several bones below the neck pivot that controls the head motion.
typedef struct {
    const char *slot, *head, *poses[10];
} ExpressionSet;

static const ExpressionSet expressionSets[] = {
    {"z_bq_daiji", "z_lian", {
        NULL, "z_bq_xiao", "z_bq_shouji", "z_bq_shengli", "z_bq_xiao",
        "z_bq_xiao", "z_bq_shengli", NULL, "z_bq_gongji", "z_bq_xuruo"}},
    {"305301_bq_idle", "305301_lian", {
        NULL, "305301_bq_xiao", "305301_bq_hit", "305301_bq_die", "305301_bq_xiao",
        "305301_bq_idle2", "305301_bq_die", NULL, "305301_bq_yun", "305301_bq_lan"}},
    {"306601_z_bq_idle", "306601_z_tou", {
        NULL, "306601_z_bq_kaix", "306601_z_bq_jingxing2", "306601_z_bq_miyan", "306601_z_bq_kaix",
        "306601_z_bq_jingxing2", "306601_z_bq_miyan", NULL, "306601_z_bq_shengqi", "sr_bq"}},
};

typedef struct {
    float anchor, x, y, pitch;
} Sole;

typedef struct {
    float stance, sway, dip, jump, armOpen, smile, bounce, readyDip, cheerPitch;
} DanceStyle;

// One sampled cloth panel. Geometry is captured after Spine's deform tracks
// and before procedural arm posing. All vertices follow the same fastening.
typedef struct Drape {
    struct Drape *next;
    spSlot *slot;
    spBone *anchor;
    spAttachment *attachment;
    float x, y;
    const float *uv;
    const unsigned short *tri;
    int count, length;
    float vertices[];
} Drape;

typedef struct {
    int side;
    float upperX, upperY, lowerX, lowerY, cuffX, cuffY;
} SleeveSeam;

typedef struct {
    spAtlas *atlas;
    spSkeletonData *data;
    spSkeleton *s;
    spAnimationStateData *mix;
    spAnimationState *state;
    spSkeletonClipping *clipper;
    spBone *hand[2], *arm[2], *forearm[2];
    Drape **drapeBySlot, *drapes;
    const SleeveSeam *seam;
    float clothAxisX, clothAxisY;
    int armOverHair, wideGreeting;
    spSlot *glove[2], *shoe[2], *amiyaMouth, *amiyaEyes, *clipboard, *smileSlot, *napeFace;
    spSlot *ground[4], *phoneHand, *handlebarHand, *streamMouth;
    int standingStreamer;
    spAttachment *amiyaLids[2];
    spAttachment *smileMouth;
    spSlot *expressionSlot, *mascotEyes;
    const ExpressionSet *expressionSet;
    int separateLids;
    spSlot *halo;
    int haloMode;
    spBone *waist, *lowerBack, *chest, *head, *tail;
    float mouthRest[2];
    spSlot **greetingOrder;
    unsigned char *greetingLayer;
    uint16_t *slotPart;
    spSlot **clipSource;
    spSlot *coatArmAnchor;
    spSlot **coatArmOrder;
    spIkConstraint *ankleIK[2], *toeIK[2];
    int liftedSide, armCount;
    float singleArmOutward;
    float greeting, lift, walkMix, leftSupport;
    int greetingForward;
    float greetingTurn[2][3];
    spAnimation *walk, *idle, *sit;
    spAnimation *onFoot;
    int dismounted;
    const spTimeline **blinkTracks;
    unsigned char *blinkBones;
    int blinkTracksCount;
    float blinkStart, blinkClosed, blinkEnd;
    int resting, raiseDanceArm, danceArmInFront;
    DanceStyle dance;
    float danceUnit, danceCenter, danceFloor[2], idleSoleX[2], danceSmile, jawOpen;
    float armBlendTurn[2][2];
    float contactBend[2], contactTurn[2][2];
    int contactAimed[2];
    float softArmTurn[2][2][2];
    float stageArmTurn[2][2];
    float perchArmTurn[2][2];
    int blendingFootworkArms;
    spSlot **danceProps;
    int weaponCount, propCount, freePropStart, freePropCount;
    float broom, broomExtension, broomRise;
    int separateBroom, separateTenzin;
    int danceRightFoot, autoDanceFace, clipboardBehindHead, handsBehindHead;
    float seatBlend;
    float perchStartLegs[2][3], seatedLegs[2][3], perchTime, perchDuration;
    spBone *thigh[2], *shin[2], *ankle[2], *tread[2];
    int variant, face, keepAuthoredPose, mirroredGait;
    float cycles, leftPhase, stride, floor, walkRate;
    Sole sole[2];
    unsigned char *legGroup;
    unsigned char *facePart;
    float *vertices;
} Model;

// Qt supplies the pixels. Atlas page dimensions come from the atlas header.
void _spAtlasPage_createTexture(spAtlasPage *page, const char *path) {}
void _spAtlasPage_disposeTexture(spAtlasPage *page) {}
char *_spUtil_readFile(const char *path, int *length) { return _spReadFile(path, length); }

void model_close(Model *m) {
    if (!m) return;
    while (m->drapes) {
        Drape *next = m->drapes->next;
        free(m->drapes);
        m->drapes = next;
    }
    free(m->drapeBySlot);
    if (m->clipper) spSkeletonClipping_dispose(m->clipper);
    if (m->state) spAnimationState_dispose(m->state);
    if (m->mix) spAnimationStateData_dispose(m->mix);
    if (m->s) spSkeleton_dispose(m->s);
    if (m->data) spSkeletonData_dispose(m->data);
    if (m->atlas) spAtlas_dispose(m->atlas);
    free(m->greetingOrder);
    free(m->greetingLayer);
    free(m->slotPart);
    free(m->clipSource);
    free(m->coatArmOrder);
    free(m->legGroup);
    free(m->facePart);
    free(m->blinkTracks);
    free(m->blinkBones);
    free(m->vertices);
    free(m->danceProps);
    free(m);
}

// Keep this order in sync with Rig's packed Character bindings.
enum { BIND_HEAD = 12, BIND_WAIST, BIND_ELBOW, BIND_ANKLE = BIND_ELBOW + 2 };

// Each pair of slots in the roster refers to the visible palm and shoe.
static int bind_variant(Model *m, const char *const *names) {
    m->variant = 1;
    m->walk = spSkeletonData_findAnimation(m->data, names[0]);
    m->idle = spSkeletonData_findAnimation(m->data, names[1]);
    for (int i = 0; i < 2; i++) {
        const char *const *b = names + 2 + 5*i;
        m->hand[i] = spSkeleton_findBone(m->s, b[0]);
        m->glove[i] = spSkeleton_findSlot(m->s, b[1]);
        m->shoe[i] = spSkeleton_findSlot(m->s, b[2]);
        m->thigh[i] = spSkeleton_findBone(m->s, b[3]);
        m->shin[i] = spSkeleton_findBone(m->s, b[4]);
        if (!m->hand[i] || !m->glove[i] || !m->shoe[i] || !m->thigh[i] || !m->shin[i]) return 0;
        const char *elbow = names[BIND_ELBOW+i];
        m->forearm[i] = *elbow ? spSkeleton_findBone(m->s, elbow) : m->hand[i]->parent;
        // The mascot outfit paints the whole arm on one bone. A repeated
        // wrist/elbow binding uses its tip and must never rotate the neck.
        m->arm[i] = m->forearm[i] == m->hand[i] ? m->hand[i] :
                    m->forearm[i] ? m->forearm[i]->parent : NULL;
        if (!m->arm[i]) return 0;
    }
    m->facePart = calloc(m->s->slotsCount, 1);
    if (!m->facePart) return 0;
    int letteredFace = spSkeleton_findSlot(m->s, "F_Face_A_j") && spSkeleton_findSlot(m->s, "F_Face_A_l");
    for (int i = 0; i < m->s->slotsCount; i++) {
        char name[128];
        snprintf(name, sizeof(name), "%s", m->s->slots[i]->data->name);
        for (char *c = name; *c; c++) *c = (char)tolower((unsigned char)*c);
        const char *suffix = strrchr(name, '_');
        if (strstr(name,"brow") || strstr(name,"eyebow")) m->facePart[i] = BROW;
        else if (strstr(name,"mouth")) m->facePart[i] = MOUTH;
        // Kal'tsit's BOC outfit names each face part by a single letter.
        else if (letteredFace && (!strncmp(name, "f_face_a_", 9) || !strncmp(name, "f_face_b_", 9))
                 && strlen(name) == 10) {
            char part = name[9];
            if (part == 'j' || part == 'i') m->facePart[i] = MOUTH;
            else if (part == 'a' || part == 'b') m->facePart[i] = BROW;
            else m->facePart[i] = EYELID;
        }
        // Passenger's eye, brow and mouth regions use lettered atlas names.
        else if (!strncmp(name, "f_face_default_", 15) && strlen(name) == 16) {
            const char part = name[15];
            if (part == 'a') m->facePart[i] = MOUTH;
            else if (part == 'b' || part == 'c') m->facePart[i] = BROW;
            else if (strchr("defghiklmn", part)) m->facePart[i] = EYELID;
        }
        // A standalone White slot is a sclera. WhiteCoat and Bagwhite are
        // clothing and must never affect the eyes' deformation or anchors.
        else if (strstr(name,"eye") || !strcmp(name,"f_dayan") || !strcmp(name,"f_biyan") ||
                 (suffix && !strncmp(name,"f_",2) && !strcmp(suffix, "_white")))
            m->facePart[i] = EYELID;
    }
    return m->walk && m->idle;
}

// Some shoes contain layers attached to independent controller bones. Map
// those layers to the same rigid foot motion as the ankle and its children.
static int bind_legs(Model *m, const float *gait, const char *const *bindings) {
    m->cycles = gait[0]; m->leftPhase = gait[1]; m->stride = gait[2]; m->floor = gait[3];
    m->walkRate = gait[12];
    m->legGroup = calloc(m->s->bonesCount, 1);
    if (!m->legGroup) return 0;
    for (int i = 0; i < 2; i++) {
        const float *p = gait + 4 + 4*i;
        m->sole[i] = (Sole){p[0], p[1], p[2], p[3]};
        if (!m->variant) {
            m->thigh[i] = m->ankleIK[i]->bones[0];
            m->shin[i] = m->ankleIK[i]->bones[1];
        }
        int base = 3*i;
        m->legGroup[m->thigh[i]->data->index] = base+1;
        m->legGroup[m->shin[i]->data->index] = base+2;
        m->tread[i] = m->shoe[i]->bone;
        const char *ankle = bindings ? bindings[BIND_ANKLE+i] : "";
        m->ankle[i] = *ankle ? spSkeleton_findBone(m->s, ankle) : m->tread[i];
        if (!m->ankle[i]) return 0;
        const char *name = m->shoe[i]->data->name;
        const char *suffix = strrchr(name, '_');
        size_t length = suffix && strcmp(suffix, "_L") && strcmp(suffix, "_R") && strlen(suffix) <= 3
            ? (size_t)(suffix-name) : strlen(name);
        for (int j = 0; j < m->s->slotsCount; j++) {
            spSlot *slot = m->s->slots[j];
            const char *part = slot->data->name;
            if (!strncmp(part, name, length) && (part[length] == 0 || part[length] == '_')) {
                spBone *foot = slot->bone;
                // Ripresa's shoe slot lives on the thigh; its mesh vertices
                // are bound to the identically named foot below the shin.
                if (foot == m->thigh[i] || foot == m->shin[i]) {
                    foot = spSkeleton_findBone(m->s, part);
                    if (!foot || foot->parent != m->shin[i]) continue;
                }
                if (slot == m->shoe[i]) m->tread[i] = foot;
                m->legGroup[foot->data->index] = base+3;
                // Keep the real ankle when other calf decorations share the shoe prefix.
                if (!*ankle && m->ankle[i]->parent != m->shin[i] && foot->parent == m->shin[i])
                    m->ankle[i] = foot;
            }
        }
    }
    for (int j = 0; j < m->s->bonesCount; j++) {
        spBone *b = m->s->bones[j];
        if (!m->legGroup[j] && b->parent) m->legGroup[j] = m->legGroup[b->parent->data->index];
    }
    return 1;
}

static int descends_from(const spBone *bone, const spBone *joint) {
    for (; bone; bone = bone->parent)
        if (bone == joint) return 1;
    return 0;
}

static int lute_slot(const spSlot *slot) {
    // Exusiai's lute, fretting fingers and alternate hand-held lute use
    // C_Weapon* controllers. Let the animation choose the active set.
    const char *name = slot->data->name;
    return !strncmp(name, "C_Lute_", 7) || !strncmp(name, "C_LuteFinger_", 13) ||
           !strncmp(name, "F_C_Lute_", 9);
}

static int dance_prop(spSlot *slot, int weaponPack) {
    const char *name = slot->data->name;
    if (lute_slot(slot)) return 0;
    if (strstr(name,"Weapon") || strstr(name,"weapon") || strstr(name,"Railgun") ||
        strstr(name,"Shield") || strstr(name,"_Um_") || !strncmp(name,"F_Wepaon_",9) ||
        !strcmp(name,"F_Katana") || !strcmp(name,"F_Scabbard")) return 1;
    if (weaponPack) {
        // Ceobe's pack includes separate weapons, scabbards and straps.
        static const char *const packSlots[] = {"F_Axe", "F_Staff", "F_Sword", "F_Lance",
                                                "F_Knife", "F_Scabbard_", "F_BoxBelt_"};
        for (size_t i=0; i<sizeof(packSlots)/sizeof(*packSlots); ++i)
            if (!strncmp(name,packSlots[i],strlen(packSlots[i]))) return 1;
    }
    // Some weapon trails and casting effects have generic slot names but
    // follow the weapon in the skeleton. Angelina's rig spells it "Wepaon".
    for (spBone *bone = slot->bone; bone; bone = bone->parent) {
        if (strstr(bone->data->name,"Weapon") || !strncmp(bone->data->name,"F_Wepaon_",9)) return 1;
    }
    if (strstr(name,"Board") || !strcmp(name,"Pen") || strstr(name,"_Pen")) return 2;
    // Tooth Fairy's bottle, cap, strap and effects disappear only in dances.
    if (!strncmp(name, "305301_guanzi_", sizeof("305301_guanzi_")-1)) return 3;
    return 0;
}

static int broom_attachment(const spSlot *slot) {
    return slot->attachment && !strncmp(slot->attachment->name,"F_Wepaon_",9);
}

void model_separate_broom(Model *m) {
    m->separateBroom = 1;
}

void model_set_broom(Model *m, float visibility, float extension) {
    if (visibility <= 0.f && m->broom > 0.f)
        for (int i=0; i<m->weaponCount; ++i)
            if (broom_attachment(m->danceProps[i])) spSlot_setAttachment(m->danceProps[i], NULL);
    m->broom = visibility;
    m->broomExtension = extension;
    m->broomRise = 0.f;
}

static void extend_broom(Model *m, spSlot *slot, float *vertices, int count) {
    if (m->broom <= 0.f || (m->broomExtension <= 0.f && m->broomRise <= 0.f) || !broom_attachment(slot)) return;
    float shaft = .5f*(m->thigh[0]->worldX+m->thigh[1]->worldX);
    for (int i=0; i<count; i+=2) {
        vertices[i] += m->broomExtension*fminf(0.f, vertices[i]-shaft);
        vertices[i+1] += m->broomRise;
    }
}

static spScaleTimeline *fixed_facing_key(const spAnimation *clip, int boneIndex) {
    for (int i=0; i<clip->timelinesCount; ++i) {
        spTimeline *timeline = clip->timelines[i];
        if (timeline->type != SP_TIMELINE_SCALE) continue;
        spScaleTimeline *scale = (spScaleTimeline *)timeline;
        if (scale->boneIndex == boneIndex && scale->framesCount == TRANSLATE_ENTRIES && scale->frames[0] == 0.f)
            return scale;
    }
    return NULL;
}

static void match_seated_facing(Model *m) {
    spBone *facing = spSkeleton_findBone(m->s, "F_All");
    if (!m->sit || !facing) return;
    const spScaleTimeline *idle = fixed_facing_key(m->idle, facing->data->index);
    spScaleTimeline *sit = fixed_facing_key(m->sit, facing->data->index);
    // Angelina's Sit starts with the whole rig mirrored relative to Relax.
    // The desktop handles facing, so keep the idle reflection through release.
    if (idle && sit && idle->frames[1] * sit->frames[1] < 0.f)
        spScaleTimeline_setFrame(sit, 0, 0.f, copysignf(sit->frames[1], idle->frames[1]), sit->frames[2]);
}

static void bind_arm_reflections(Model *m, spAnimation *clip) {
    if (!clip) return;
    for (int i = 0; i < clip->timelinesCount; ++i) {
        spTimeline *timeline = clip->timelines[i];
        if (timeline->type != SP_TIMELINE_SHEAR) continue;
        spShearTimeline *shear = (spShearTimeline*)timeline;
        spBone *bone = m->s->bones[shear->boneIndex];
        if (shear->frames[0] != 0.f || (!descends_from(bone, m->arm[0]) && !descends_from(bone, m->arm[1])))
            continue;
        // Some clips encode a fixed reflection as a half turn of just the
        // Y axis. Normal Spine shear mixing passes through zero area. The
        // equivalent signed scale uses Spine's reflection-aware scale mix.
        float turn = copysignf(180.f, shear->frames[2]);
        int reflected = 1;
        for (int key = 2; key < shear->framesCount; key += TRANSLATE_ENTRIES) {
            if (fabsf(shear->frames[key]-turn) > .01f) { reflected = 0; break; }
        }
        if (!reflected) continue;
        for (int j = 0; j < clip->timelinesCount; ++j) {
            if (clip->timelines[j]->type != SP_TIMELINE_SCALE) continue;
            spScaleTimeline *scale = (spScaleTimeline*)clip->timelines[j];
            if (scale->boneIndex != shear->boneIndex || scale->frames[0] != 0.f) continue;
            for (int key = 2; key < shear->framesCount; key += TRANSLATE_ENTRIES) shear->frames[key] -= turn;
            for (int key = 2; key < scale->framesCount; key += TRANSLATE_ENTRIES) scale->frames[key] *= -1.f;
            break;
        }
    }
}

static void bind_greeting_sides(Model *m) {
    // The idle pose is the reference for depth. Walk and idle can briefly
    // cross the shoulder pivots during a blend. Do not swap sides there.
    spAnimation_apply(m->idle, m->s, -1.f, 0.f, 0, NULL, NULL, 1.f,
                      SP_MIX_BLEND_REPLACE, SP_MIX_DIRECTION_IN);
    spSkeleton_updateWorldTransform(m->s);
    m->greetingForward = m->armCount == 1 ? 0 : m->arm[1]->worldX > m->arm[0]->worldX;
    for (int i = 0; i < 2; ++i)
        for (int joint = 0; joint < 3; ++joint) m->greetingTurn[i][joint] = NAN;
    spSkeleton_setToSetupPose(m->s);
}

static void bind_mouth_rest(Model *m);

// Match rig.py. One bit per visible segment, never per draw pass: a slot
// belongs to exactly one set even if attachment changes during the action.
enum {
    PART_UPPER = 1, PART_FORE = 2, PART_PALM = 4,
    PART_THIGH = 1 << 6, PART_FOOT = 1 << 8,
    PART_HEAD = 1 << 12, PART_BODY = 1 << 13,
    PART_TENZIN_FEET = 1 << 14, PART_TENZIN_BODY = 1 << 15,
    PART_TENZIN = PART_TENZIN_BODY | PART_TENZIN_FEET
};

void model_set_tenzin_visible(Model *m, int visible) {
    m->separateTenzin = !visible;
}

// Keep sampling SilverAsh's wing animation when Tenzin leaves. Omit him
// from the normal draw pass and hit mask, but allow isolated bird layers.
static int visible_parts(Model *m, int parts) {
    return m->separateTenzin && (parts & ~PART_TENZIN) ? parts & ~PART_TENZIN : parts;
}

static int arm_parts(int side) {
    return (PART_UPPER | PART_FORE | PART_PALM) << (3*side);
}

static void bind_slot_parts(Model *m) {
    int hasTenzin = spSkeleton_findSlot(m->s, "C_Bird_Body") != NULL;
    // Long hair, flags and tails can be parented to the head but painted
    // behind the shoulders. Only the face and its foreground layers should
    // occlude the other character's wrapping hand.
    int face = 0;
    for (int i=0; i<m->s->slotsCount; ++i) {
        spSlot *slot = m->s->slots[i];
        const char *name = slot->data->name;
        if (!strcmp(name, "F_Face") || !strcmp(name, "F_Head") ||
            !strcmp(name, m->expressionSet ? m->expressionSet->head : m->head->data->name)) {
            face = i;
            break;
        }
    }
    for (int i=0; i<m->s->slotsCount; ++i) {
        spSlot *slot = m->s->slots[i];
        int layer = m->greetingLayer[i];
        const char *name = slot->data->name;
        int leg = m->legGroup[slot->bone->data->index];
        // Clipped eyes may precede the face. Some skins bind the entire
        // face or individual bangs to a sibling bone instead of the head.
        int feature = layer == 3 && ((m->facePart && m->facePart[i]) || strstr(name, "Sclera"));
        if (layer == 0 && !strncmp(name, "F_", 2) && !strstr(name, "Sheep"))
            feature = strstr(name, "Eye") || strstr(name, "Mouth");
        int hair = i >= face && !strncmp(name, "F_", 2) && (strstr(name, "Hair") || strstr(name, "Bang")) &&
                   !strstr(name, "Back_Hair") && !strstr(name, "Hair_Back");
        if (hasTenzin && !strncmp(name, "C_", 2) && strstr(name, "Bird") && strcmp(name, "C_BirdPerch")) {
            m->slotPart[i] = strstr(name, "BirdLeg") ? PART_TENZIN_FEET : PART_TENZIN_BODY;
        } else if (layer == 1 || layer == 2) {
            int side = layer-1;
            int part;
            if (slot == m->glove[side] || descends_from(slot->bone, m->hand[side]) ||
                strstr(name, "_Hand") || strstr(name, "_Fin") || strstr(name, "_Palm"))
                part = PART_PALM;
            else if (descends_from(slot->bone, m->forearm[side]) || strstr(name, "Forearm"))
                part = PART_FORE;
            else part = PART_UPPER;
            m->slotPart[i] = part << (side*3);
        } else if (feature || hair || !strcmp(name, "F_Face") || !strcmp(name, "F_Head") ||
                   (layer == 3 && i >= face && !strstr(name, "Hair")))
            m->slotPart[i] = PART_HEAD;
        else if (slot == m->shoe[0] || slot == m->shoe[1])
            m->slotPart[i] = PART_FOOT << (slot == m->shoe[0] ? 0 : 3);
        else if (leg) m->slotPart[i] = PART_THIGH << (leg-1);
        else m->slotPart[i] = PART_BODY;
    }
}

static int blink_slot(const Model *m, int index) {
    const char *name = m->s->slots[index]->data->name;
    // A rider's blink must never restore the hidden mount's eye attachment.
    if (m->onFoot && !strncmp(name, "F_Sheep_", 8)) return 0;
    // Muelsyse's face-side meshes key the skin over the eyelid along with
    // the eye layers. Preserve their matching deformation.
    return m->facePart[index] == EYELID || !strcmp(name, "F_Face_L") || !strcmp(name, "F_Face_R");
}

static int blink_bone(const Model *m, int index) {
    const spBone *bone = m->s->bones[index];
    // Some rigs put part of the eye on a shared head ancestor.
    if (descends_from(m->head, bone) || !strcmp(bone->data->name, "F_Head") ||
        !strcmp(bone->data->name, "F_Face")) return 0;
    // Passenger's rig uses these separate eyelid bones to cover the pupils.
    if ((!strcmp(bone->data->name, "F_Head_a2") || !strcmp(bone->data->name, "F_Head_a3")) &&
        spSkeleton_findSlot(m->s, "F_Face_Default_e")) return 1;
    for (int i = 0; i < m->s->slotsCount; ++i)
        if (m->s->slots[i]->bone == bone && blink_slot(m, i)) return 1;
    char name[96];
    snprintf(name, sizeof(name), "%s", bone->data->name);
    for (char *c = name; *c; ++c) *c = (char)tolower((unsigned char)*c);
    return (strstr(name, "eye") && !strstr(name, "brow") && !strstr(name, "eyebow")) || strstr(name, "pupil");
}

int model_bind_blink(Model *m, float start, float closed, float end) {
    const spAnimation *clip = m->idle;
    if (!m->variant || start < 0.f || start >= closed || closed >= end || end > clip->duration)
        return 0;
    const spTimeline **tracks = calloc(clip->timelinesCount, sizeof(*tracks));
    if (!tracks) return 0;
    unsigned char *bones = calloc(m->s->bonesCount, 1);
    if (!bones) {
        free(tracks);
        return 0;
    }
    int count = 0;
    for (int i = 0; i < clip->timelinesCount; ++i) {
        const spTimeline *track = clip->timelines[i];
        int slot = -1, bone = -1;
        switch (track->type) {
            case SP_TIMELINE_ATTACHMENT: slot = ((const spAttachmentTimeline*)track)->slotIndex; break;
            case SP_TIMELINE_COLOR: slot = ((const spColorTimeline*)track)->slotIndex; break;
            case SP_TIMELINE_TWOCOLOR: slot = ((const spTwoColorTimeline*)track)->slotIndex; break;
            case SP_TIMELINE_DEFORM: slot = ((const spDeformTimeline*)track)->slotIndex; break;
            case SP_TIMELINE_ROTATE:
            case SP_TIMELINE_TRANSLATE:
            case SP_TIMELINE_SCALE:
            case SP_TIMELINE_SHEAR: bone = ((const spBaseTimeline*)track)->boneIndex; break;
            default: break;
        }
        if (slot >= 0 && blink_slot(m, slot)) {
            tracks[count++] = track;
        } else if (bone >= 0 && blink_bone(m, bone)) {
            tracks[count++] = track;
            bones[bone] = 1;
        }
    }
    for (int i = 0; i < m->s->bonesCount; ++i) {
        const spBone *parent = m->s->bones[i]->parent;
        if (parent && bones[parent->data->index]) bones[i] = 1;
    }
    free(m->blinkTracks);
    free(m->blinkBones);
    m->blinkTracks = tracks;
    m->blinkBones = bones;
    m->blinkTracksCount = count;
    m->blinkStart = start;
    m->blinkClosed = closed;
    m->blinkEnd = end;
    return count;
}

// The mascot switches a matched pair of regions for the eyes and mouth.
static void mascot_face(Model *m, int pose) {
    char eyes[] = "F_EMO1", mouth[] = "F_Face1";
    eyes[sizeof(eyes)-2] = mouth[sizeof(mouth)-2] = (char)('0' + pose);
    spSkeleton_setAttachment(m->s, "F_EMO1", eyes);
    spSkeleton_setAttachment(m->s, "F_Face1", mouth);
}

void model_blink(Model *m, float closure, int opening) {
    if (closure <= 0.f) return;
    if (m->mascotEyes) {
        if (closure >= .58f) mascot_face(m, 7);
        return;
    }
    // These outfits have no blink in Relax. Their Sleep attachments cover
    // several independent iris, lash and highlight slots.
    if (m->separateLids && !m->blinkTracksCount) {
        if (closure < .58f) return;
        for (int j=0; j<m->s->slotsCount; ++j)
            if (m->facePart[j] == EYELID) spSlot_setAttachment(m->s->slots[j], NULL);
        if (m->phoneHand) spSkeleton_setAttachment(m->s, "F_Eye", "F_Eye_3");
        else {
            spSkeleton_setAttachment(m->s, "F_Eye_L_Off", "F_Eye_L_Off");
            spSkeleton_setAttachment(m->s, "F_Eye_R_Off", "F_Eye_R_Off");
        }
        return;
    }
    if (m->amiyaEyes) {
        // Amiya has one attachment for both eyes. The two seam-free steps
        // are the half-open and closed poses in her own atlas.
        spAttachment *lid = m->amiyaLids[closure >= .88f];
        if (closure >= .32f && lid) spSlot_setAttachment(m->amiyaEyes, lid);
        return;
    }
    if (!m->blinkTracksCount) return;
    float edge = opening ? m->blinkEnd : m->blinkStart;
    float time = edge + (m->blinkClosed-edge)*closure;
    for (int i = 0; i < m->blinkTracksCount; ++i)
        spTimeline_apply(m->blinkTracks[i], m->s, -1.f, time, NULL, NULL, 1.f,
                         SP_MIX_BLEND_SETUP, SP_MIX_DIRECTION_IN);
    // Mouth, limbs, and procedural contact matrices have already been posed.
    // Refresh only the eye controllers changed by the eyelid clip.
    for (int i = 0; i < m->s->bonesCount; ++i)
        if (m->blinkBones[i] && m->s->bones[i]->active) spBone_updateWorldTransform(m->s->bones[i]);
}

static Model *read_model(const char *atlas, int atlasLength, const unsigned char *skel, int skelLength) {
    Model *m = calloc(1, sizeof(Model));
    if (!m) return NULL;
    m->clipper = spSkeletonClipping_create();
    if (!m->clipper) goto failed;
    m->atlas = spAtlas_create(atlas, atlasLength, "", NULL);
    if (!m->atlas) goto failed;
    // Texas's Epoque outfit uses Spine 3.8 JSON in place of binary data.
    if (skelLength > 1 && skel[0] == '{' && skel[1] == '"') {
        char *text = malloc((size_t)skelLength + 1);
        if (!text) goto failed;
        memcpy(text, skel, skelLength);
        text[skelLength] = '\0';
        spSkeletonJson *reader = spSkeletonJson_create(m->atlas);
        m->data = spSkeletonJson_readSkeletonData(reader, text);
        if (!m->data) fprintf(stderr, "%s\n", reader->error);
        spSkeletonJson_dispose(reader);
        free(text);
    } else {
        spSkeletonBinary *reader = spSkeletonBinary_create(m->atlas);
        m->data = spSkeletonBinary_readSkeletonData(reader, skel, skelLength);
        if (!m->data) fprintf(stderr, "%s\n", reader->error);
        spSkeletonBinary_dispose(reader);
    }
    if (!m->data) goto failed;
    m->s = spSkeleton_create(m->data);
    m->mix = spAnimationStateData_create(m->data);
    m->mix->defaultMix = 0.26f;
    m->state = spAnimationState_create(m->mix);
    // Size the shared mesh scratch space for all attachments of the default skin.
    int capacity = 8, hasClipping = 0;
    const spSkinEntry *entry = spSkin_getAttachments(m->data->defaultSkin);
    for (; entry; entry = entry->next) {
        if (entry->attachment->type == SP_ATTACHMENT_MESH) {
            int n = ((spMeshAttachment*)entry->attachment)->super.worldVerticesLength;
            if (n > capacity) capacity = n;
        }
        if (entry->attachment->type == SP_ATTACHMENT_CLIPPING) hasClipping = 1;
    }
    if (hasClipping) {
        m->clipSource = calloc(m->s->slotsCount, sizeof(*m->clipSource));
        if (!m->clipSource) goto failed;
    }
    m->vertices = calloc(capacity, sizeof(float));
    if (!m->vertices) goto failed;
    m->slotPart = calloc(m->s->slotsCount, sizeof(*m->slotPart));
    if (!m->slotPart) goto failed;
    return m;
failed:
    model_close(m);
    return NULL;
}

// Summons use authored tracks without an operator's gait or arm constraints.
Model *model_open_token(const char *atlas, int atlasLength, const unsigned char *skel, int skelLength) {
    Model *m = read_model(atlas, atlasLength, skel, skelLength);
    if (m) {
        for (int i = 0; i < m->s->slotsCount; ++i) m->slotPart[i] = PART_BODY;
    }
    return m;
}

float model_sample_token(Model *m, const char *name, float time, int loop) {
    spAnimation *animation = spSkeletonData_findAnimation(m->data, name);
    if (!animation) return -1.f;
    spSkeleton_setToSetupPose(m->s);
    spAnimation_apply(animation, m->s, -1.f, time, loop, NULL, NULL, 1.f, SP_MIX_BLEND_SETUP, SP_MIX_DIRECTION_IN);
    spSkeleton_updateWorldTransform(m->s);
    return animation->duration;
}

Model *model_open(const char *atlas, int atlasLength, const unsigned char *skel, int skelLength,
                  const char *const *bindings, const float *gait, int keepAuthoredPose, int raiseDanceArm) {
    Model *m = read_model(atlas, atlasLength, skel, skelLength);
    if (!m) return NULL;
    m->keepAuthoredPose = keepAuthoredPose;
    m->raiseDanceArm = raiseDanceArm;
    if (bindings) {
        if (!bind_variant(m, bindings)) goto failed;
    } else {
        m->amiyaMouth = spSkeleton_findSlot(m->s, "F_Mouth");
        m->amiyaEyes = spSkeleton_findSlot(m->s, "F_Eye");
        m->amiyaLids[0] = spSkeleton_getAttachmentForSlotName(m->s, "F_Eye", "F_Eye_2");
        m->amiyaLids[1] = spSkeleton_getAttachmentForSlotName(m->s, "F_Eye", "F_Eye_3");
        m->waist = spSkeleton_findBone(m->s, "F_Waist");
        if (!m->waist) goto failed;
        for (int i = 0; i < 2; ++i) {
            m->shoe[i] = spSkeleton_findSlot(m->s, i ? "F_R_Foot" : "F_L_Foot");
            m->toeIK[i] = spSkeleton_findIkConstraint(m->s, i ? "F_R_foot" : "F_L_foot");
            m->ankleIK[i] = spSkeleton_findIkConstraint(m->s, i ? "F_R_leg" : "F_L_leg");
            if (!m->shoe[i] || !m->toeIK[i] || !m->ankleIK[i]) goto failed;
            const char *hand = i ? "F_R_Hand" : "F_L_Hand";
            m->hand[i] = spSkeleton_findBone(m->s, hand);
            m->glove[i] = spSkeleton_findSlot(m->s, hand);
            m->arm[i] = spSkeleton_findBone(m->s, i ? "F_R_Arm" : "F_L_Arm");
            m->forearm[i] = spSkeleton_findBone(m->s, i ? "F_R_Forearm" : "F_L_Forearm");
            if (!m->hand[i] || !m->arm[i] || !m->forearm[i] || !m->glove[i]) goto failed;
        }
        m->walk = spSkeletonData_findAnimation(m->data, "Move");
        m->idle = spSkeletonData_findAnimation(m->data, "Relax");
    }
    m->halo = spSkeleton_findSlot(m->s, "F_Halo");
    m->armCount = m->hand[0] == m->hand[1] ? 1 : 2;
    m->sit = spSkeletonData_findAnimation(m->data, "Sit");
    if (!m->vertices || !m->idle || !m->walk || !bind_legs(m, gait, bindings)) goto failed;
    // A rider's own feet sit above the floor. The mounts disappear for
    // the seated clip, where the original boots become the support again.
    if (m->keepAuthoredPose) {
        if (spSkeleton_findSlot(m->s, "F_Bike_Tyre_A")) {
            m->ground[0] = spSkeleton_findSlot(m->s, "F_Bike_Tyre_A");
            m->ground[1] = spSkeleton_findSlot(m->s, "F_Bike_Tyre_B");
            m->phoneHand = spSkeleton_findSlot(m->s, "F_L_Hand_6");
            m->handlebarHand = spSkeleton_findSlot(m->s, "F_L_Hand");
        } else if (spSkeleton_findSlot(m->s, "F_Sheep_Leg_A_02")) {
            m->ground[0] = spSkeleton_findSlot(m->s, "F_Sheep_Leg_A_02");
            m->ground[1] = spSkeleton_findSlot(m->s, "F_Sheep_Leg_B_02");
            m->ground[2] = spSkeleton_findSlot(m->s, "F_Sheep_Leg_C_01");
            m->ground[3] = spSkeleton_findSlot(m->s, "F_Sheep_Leg_D_02");
            m->onFoot = m->sit ? spSkeletonData_findAnimation(m->data, "Special") : NULL;
            for (int i = 0; i < 2; ++i) {
                m->ankleIK[i] = spSkeleton_findIkConstraint(m->s, i ? "F_R_Foot_IK_01" : "F_L_Foot_IK_01");
                if (!m->ankleIK[i] || !m->ankleIK[i]->target || !m->ankleIK[i]->target->parent)
                    m->onFoot = NULL;
            }
        } else if (spSkeleton_findSlot(m->s, "F_Chair_16")) {
            m->ground[0] = spSkeleton_findSlot(m->s, "F_Chair_16");
            m->ground[1] = spSkeleton_findSlot(m->s, "F_Chair_13");
            m->ground[2] = spSkeleton_findSlot(m->s, "F_Chair_14");
        } else if (spSkeleton_findSlot(m->s, "F_Chair_011")) {
            // U-Official's four casters support both Move and Relax.
            m->ground[0] = spSkeleton_findSlot(m->s, "F_Chair_09");
            m->ground[1] = spSkeleton_findSlot(m->s, "F_Chair_011");
            m->ground[2] = spSkeleton_findSlot(m->s, "F_Chair_012");
            m->ground[3] = spSkeleton_findSlot(m->s, "F_Chair_013");
            m->streamMouth = spSkeleton_findSlot(m->s, "F_Mouth_02");
        } else if (m->idle == m->sit && spSkeleton_findSlot(m->s, "F_PomuPomuPurin_C_01")) {
            // The live-only outfit uses Sit's upper body over planted legs.
            m->standingStreamer = 1;
            m->streamMouth = spSkeleton_findSlot(m->s, "F_Mouth_04");
            if (!m->streamMouth) goto failed;
            m->s->y = 87.f;
            // The small shoulder ornament has its own mouth and eye tracks.
            for (int j = 0; j < m->s->slotsCount; ++j)
                if (!strncmp(m->s->slots[j]->data->name, "PomuPomuPurin_", 14))
                    m->facePart[j] = FACE_NONE;
        }
    }
    match_seated_facing(m);
    if (bindings && *bindings[BIND_HEAD]) {
        m->head = spSkeleton_findBone(m->s, bindings[BIND_HEAD]);
    } else {
        m->head = spSkeleton_findBone(m->s, "F_Head");
        if (!m->head) m->head = spSkeleton_findBone(m->s, "F_Head_B");
    }
    if (!m->head || !m->head->parent || !m->head->parent->parent) goto failed;
    // Include sleeves, individual fingers and accessories parented to a hand.
    // Cache layer membership by slot index; Spine may change the draw order.
    m->greetingOrder = calloc(m->s->slotsCount, sizeof(*m->greetingOrder));
    m->greetingLayer = calloc(m->s->slotsCount, sizeof(*m->greetingLayer));
    if (!m->greetingOrder || !m->greetingLayer) goto failed;
    // Kal'tsit and Blaze have hair covering both hands. Eyjafjalla's braid
    // hides only the near one, and Lappland's hair hides only the far one.
    int bothHands = spSkeleton_findSlot(m->s, "F_Palm_L") || spSkeleton_findSlot(m->s, "F_L_Handring");
    m->armOverHair = bothHands || spSkeleton_findSlot(m->s, "F_M_Coat_D");
    m->wideGreeting = bothHands || spSkeleton_findSlot(m->s, "F_R_Arm_Deco");
    if (m->streamMouth) {
        m->armOverHair = 2;
        m->wideGreeting = 1;
    }
    // Centres of the painted elbow caps and cuff in their own bone spaces.
    static const SleeveSeam texas = {0, 23.7f, 13.f, 21.5f, 4.4f, 41.7f, 1.5f};
    static const SleeveSeam hellagur = {1, 37.8f, 2.f, 8.4f, -1.5f, 53.5f, 3.5f};
    if (!strcmp(m->glove[0]->data->name, "F_Hand_L_II_E")) m->seam = &texas;
    if (!strcmp(m->glove[1]->data->name, "F_R_Palm") &&
        !strcmp(m->arm[1]->data->name, "F_R_Forearm")) m->seam = &hellagur;
    for (int i = 0; i < m->s->slotsCount; ++i) {
        spSlot *slot = m->s->slots[i];
        for (spBone *b = slot->bone; b; b = b->parent) {
            if (b == m->head) { m->greetingLayer[i] = 3; break; }
            if (b == m->arm[0] || slot == m->glove[0]) { m->greetingLayer[i] = 1; break; }
            if (b == m->arm[1] || slot == m->glove[1]) { m->greetingLayer[i] = 2; break; }
        }
    }
    // Texas's far palm and sleeve are authored below the entire torso.
    // Reveal the cuff above the waist while keeping the chest and near arm in front.
    if (!strcmp(m->glove[1]->data->name, "F_R_Hand_II_F")) {
        m->coatArmAnchor = spSkeleton_findSlot(m->s, "F_Chest");
        if (m->coatArmAnchor) {
            m->coatArmOrder = calloc(m->s->slotsCount, sizeof(*m->coatArmOrder));
            if (!m->coatArmOrder) goto failed;
        }
    }
    m->chest = m->head->parent;
    m->tail = spSkeleton_findBone(m->s, "F_Tail");
    if (!m->tail) m->tail = spSkeleton_findBone(m->s, "F_Tail_1");
    if (!m->tail) m->tail = spSkeleton_findBone(m->s, "F_Tail_01");
    if (m->armCount == 1) {
        // Both roster bindings refer to the same wrist. Use the shoulder's
        // side of the chest in the authored pose, before any procedural lean.
        spSkeleton_updateWorldTransform(m->s);
        m->singleArmOutward = m->arm[0]->worldX >= m->chest->worldX ? 1.f : -1.f;
    }
    m->danceProps = calloc(m->s->slotsCount, sizeof(*m->danceProps));
    if (!m->danceProps) goto failed;
    int weaponPack = spSkeleton_findSlot(m->s, "F_WeaponBox") != NULL;
    // Keep dance-only slots after the clipboard and before props that fade.
    for (int group=1; group<=3; ++group) {
        for (int i=0; i<m->s->slotsCount; ++i) {
            spSlot *slot = m->s->slots[i];
            if (dance_prop(slot, weaponPack) == group) m->danceProps[m->freePropStart++] = slot;
        }
        if (group == 1) m->weaponCount = m->freePropStart;
        if (group == 2) m->propCount = m->freePropStart;
    }
    // Fade stationary props when the hands leave their authored grip.
    // Hellagur also has an extra painted hand behind the bouquet.
    spBone *bag = spSkeleton_findSlot(m->s, "C_Buy_C") ? spSkeleton_findBone(m->s, "C_Bag") : NULL;
    spBone *tripod = spSkeleton_findSlot(m->s, "C_Telescope") ? spSkeleton_findBone(m->s, "C_Stand") : NULL;
    spBone *flowers = spSkeleton_findBone(m->s, "F_L_Flower_Aa");
    spBone *extraHand = flowers ? spSkeleton_findBone(m->s, "F_L_Hand_A") : NULL;
    for (int i=0; i<m->s->slotsCount; ++i) {
        spSlot *slot = m->s->slots[i];
        if ((lute_slot(slot) || (bag && descends_from(slot->bone, bag)) || (tripod && descends_from(slot->bone, tripod)) ||
             (flowers && descends_from(slot->bone, flowers)) || (extraHand && descends_from(slot->bone, extraHand)))
             && !dance_prop(slot, weaponPack))
            m->danceProps[m->freePropStart + m->freePropCount++] = slot;
    }
    m->clipboard = spSkeleton_findSlot(m->s, "B_Board");
    // This head and sleeve layering is authored for Muelsyse's rig.
    if (m->clipboard) m->napeFace = spSkeleton_findSlot(m->s, "F_Face");
    m->smileSlot = spSkeleton_findSlot(m->s, "F_S_Mouth");
    if (m->smileSlot) m->smileMouth = spSkeleton_getAttachmentForSlotName(m->s, "F_S_Mouth", "F_S_Mouth");
    // Platinum has separate slots for open, smiling and closed eyes.
    if (!m->smileSlot) {
        m->smileSlot = spSkeleton_findSlot(m->s, "F_dayan");
        if (m->smileSlot) m->smileMouth = spSkeleton_getAttachmentForSlotName(m->s, "F_xi", "F_xi");
    }
    for (size_t i = 0; i < sizeof(expressionSets)/sizeof(expressionSets[0]); ++i) {
        const ExpressionSet *set = &expressionSets[i];
        m->expressionSlot = spSkeleton_findSlot(m->s, set->slot);
        if (!m->expressionSlot) continue;
        m->expressionSet = set;
        m->smileSlot = m->expressionSlot;
        m->smileMouth = spSkeleton_getAttachmentForSlotName(m->s, set->slot, set->poses[1]);
        break;
    }
    if (m->variant) {
        m->mascotEyes = spSkeleton_findSlot(m->s, "F_EMO1");
        m->separateLids = m->phoneHand ||
            (!strcmp(m->glove[0]->data->name, "C_Hand_De") &&
             spSkeleton_findSlot(m->s, "F_Eye_L_Off") && spSkeleton_findSlot(m->s, "F_Eye_R_Off"));
    }
    m->lowerBack = m->chest->parent;
    if (m->variant) {
        const char *waist = bindings[BIND_WAIST];
        m->waist = spSkeleton_findBone(m->s, *waist ? waist : "F_Waist");
        if (!m->waist && !*waist) m->waist = m->thigh[0]->parent;
        if (!m->waist || !m->waist->parent) goto failed;
        // On Talulah the bone named waist only bends the upper body. Her
        // torso and both thighs meet one joint lower, at the true pelvis.
        if (m->armCount == 1 && m->waist->parent == m->thigh[0]->parent)
            m->waist = m->waist->parent;
        // Bind the two leg constraints by their ankle targets. Tooth Fairy's
        // first two IK constraints control facial details instead of legs.
        if (!strcmp(waist, "z_shenti") || !strcmp(waist, "305301_liqun") ||
            !strcmp(waist, "306601_z_shangshen")) {
            for (int i = 0; i < 2; ++i) {
                spIkConstraint *ik = spSkeleton_findIkConstraint(m->s, m->ankle[i]->data->name);
                if (!ik || ik->bonesCount != 2 || ik->bones[0] != m->thigh[i] ||
                    ik->bones[1] != m->shin[i] || ik->target != m->ankle[i]) goto failed;
                m->ankleIK[i] = ik;
            }
            m->mirroredGait = 1;
        }
    }
    bind_arm_reflections(m, m->walk);
    bind_arm_reflections(m, m->idle);
    bind_arm_reflections(m, m->sit);
    bind_greeting_sides(m);
    bind_mouth_rest(m);
    bind_slot_parts(m);
    spAnimationState_setAnimation(m->state, 0, m->walk, 1)->timeScale = m->walkRate;
    return m;
failed:
    model_close(m);
    return NULL;
}

void model_motion(Model *m, int motion) {
    m->perchDuration = 0.f;
    m->blendingFootworkArms = 0;
    for (int arm=0; arm<2; ++arm) m->perchArmTurn[arm][0] = m->perchArmTurn[arm][1] = NAN;
    for (int arm=0; arm<2; ++arm) m->stageArmTurn[arm][0] = m->stageArmTurn[arm][1] = NAN;
    for (int arm=0; arm<2; ++arm)
        for (int move=0; move<2; ++move)
            m->softArmTurn[arm][move][0] = m->softArmTurn[arm][move][1] = NAN;
    m->resting = motion == 2;
    spTrackEntry *current = spAnimationState_getCurrent(m->state, 0);
    spAnimation *next = motion == 1 ? m->walk : m->resting && m->sit ? m->sit : m->idle;
    if (current && current->animation == next) return;
    // Sonetto's profile walk flips the pelvis and both IK targets while
    // swapping the leg meshes. Blending separates the shoes from the shins.
    if (m->mirroredGait) spAnimationState_clearTrack(m->state, 0);
    // Blend out the last grounded pose without advancing the walk cycle in air.
    else if (current && current->animation == m->walk) current->timeScale = 0.f;
    spTrackEntry *entry = spAnimationState_setAnimation(m->state, 0, next, 1);
    if (next == m->walk) entry->timeScale = m->walkRate;
}

float model_walk_phase(Model *m) {
    spTrackEntry *entry = spAnimationState_getCurrent(m->state, 0);
    if (!entry || entry->animation != m->walk || m->walk->duration <= 0) return 0;
    return fmodf(entry->trackTime / m->walk->duration, 1.f);
}

void model_set_walk_phase(Model *m, float phase) {
    spTrackEntry *entry = spAnimationState_getCurrent(m->state, 0);
    if (entry && entry->animation == m->walk) entry->trackTime = phase * m->walk->duration;
}

static int geometry(spSlot *slot, float *v, const float **uv, const unsigned short **tri, int *count) {
    static const unsigned short quad[] = {0,1,2,2,3,0};
    spAttachment *a = slot->attachment;
    if (!a) return 0;
    if (a->type == SP_ATTACHMENT_REGION) {
        spRegionAttachment *r = (spRegionAttachment*)a;
        spRegionAttachment_computeWorldVertices(r, slot->bone, v, 0, 2);
        *uv = r->uvs; *tri = quad; *count = 6;
        return 8;
    }
    if (a->type == SP_ATTACHMENT_MESH) {
        spMeshAttachment *mesh = (spMeshAttachment*)a;
        int n = mesh->super.worldVerticesLength;
        spVertexAttachment_computeWorldVertices(&mesh->super, slot, 0, n, v, 0, 2);
        *uv = mesh->uvs; *tri = mesh->triangles; *count = mesh->trianglesCount;
        return n;
    }
    return 0;
}

// A shared cape can be weighted to the torso and both wrists. Rotating
// individual bones cannot untangle it without also moving the hands.
int model_bind_drape(Model *m, const char *slotName, const char *anchorName) {
    spSlot *slot = spSkeleton_findSlot(m->s, slotName);
    spBone *anchor = *anchorName ? spSkeleton_findBone(m->s, anchorName) : m->chest;
    if (!slot || !anchor || !m->chest) return 0;
    if (!m->drapeBySlot) {
        m->drapeBySlot = calloc(m->s->slotsCount, sizeof(*m->drapeBySlot));
        if (!m->drapeBySlot) return 0;
    }
    int index = slot->data->index;
    if (m->drapeBySlot[index]) return 0;
    int capacity = 8;
    for (const spSkinEntry *e = spSkin_getAttachments(m->data->defaultSkin); e; e = e->next) {
        if (e->slotIndex != index || e->attachment->type != SP_ATTACHMENT_MESH) continue;
        int n = ((spMeshAttachment*)e->attachment)->super.worldVerticesLength;
        if (n > capacity) capacity = n;
    }
    Drape *panel = calloc(1, sizeof(*panel) + capacity*sizeof(float));
    if (!panel) return 0;
    panel->slot = slot;
    panel->anchor = anchor;
    panel->next = m->drapes;
    m->drapes = m->drapeBySlot[index] = panel;
    // Torso panels keep their authored depth even when an arm comes forward.
    if (anchor == m->chest && m->greetingLayer) {
        m->greetingLayer[index] = 0;
        m->slotPart[index] = PART_BODY;
    }
    return 1;
}

static void capture_drapes(Model *m) {
    if (!m->drapes) return;
    m->clothAxisX = m->chest->a;
    m->clothAxisY = m->chest->c;
    for (Drape *p = m->drapes; p; p = p->next) {
        p->attachment = p->slot->attachment;
        p->x = p->anchor->worldX;
        p->y = p->anchor->worldY;
        p->length = geometry(p->slot, p->vertices, &p->uv, &p->tri, &p->count);
    }
}

// When the two painted elbow caps separate, close the gap without moving
// the shoulder, cuff or solved hand. Preserve the sleeve width across its axis.
static void close_sleeve_seam(Model *m, spSlot *slot, float *v, int n) {
    const SleeveSeam *s = m->seam;
    if (!s || !n) return;
    spBone *a = m->arm[s->side], *b = m->forearm[s->side];
    int upper = slot->bone == a;
    if (!upper && slot->bone != b) return;
    float ax, ay, bx, by;
    spBone_localToWorld(a, s->upperX, s->upperY, &ax, &ay);
    spBone_localToWorld(b, s->lowerX, s->lowerY, &bx, &by);
    float dx = bx-ax, dy = by-ay, d = hypotf(dx, dy);
    if (d <= 22.f) return;
    float x = a->worldX, y = a->worldY;
    if (!upper) spBone_localToWorld(b, s->cuffX, s->cuffY, &x, &y);
    float ux = (upper ? ax : bx)-x, uy = (upper ? ay : by)-y, len = hypotf(ux, uy);
    if (len < .01f) return;
    float weight = (1.f-22.f/d)*(upper ? .62f : -.38f);
    float tx = ux+weight*dx, ty = uy+weight*dy, target = hypotf(tx, ty);
    if (target < .01f) return;
    ux /= len; uy /= len;
    for (int j = 0; j < n; j += 2) {
        float px = v[j]-x, py = v[j+1]-y;
        float along = (px*ux+py*uy)/len, across = (py*ux-px*uy)/target;
        v[j] = x+along*tx-across*ty;
        v[j+1] = y+along*ty+across*tx;
    }
}

// Both rasterizers, arm overlays and their crop rectangles use this pose.
// Follow translations at the fastening, but rotate the hanging material
// with the trunk. Normalizing removes shear and stretch from the arm IK.
static int posed_geometry(Model *m, spSlot *slot, float *v, const float **uv,
                          const unsigned short **tri, int *count) {
    Drape *p = m->drapeBySlot ? m->drapeBySlot[slot->data->index] : NULL;
    if (!p || !p->length || p->attachment != slot->attachment) {
        int n = geometry(slot, v, uv, tri, count);
        close_sleeve_seam(m, slot, v, n);
        return n;
    }
    *uv = p->uv; *tri = p->tri; *count = p->count;
    if (p->x == p->anchor->worldX && p->y == p->anchor->worldY &&
        m->clothAxisX == m->chest->a && m->clothAxisY == m->chest->c) {
        memcpy(v, p->vertices, p->length*sizeof(*v));
        return p->length;
    }
    float c = m->clothAxisX*m->chest->a + m->clothAxisY*m->chest->c;
    float s = m->clothAxisX*m->chest->c - m->clothAxisY*m->chest->a;
    float length = hypotf(c, s);
    if (length < .00001f) { c = 1.f; s = 0.f; }
    else { c /= length; s /= length; }
    for (int i = 0; i < p->length; i += 2) {
        float x = p->vertices[i]-p->x, y = p->vertices[i+1]-p->y;
        v[i] = p->anchor->worldX + c*x - s*y;
        v[i+1] = p->anchor->worldY + s*x + c*y;
    }
    return p->length;
}

// Some skins display F_Face through a differently named slot, and others
// paint the face on F_Head itself. Use the active drawing in both cases.
void model_head_bounds(Model *m, float *bounds) {
    float left=FLT_MAX, right=-FLT_MAX, top=-FLT_MAX, bottom=FLT_MAX;
    for (int i=0; i<m->s->slotsCount; ++i) {
        spSlot *slot=m->s->slots[i];
        if (!slot->attachment || !slot->bone->active || slot->color.a < .05f) continue;
        const char *name=slot->attachment->name;
        int mainHeadSlot = m->expressionSet ? !strcmp(name, m->expressionSet->head) :
                           slot->bone == m->head && !strcmp(slot->data->name, m->head->data->name);
        if (!mainHeadSlot && strcmp(name,"F_Face") && strcmp(name,"F_Head") && strncmp(name,"F_Head_",7) &&
            strncmp(name,"F_Horn",6) && strncmp(name,"F_L_Horn",8) && strncmp(name,"F_R_Horn",8) &&
            strncmp(name,"F_L_Ear",7) && strncmp(name,"F_R_Ear",7) && strncmp(name,"F_Ear_",6) &&
            strcmp(name,"F_Hair_100")) continue;
        const float *uv; const unsigned short *tri; int count;
        int n=geometry(slot,m->vertices,&uv,&tri,&count);
        for (int j=0; j<n; j+=2) {
            left=fminf(left,m->vertices[j]); right=fmaxf(right,m->vertices[j]);
            top=fmaxf(top,m->vertices[j+1]); bottom=fminf(bottom,m->vertices[j+1]);
        }
    }
    bounds[0]=left==FLT_MAX ? m->head->worldX : left;
    bounds[1]=top==-FLT_MAX ? m->head->worldY : top;
    bounds[2]=right==-FLT_MAX ? m->head->worldX : right;
    bounds[3]=bottom==FLT_MAX ? m->head->worldY : bottom;
}

static int mouth_attachment_center(Model *m, float *point) {
    // Follow the foremost visible mouth after animation attachment swaps.
    for (int i=m->s->slotsCount-1; i>=0; --i) {
        spSlot *slot = m->s->drawOrder[i];
        if (slot != m->amiyaMouth && (!m->facePart || m->facePart[slot->data->index] != MOUTH)) continue;
        if (!slot->bone->active || slot->color.a < .05f) continue;
        const float *uv; const unsigned short *tri; int count;
        int n = geometry(slot, m->vertices, &uv, &tri, &count);
        if (!n) continue;
        float x = 0.f, y = 0.f;
        for (int j=0; j<n; j+=2) { x += m->vertices[j]; y += m->vertices[j+1]; }
        point[0] = x/(n/2);
        point[1] = y/(n/2);
        return 1;
    }
    return 0;
}

static void bind_mouth_rest(Model *m) {
    spSkeleton_updateWorldTransform(m->s);
    float point[2];
    if (!mouth_attachment_center(m, point)) {
        // Whole-head artwork: calibrate on the upright head once, then let
        // the head bone carry the point through leans and rotations.
        float bounds[4];
        model_head_bounds(m, bounds);
        point[0] = bounds[0] + .62f*(bounds[2]-bounds[0]);
        point[1] = bounds[3] + .17f*(bounds[1]-bounds[3]);
    }
    spBone_worldToLocal(m->head, point[0], point[1], &m->mouthRest[0], &m->mouthRest[1]);
}

int model_mouth(Model *m, float *point) {
    if (mouth_attachment_center(m, point)) return 1;
    spBone_localToWorld(m->head, m->mouthRest[0], m->mouthRest[1], &point[0], &point[1]);
    return 0;
}

// Report the animated attachment bounds in model coordinates, even when unlit.
int model_halo(Model *m, int mode, float *bounds) {
    m->haloMode = mode;
    if (!m->halo || !m->halo->bone->active || !m->halo->attachment) return 0;
    const float *uv;
    const unsigned short *tri;
    int count, n = geometry(m->halo, m->vertices, &uv, &tri, &count);
    if (!n) return 0;
    bounds[0] = bounds[2] = m->vertices[0];
    bounds[1] = bounds[3] = m->vertices[1];
    for (int i = 2; i < n; i += 2) {
        bounds[0] = fminf(bounds[0], m->vertices[i]);
        bounds[1] = fminf(bounds[1], m->vertices[i+1]);
        bounds[2] = fmaxf(bounds[2], m->vertices[i]);
        bounds[3] = fmaxf(bounds[3], m->vertices[i+1]);
    }
    return 1;
}

// Leave the costume, ribbons and small sewn-on decorations on the model.
static void hide_studio_scenery(Model *m) {
    for (int i = 0; i < m->s->slotsCount; ++i) {
        spSlot *slot = m->s->slots[i];
        const char *name = slot->data->name;
        if (!strncmp(name, "F_Balloon_", 10) || !strncmp(name, "F_Cloud_", 8) ||
            !strncmp(name, "F_Bird_", 7) || !strncmp(name, "F_Hamster_", 10))
            spSlot_setAttachment(slot, NULL);
    }
}

// Measure visible walking and resting poses. Several exports have empty
// setup bounds or include hidden props far outside the character.
void model_layout(Model *m, float *out) {
    float extentX = 1.f, top = 1.f;
    spAnimation *clips[] = {m->walk, m->idle};
    for (int clip = 0; clip < 2; clip++) {
        for (int frame = 0; frame < 16; frame++) {
            spSkeleton_setToSetupPose(m->s);
            spAnimation_apply(clips[clip], m->s, -1.f, clips[clip]->duration*frame/16.f,
                              0, NULL, NULL, 1.f, SP_MIX_BLEND_REPLACE, SP_MIX_DIRECTION_IN);
            if (m->standingStreamer) hide_studio_scenery(m);
            spSkeleton_updateWorldTransform(m->s);
            for (int j = 0; j < m->s->slotsCount; j++) {
                spSlot *slot = m->s->slots[j];
                if (slot->color.a < .02f || !slot->bone->active) continue;
                const float *uv; const unsigned short *tri; int count;
                int n = geometry(slot, m->vertices, &uv, &tri, &count);
                for (int k = 0; k < n; k += 2) {
                    extentX = fmaxf(extentX, fabsf(m->vertices[k]));
                    top = fmaxf(top, m->vertices[k+1]);
                }
            }

        }
    }
    spSkeleton_setToSetupPose(m->s);
    spSkeleton_updateWorldTransform(m->s);
    out[0] = extentX; out[1] = top;
}

// A hidden glove controller can park offscreen while its cuff stays visible.
static int use_cuff(Model *m, int side) {
    spBone *wrist = m->hand[side], *elbow = m->forearm[side];
    if (wrist == elbow) return 1;
    return !m->glove[side]->attachment && elbow->data->length > 0.f &&
           hypotf(wrist->x, wrist->y) > 2.f * elbow->data->length;
}

void model_palm(Model *m, int side, float *out) {
    if (m->arm[side] == m->hand[side]) {
        spBone *arm = m->arm[side];
        spBone_localToWorld(arm, arm->data->length, 0, out, out+1);
        return;
    }
    const float *uv; const unsigned short *tri; int count;
    int n = geometry(m->glove[side], m->vertices, &uv, &tri, &count);
    if (!n || m->glove[side]->color.a < .05f) {
        if (use_cuff(m, side))
            spBone_localToWorld(m->forearm[side], m->forearm[side]->data->length, 0, out, out+1);
        else {
            out[0] = m->hand[side]->worldX; out[1] = m->hand[side]->worldY;
        }
        return;
    }
    out[0] = out[1] = 0;
    for (int j = 0; j < n; j += 2) {
        out[0] += m->vertices[j]; out[1] += m->vertices[j+1];
    }
    out[0] /= n/2; out[1] /= n/2;
}

enum Grip { HAND, CHEST, LEG };

void model_shoulder(Model *m, int side, float *out) {
    out[0] = m->arm[side]->worldX;
    out[1] = m->arm[side]->worldY;
}

void model_elbow(Model *m, int side, float *out) {
    out[0] = m->forearm[side]->worldX;
    out[1] = m->forearm[side]->worldY;
}

float model_arm_span(Model *m, int side) {
    const spBone *shoulder = m->arm[side], *elbow = m->forearm[side];
    float palm[2];
    model_palm(m, side, palm);
    return hypotf(elbow->worldX-shoulder->worldX, elbow->worldY-shoulder->worldY)
         + hypotf(palm[0]-elbow->worldX, palm[1]-elbow->worldY);
}

static int shaft_height(const float *vertices, const unsigned short *tri, int count, float x, float *y) {
    float low = FLT_MAX, high = -FLT_MAX;
    for (int i=0; i<count; i+=3) {
        for (int edge=0; edge<3; ++edge) {
            const float *a = vertices+2*tri[i+edge], *b = vertices+2*tri[i+(edge+1)%3];
            float dx = b[0]-a[0];
            if (x < fminf(a[0], b[0]) || x > fmaxf(a[0], b[0]) || fabsf(dx) < .001f) continue;
            float py = a[1]+(b[1]-a[1])*(x-a[0])/dx;
            low = fminf(low, py);
            high = fmaxf(high, py);
        }
    }
    if (low == FLT_MAX) return 0;
    *y = .5f*(low+high);
    return 1;
}

int model_broom_grip(Model *m, int *hand, float *point) {
    if (m->broom <= 0.f) return 0;
    int side = m->greetingForward;
    spBone *shoulder = m->arm[side];
    float palm[2];
    model_palm(m, side, palm);
    float span = model_arm_span(m, side);
    for (int i=0; i<m->weaponCount; ++i) {
        spSlot *slot = m->danceProps[i];
        if (!slot->attachment || strcmp(slot->attachment->name, "F_Wepaon_A")) continue;
        const float *uv; const unsigned short *tri; int triangles;
        if (!geometry(slot, m->vertices, &uv, &tri, &triangles)) continue;
        for (int step=0; step<4; ++step) {
            float x = palm[0]+(.16f-.035f*step)*span, y;
            if (!shaft_height(m->vertices, tri, triangles, x, &y)) continue;
            float horizontal = x-shoulder->worldX, reach = .97f*span;
            if (fabsf(horizontal) >= reach) continue;
            float up = shoulder->worldY-sqrtf(reach*reach-horizontal*horizontal)-y;
            if (up > .30f*span) continue;
            // Raise the shaft into reach and let the rear seat follow it.
            m->broomRise = fmaxf(0.f, up)*m->broom;
            *hand = side;
            point[0] = x; point[1] = y+m->broomRise; point[2] = m->broomRise;
            return 1;
        }
    }
    return 0;
}

void model_grip(Model *m, int grip, int side, float *out) {
    if (grip == HAND) {
        model_palm(m, side, out);
        return;
    }
    spBone *a = grip == CHEST ? m->chest : m->shin[side];
    spBone *b = grip == CHEST ? m->head : m->ankle[side];
    float t = grip == CHEST ? .45f : .72f;
    out[0] = a->worldX + (b->worldX-a->worldX)*t;
    out[1] = a->worldY + (b->worldY-a->worldY)*t;
}

// Rotate a joint until its child points along the suspension line. Working
// in parent space also handles the rig's nonuniform and reflected transforms.
static void aim_segment_continuous(Model *m, spBone *joint, spBone *child, float dx, float dy,
                                   float weight, float *previous) {
    if (joint == child) return;
    float px, py, tx, ty, originX, originY;
    float x, y;
    if (child) { x = child->worldX; y = child->worldY; }
    else spBone_localToWorld(joint, joint->data->length, 0, &x, &y);
    spBone_worldToLocal(joint->parent, x, y, &px, &py);
    // Transform constraints may translate the shoulder after its local pose.
    // Measure both headings from the pivot that was actually drawn.
    spBone_worldToLocal(joint->parent, joint->worldX, joint->worldY, &originX, &originY);
    spBone_worldToLocal(joint->parent, joint->worldX + dx, joint->worldY + dy, &tx, &ty);
    float angle = atan2f(ty - originY, tx - originX) - atan2f(py - originY, px - originX);
    float degrees = remainderf(angle * 57.29578f, 360.f);
    if (previous) {
        if (isfinite(*previous)) degrees = *previous + remainderf(degrees-*previous,360.f);
        *previous = degrees;
    }
    joint->rotation += weight*degrees;
    spSkeleton_updateWorldTransform(m->s);
}

static void aim_segment(Model *m, spBone *joint, spBone *child, float dx, float dy, float weight) {
    aim_segment_continuous(m,joint,child,dx,dy,weight,NULL);
}

// Move the existing foot targets, so the original rig chooses the knee bend
// and keeps the shoe attached to the shin through pickup and touchdown.
static void offset_world(spBone *b, float dx, float dy) {
    spBone_worldToLocal(b->parent, b->worldX + dx, b->worldY + dy, &b->x, &b->y);
}

static void pose_legs(Model *m, float air, float lag, float impact, int side) {
    if (air < .001f && impact < .001f) return;
    offset_world(m->waist, 0, -26.f * impact);
    for (int i = 0; i < 2; i++) {
        spBone *toe = m->toeIK[i]->target;
        float trailing = i == side ? 1.f : .64f;
        // At rest the ankles hang below the hips. The toe target sits
        // forward of the ankle in this rig.
        float restX = m->ankleIK[i]->bones[0]->worldX + 15.f + (i ? -6.f : 6.f);
        float dx = restX - toe->worldX - lag * 54.f * trailing;
        float dy = (i == side ? 10.f : 1.f) + fabsf(lag) * 18.f * trailing;
        offset_world(toe, dx * air, dy * air);
        toe->rotation += air * (12.f + lag * 16.f * trailing);
        float blend = fmaxf(air, impact);
        m->toeIK[i]->mix += (1.f - m->toeIK[i]->mix) * blend;
        m->ankleIK[i]->mix += (1.f - m->ankleIK[i]->mix) * blend;
    }
    spSkeleton_updateWorldTransform(m->s);
}

float model_walk_speed(Model *m) {
    return m->walkRate * m->cycles * m->stride / m->walk->duration;
}

static float turn_toward(float dx, float dy, float tx, float ty) {
    return atan2f(dx * ty - dy * tx, dx * tx + dy * ty) * 57.29578f;
}

typedef struct {
    float fromX, fromY, toX, toY, sine, cosine, degrees;
} JointMotion;

static JointMotion joint_motion(spBone *b, float x, float y, float degrees) {
    float radians = degrees * .017453293f;
    return (JointMotion){b->worldX, b->worldY, x, y, sinf(radians), cosf(radians), degrees};
}

static void apply_joint_motion(spBone *bone, JointMotion motion) {
    float x = bone->worldX-motion.fromX, y = bone->worldY-motion.fromY;
    CONST_CAST(float, bone->worldX) = motion.toX+motion.cosine*x-motion.sine*y;
    CONST_CAST(float, bone->worldY) = motion.toY+motion.sine*x+motion.cosine*y;
    spBone_rotateWorld(bone, motion.degrees);
}

static void extend_sleeve(spBone *bone, float x, float y, float axisX, float axisY, float extension) {
    // Extend existing fabric along the limb to maintain seam overlap at a bent joint.
    float length = hypotf(axisX, axisY);
    if (length < .001f) return;
    float ux = axisX/length, uy = axisY/length;
    float along = (bone->worldX-x)*ux + (bone->worldY-y)*uy;
    float xCol = bone->a*ux + bone->c*uy, yCol = bone->b*ux + bone->d*uy;
    CONST_CAST(float, bone->worldX) += extension*ux*along;
    CONST_CAST(float, bone->worldY) += extension*uy*along;
    CONST_CAST(float, bone->a) += extension*ux*xCol;
    CONST_CAST(float, bone->b) += extension*ux*yCol;
    CONST_CAST(float, bone->c) += extension*uy*xCol;
    CONST_CAST(float, bone->d) += extension*uy*yCol;
}

// Rotate complete segments of the solved arm, including extra cuff joints
// and fingers with special Spine inherit modes.
static JointMotion turn_arm(Model *m, int side, float upperTurn, float foreTurn,
                            spBone *wrist, float wristTurn, float overlap) {
    spBone *arm = m->arm[side], *elbow = m->forearm[side];
    JointMotion upper = joint_motion(arm, arm->worldX, arm->worldY, upperTurn);
    float dx = elbow->worldX-upper.fromX, dy = elbow->worldY-upper.fromY;
    JointMotion fore = joint_motion(elbow, upper.toX+upper.cosine*dx-upper.sine*dy,
                                  upper.toY+upper.sine*dx+upper.cosine*dy, foreTurn);
    JointMotion hand = fore;
    if (wrist) {
        dx = wrist->worldX-fore.fromX;
        dy = wrist->worldY-fore.fromY;
        hand = joint_motion(wrist, fore.toX+fore.cosine*dx-fore.sine*dy,
                            fore.toY+fore.sine*dx+fore.cosine*dy, foreTurn+wristTurn);
    }
    for (int i = 0; i < m->s->bonesCount; ++i) {
        spBone *bone = m->s->bones[i];
        if (wrist && descends_from(bone, wrist)) {
            apply_joint_motion(bone, hand);
        } else if (descends_from(bone, elbow)) {
            apply_joint_motion(bone, fore);
            if (wrist && overlap > 0.f) {
                // Keep the cuff on the wrist and give the sleeve enough
                // fabric to fold back over the elbow as the arm bends.
                float x = hand.toX-fore.toX, y = hand.toY-fore.toY;
                extend_sleeve(bone, hand.toX, hand.toY, x, y, 1.35f*overlap);
            }
        } else if (descends_from(bone, arm)) {
            apply_joint_motion(bone, upper);
            if (overlap > 0.f)
                extend_sleeve(bone, upper.toX, upper.toY, fore.toX-upper.toX, fore.toY-upper.toY, overlap);
        }
    }
    return fore;
}

// The pelvis keeps its handedness even at full knee extension, where the
// current leg has no reliable bend sign. Qt mirrors the whole pose later.
static float knee_direction(const Model *m, int i) {
    if (!m->mirroredGait) return 1.f;
    const spBone *p = m->waist;
    // Spine signs the thigh-to-shin turn. Our cross product uses ankle then knee.
    float bend = m->ankleIK[i]->data->bendDirection;
    return p->a*p->d - p->b*p->c < 0.f ? bend : -bend;
}

// Direct joint turns and partial blends can cross the straight-leg limit
// even with the correct IK target. Reflect only the knee about the hip-ankle
// line, preserving both segment lengths and the entire boot transform.
static void constrain_knee(Model *m, int i) {
    if (!m->mirroredGait) return;
    spBone *hip = m->thigh[i], *knee = m->shin[i], *ankle = m->ankle[i];
    float dx = ankle->worldX-hip->worldX, dy = ankle->worldY-hip->worldY;
    float x = knee->worldX-hip->worldX, y = knee->worldY-hip->worldY;
    float cross = dx*y - dy*x, length2 = dx*dx + dy*dy;
    if (knee_direction(m, i)*cross >= 0.f || length2 < 1e-6f) return;
    float kx = x + 2.f*dy*cross/length2, ky = y - 2.f*dx*cross/length2;
    JointMotion thigh = joint_motion(hip, hip->worldX, hip->worldY, turn_toward(x, y, kx, ky));
    JointMotion shin = joint_motion(knee, hip->worldX+kx, hip->worldY+ky,
                                    turn_toward(dx-x, dy-y, dx-kx, dy-ky));
    for (int j = 0; j < m->s->bonesCount; ++j) {
        int segment = m->legGroup[j] - 3*i;
        if (segment == 1) apply_joint_motion(m->s->bones[j], thigh);
        if (segment == 2) apply_joint_motion(m->s->bones[j], shin);
    }
}

// Apply absolute world-space turns while carrying each segment to its new joint.
static void rotate_leg(Model *m, int i, float hipTurn, float shinTurn, float shoeTurn) {
    spBone *hip = m->thigh[i], *knee = m->shin[i], *shoe = m->ankle[i];
    JointMotion motion[3];
    motion[0] = joint_motion(hip, hip->worldX, hip->worldY, hipTurn);
    JointMotion h = motion[0];
    float kx = knee->worldX-h.fromX, ky = knee->worldY-h.fromY;
    motion[1] = joint_motion(knee, h.toX+h.cosine*kx-h.sine*ky, h.toY+h.sine*kx+h.cosine*ky,
                             shinTurn);
    JointMotion k = motion[1];
    float ax = shoe->worldX-k.fromX, ay = shoe->worldY-k.fromY;
    motion[2] = joint_motion(shoe, k.toX+k.cosine*ax-k.sine*ay, k.toY+k.sine*ax+k.cosine*ay,
                             shoeTurn);
    for (int j = 0; j < m->s->bonesCount; j++) {
        int segment = (int)m->legGroup[j] - 3*i - 1;
        if (segment < 0 || segment > 2) continue;
        apply_joint_motion(m->s->bones[j], motion[segment]);
    }
    constrain_knee(m, i);
}

void model_rotate_leg(Model *m, int side, float thigh, float shin, float shoe, float weight) {
    rotate_leg(m, side, thigh*weight, shin*weight, shoe*weight);
}

static void leg_headings(Model *m, int i, float bearings[3]) {
    spBone *hip = m->thigh[i], *knee = m->shin[i], *ankle = m->ankle[i];
    bearings[0] = atan2f(knee->worldY-hip->worldY, knee->worldX-hip->worldX)*57.29578f;
    bearings[1] = atan2f(ankle->worldY-knee->worldY, ankle->worldX-knee->worldX)*57.29578f;
    bearings[2] = spBone_getWorldRotationX(m->tread[i]);
}

void model_perch(Model *m, float duration) {
    for (int i=0; i<2; ++i) leg_headings(m, i, m->perchStartLegs[i]);
    model_motion(m, 2);
    m->perchTime = 0.f;
    m->perchDuration = duration;
}

// Solve the two-link leg in world space after the authored Spine constraints.
// Rigidly carry every bone of each segment, including separately rigged soles.
static void solve_ankle_bend(Model *m, int i, float ankleX, float ankleY, float shoeTurn, float mix,
                             float bendSign) {
    spBone *hip = m->thigh[i], *knee = m->shin[i], *shoe = m->ankle[i];
    float dx = ankleX - hip->worldX, dy = ankleY - hip->worldY;
    float distance = hypotf(dx, dy);
    float upper = hypotf(knee->worldX - hip->worldX, knee->worldY - hip->worldY);
    float lower = hypotf(shoe->worldX - knee->worldX, shoe->worldY - knee->worldY);
    if (distance < .001f || upper < .001f || lower < .001f) {
        constrain_knee(m, i);
        return;
    }
    if (m->mirroredGait) bendSign = knee_direction(m, i);
    float ux = dx / distance, uy = dy / distance;
    float reach = fminf(upper + lower, fmaxf(fabsf(upper - lower) + .001f, distance));
    float along = (upper * upper - lower * lower + reach * reach) / (2.f * reach);
    float bend = bendSign*sqrtf(fmaxf(0.f, upper * upper - along * along));
    float thighX = ux * along - uy * bend, thighY = uy * along + ux * bend;
    float hipTurn = turn_toward(knee->worldX-hip->worldX, knee->worldY-hip->worldY, thighX, thighY);
    float shinTurn = turn_toward(shoe->worldX-knee->worldX, shoe->worldY-knee->worldY,
                                 ux*reach-thighX, uy*reach-thighY);
    rotate_leg(m, i, hipTurn*mix, shinTurn*mix, shoeTurn*mix);
}

static void solve_ankle(Model *m, int i, float ankleX, float ankleY, float shoeTurn, float mix) {
    solve_ankle_bend(m, i, ankleX, ankleY, shoeTurn, mix, 1.f);
}

void model_sole_point(Model *m, int side, float *point) {
    Sole sole = m->sole[side];
    spBone_localToWorld(m->tread[side], sole.x, sole.y, point, point+1);
}

static float sole_ankle_goal(Model *m, int side, float x, float y, float pitch, float *ankleGoal) {
    spBone *ankle = m->ankle[side], *tread = m->tread[side];
    float point[2];
    model_sole_point(m, side, point);
    float turn = remainderf(m->sole[side].pitch + pitch - spBone_getWorldRotationX(tread), 360.f);
    float radians = turn*.017453293f, c = cosf(radians), s = sinf(radians);
    float dx = point[0]-ankle->worldX, dy = point[1]-ankle->worldY;
    ankleGoal[0] = x-(c*dx-s*dy);
    ankleGoal[1] = y-(s*dx+c*dy);
    return turn;
}

float model_sole_support_drop(Model *m, int side, float x, float y, float pitch, float upX, float upY) {
    float goal[2];
    sole_ankle_goal(m, side, x, y, pitch, goal);
    const spBone *hip = m->thigh[side], *knee = m->shin[side], *ankle = m->ankle[side];
    float length = hypotf(knee->worldX-hip->worldX, knee->worldY-hip->worldY)
                 + hypotf(ankle->worldX-knee->worldX, ankle->worldY-knee->worldY);
    float dx = goal[0]-hip->worldX, dy = goal[1]-hip->worldY;
    float across = dx*upY-dy*upX;
    float below = -(dx*upX+dy*upY);
    return fmaxf(0.f, below-sqrtf(fmaxf(0.f, length*length-across*across)));
}

void model_aim_sole(Model *m, int side, float x, float y, float pitch, float weight) {
    float goal[2];
    float turn = sole_ankle_goal(m, side, x, y, pitch, goal);
    solve_ankle(m, side, goal[0], goal[1], turn, weight);
}

void model_crouch(Model *m, float depth) {
    float ankles[2][2], bend[2];
    for (int side = 0; side < 2; ++side) {
        const spBone *hip = m->thigh[side], *knee = m->shin[side], *ankle = m->ankle[side];
        ankles[side][0] = ankle->worldX;
        ankles[side][1] = ankle->worldY;
        float cross = (ankle->worldX-hip->worldX)*(knee->worldY-hip->worldY)
                    - (ankle->worldY-hip->worldY)*(knee->worldX-hip->worldX);
        bend[side] = copysignf(1.f, cross);
        depth = fminf(depth, .75f*(hip->worldY-ankle->worldY));
    }
    if (depth <= 0.f) return;
    for (int i = 0; i < m->s->bonesCount; ++i) {
        spBone *bone = m->s->bones[i];
        if (m->legGroup[i] || descends_from(bone, m->waist)) {
            CONST_CAST(float, bone->worldY) -= depth;
            CONST_CAST(int, bone->appliedValid) = 0;
        }
    }
    for (int side = 0; side < 2; ++side)
        solve_ankle_bend(m, side, ankles[side][0], ankles[side][1], 0.f, 1.f, bend[side]);
}

void model_rotate_joint(Model *m, int joint, float degrees) {
    spBone *pivot = joint == 0 ? m->head : joint == 1 ? m->chest : joint == 2 ? m->waist : m->tail;
    if (!pivot) return;
    JointMotion motion = joint_motion(pivot, pivot->worldX, pivot->worldY, degrees);
    // Sonetto's boot controllers are siblings of the pelvis. Carry them
    // with it so the hip, knee and visible ankle stay on the same chain.
    int carryFeet = m->mirroredGait && descends_from(m->waist, pivot);
    for (int i = 0; i < m->s->bonesCount; ++i) {
        spBone *bone = m->s->bones[i];
        if ((carryFeet && m->legGroup[i]) || descends_from(bone, pivot)) apply_joint_motion(bone, motion);
    }
}

static void plant_shoe(Model *m, int i, float relativePhase, float contact) {
    spBone *shoe = m->ankle[i];
    spBone *tread = m->tread[i];
    Sole sole = m->sole[i];
    float x, y;
    spBone_localToWorld(tread, sole.x, sole.y, &x, &y);
    float tilt = remainderf(spBone_getWorldRotationX(tread) - sole.pitch, 360.f);
    float shoeTurn = -tilt * contact;
    float angle = shoeTurn * .017453293f;
    float ox = x-shoe->worldX, oy = y-shoe->worldY;
    float plantedX = sole.anchor - m->stride * relativePhase;
    float swing = fmaxf(0.f, -cosf(6.2831853f * relativePhase));
    float clearance = swing*swing*(4.f + fmaxf(0.f, y-m->floor));
    float ankleX = x + (plantedX-x)*contact - (cosf(angle)*ox - sinf(angle)*oy);
    float ankleY = m->floor + clearance - (sinf(angle)*ox + cosf(angle)*oy);

    solve_ankle(m, i, ankleX, ankleY, shoeTurn, m->walkMix);
}

static float sample_stride(Model *m) {
    spTrackEntry *entry = spAnimationState_getCurrent(m->state, 0);
    float mix = entry->mixingFrom && entry->mixDuration > 0
        ? fminf(1.f, entry->mixTime / entry->mixDuration) : 1.f;
    if (entry->animation != m->walk) {
        entry = entry->mixingFrom;
        mix = 1.f - mix;
    }
    m->walkMix = entry && entry->animation == m->walk ? mix : 0.f;
    if (m->walkMix <= 0.f) return 0.f;

    float phase = m->cycles * spTrackEntry_getAnimationTime(entry) / entry->animation->duration;
    float left = phase - m->leftPhase;
    float t = fminf(1.f, fmaxf(0.f, .5f + 1.7f*cosf(6.2831853f*left)));
    m->leftSupport = t*t*(3.f-2.f*t);
    return left;
}

static void settle_walk_feet(Model *m, float left) {
    if (m->standingStreamer) {
        // Sit tucks one thigh behind the other. Restore the spacing from
        // Special and solve both legs against the floor as the torso sways.
        for (int i = 0; i < m->s->bonesCount; ++i) {
            int group = m->legGroup[i];
            if (group) CONST_CAST(float, m->s->bones[i]->worldX) += group <= 3 ? -18.f : 20.f;
        }
        for (int side = 0; side < 2; ++side)
            model_aim_sole(m, side, m->sole[side].anchor, m->floor, 0.f, 1.f);
        m->leftSupport = .5f;
        return;
    }
    // Skipping and gliding clips already supply their airborne poses.
    // Keep the walking floor fixed while Spine animates both legs.
    if (m->keepAuthoredPose || m->walkMix <= 0.f) return;
    for (int i = 0; i < 2; i++) {
        float contact = i ? 1.f-m->leftSupport : m->leftSupport;
        plant_shoe(m, i, remainderf(left-.5f*i, 1.f), contact);
    }
}

void model_support(Model *m, float angle, float *out) {
    float lowest = 0.f;
    float c = cosf(angle), s = sinf(angle);
    for (int i = 0; i < 2; i++) {
        spSlot *shoe = m->shoe[i];
        // Lemuen's feet stay on the footrest. The wheel rims support her
        // moving and idle poses, while Sit swaps in separate boot meshes.
        if (m->keepAuthoredPose && !shoe->attachment) {
            spSlot *rim = spSkeleton_findSlot(m->s, i ? "F_Run_22" : "C_G_1");
            if (rim) {
                spSlot *support = rim->attachment ? rim : spSkeleton_findSlot(m->s, i ? "C_X_7" : "C_X_15");
                if (support && support->attachment) shoe = support;
            }
        }
        const float *uv; const unsigned short *tri; int count;
        int n = geometry(shoe, m->vertices, &uv, &tri, &count);
        float low = shoe->bone->worldY;
        for (int k = 0; k < n; k += 2) {
            float y = c * m->vertices[k + 1] - s * m->vertices[k];
            low = k ? fminf(low, y) : y;
        }
        float x, y;
        spBone_localToWorld(m->tread[i], m->sole[i].x, m->sole[i].y, &x, &y);
        out[i] = c * x + s * y;
        if (i == 0 || low < lowest) lowest = low;
    }
    float left = FLT_MAX, right = -FLT_MAX, bottom = FLT_MAX;
    for (int i = 0; i < 4 && m->ground[i]; ++i) {
        spSlot *support = m->ground[i];
        if (!support->attachment || support->color.a < .05f) continue;
        const float *uv; const unsigned short *tri; int count;
        int n = geometry(support, m->vertices, &uv, &tri, &count);
        for (int k = 0; k < n; k += 2) {
            float x = c*m->vertices[k] + s*m->vertices[k+1];
            left = fminf(left, x);
            right = fmaxf(right, x);
            bottom = fminf(bottom, c*m->vertices[k+1] - s*m->vertices[k]);
        }
    }
    if (m->streamMouth && bottom < FLT_MAX) {
        out[0] = left;
        out[1] = right;
        out[2] = bottom;
        out[3] = .5f;
        return;
    }
    lowest = fminf(lowest, bottom);
    out[2] = lowest + (m->floor - lowest) * m->walkMix;
    out[3] = m->leftSupport;
}

static int arm_joint(const Model *m, int side, const spBone *bone) {
    if (bone == m->arm[side]) return 1;
    if (m->arm[side] == m->hand[side]) return 0;
    // Some wrists sit below a secondary forearm controller with its own IK.
    for (const spBone *joint = m->hand[side]->parent; joint && joint != m->arm[side]; joint = joint->parent)
        if (joint == bone) return 1;
    return 0;
}

static void release_dance_arm_ik(Model *m, float weight) {
    if (weight <= .0001f) return;
    for (int i = 0; i < m->s->ikConstraintsCount; ++i) {
        spIkConstraint *ik = m->s->ikConstraints[i];
        if (ik->mix <= 0.f) continue;
        for (int j = 0; j < ik->bonesCount; ++j) {
            spBone *joint = ik->bones[j];
            int side = arm_joint(m, 0, joint) ? 0 : arm_joint(m, 1, joint) ? 1 : -1;
            if (side < 0) continue;
            if (m->hand[side]->parent == m->forearm[side]) {
                ik->mix *= 1.f-weight;
            } else {
                // Preserve the solved pose before aiming a multi-stage arm.
                // Live idle targets can pull the cuff across the elbow.
                for (int k = 0; k < ik->bonesCount; ++k) {
                    spBone *bone = ik->bones[k];
                    if (!bone->appliedValid) spBone_updateAppliedTransform(bone);
                    bone->x = bone->ax;
                    bone->y = bone->ay;
                    bone->rotation = bone->arotation;
                    bone->scaleX = bone->ascaleX;
                    bone->scaleY = bone->ascaleY;
                    bone->shearX = bone->ashearX;
                    bone->shearY = bone->ashearY;
                }
                ik->mix = 0.f;
            }
            break;
        }
    }
}

static void swing_legs(Model *m, int side, float air, float lag, float impact) {
    for (int i = 0; i < 2; i++) {
        float trailing = i == side ? 1.f : .65f;
        float thigh = air*(i ? -4.f : 4.f) - lag*air*22.f*trailing + impact*12.f;
        float shin = -air*(i == side ? 13.f : 6.f) - impact*24.f;
        if (m->mirroredGait) {
            // rotate_leg takes absolute world turns, not local joint deltas.
            float facing = knee_direction(m, i);
            rotate_leg(m, i, facing*thigh, facing*(thigh+shin), facing*thigh);
        } else {
            m->thigh[i]->rotation += thigh;
            m->shin[i]->rotation += shin;
        }
    }
}

// Use the authored walk on each additional rig. In air, release only IK
// constraints that drive the grabbed arm or the legs, then add the swing.
static void pose_variant(Model *m, int side, float weight, float air, float lag, float impact) {
    for (int i = 0; i < m->s->ikConstraintsCount; i++) {
        spIkConstraint *ik = m->s->ikConstraints[i];
        for (int j = 0; j < ik->bonesCount; j++) {
            spBone *bone = ik->bones[j];
            if (arm_joint(m, side, bone)) {
                ik->mix *= 1.f-weight;
                break;
            }
            if (bone == m->thigh[0] || bone == m->thigh[1] ||
                bone == m->shin[0] || bone == m->shin[1]) {
                if (!m->mirroredGait) ik->mix *= 1.f-fmaxf(air, impact);
                break;
            }
        }
    }
    if (!m->mirroredGait) swing_legs(m, side, air, lag, impact);
    spSkeleton_updateWorldTransform(m->s);
}

typedef struct {
    float upX, upY;
} FaceAxis;

static FaceAxis face_axis(const Model *m) {
    FaceAxis line = {0.f, 1.f};
    if (!m->variant || !m->face) return line;
    float dx = m->head->worldX - m->chest->worldX, dy = m->head->worldY - m->chest->worldY;
    float length = hypotf(dx, dy);
    if (length > .001f) { line.upX = dx/length; line.upY = dy/length; }
    return line;
}

static void expression_vertices(float *v, int n, int part, const Model *m, const FaceAxis *axes) {
    int face = m->face;
    float smile = m->danceSmile;
    if (!face || face == 3 || !n || (part != BROW && part != MOUTH)) return;
    if (face == DANCE_AUTO_FACE) {
        float cx = 0.f, cy = 0.f;
        for (int k=0; k<n; k+=2) { cx += v[k]; cy += v[k+1]; }
        cx /= n/2; cy /= n/2;
        for (int k=0; k<n; k+=2) {
            float up = part == BROW ? 1.6f*smile :
                m->jawOpen*((v[k]-cx)*axes->upX+(v[k+1]-cy)*axes->upY);
            float widen = part == MOUTH ? .22f*smile*((v[k]-cx)*axes->upY-(v[k+1]-cy)*axes->upX) : 0.f;
            v[k] += widen*axes->upY + up*axes->upX;
            v[k+1] += -widen*axes->upX + up*axes->upY;
        }
        return;
    }
    float minY = v[1], maxY = v[1];
    for (int k = 1; k < n; k += 2) {
        minY = fminf(minY, v[k]); maxY = fmaxf(maxY, v[k]);
    }
    float center = (minY + maxY)*.5f;
    float scale = part == MOUTH ? (face == 2 ? 1.6f : face == 8 ? .65f : face == 9 ? 1.85f : .88f) : 1.f;
    float offset = part == BROW ? (face == 2 ? 3.f : face == 8 ? -3.f : face == 9 ? 5.f : -1.f) : 0.f;
    for (int k = 1; k < n; k += 2) v[k] = center + (v[k]-center)*scale + offset;
}

static void pose_face(Model *m, int face) {
    if (m->streamMouth) {
        const char *slot = m->streamMouth->data->name;
        if (face == 2 || face == 8) spSkeleton_setAttachment(m->s, slot, "F_Mouth_03");
        else if (face == 9) spSkeleton_setAttachment(m->s, slot, "F_Mouth_02");
        else if (face == 1 || (face >= 4 && face <= 6))
            spSkeleton_setAttachment(m->s, slot, "F_Mouth_04");
        return;
    }
    if (m->mascotEyes) {
        static const int poses[] = {0, 5, 8, 7, 5, 3, 7, 0, 2, 6};
        if (face > 0 && face < (int)(sizeof(poses)/sizeof(*poses)) && poses[face])
            mascot_face(m, poses[face]);
        return;
    }
    if (m->expressionSet) {
        const ExpressionSet *set = m->expressionSet;
        if (face > 0 && face < (int)(sizeof(set->poses)/sizeof(*set->poses)) && set->poses[face])
            spSkeleton_setAttachment(m->s, set->slot, set->poses[face]);
        return;
    }
    if (face == 8 || face == 9) {
        spSkeleton_setAttachment(m->s, "F_Eyebrow", face == 8 ? "F_Eyebrow_3" : "F_Eyebrow_2");
        spSkeleton_setAttachment(m->s, "F_Mouth", face == 8 ? "F_Mouth" : "F_Mouth_2");
        if (face == 9) spSkeleton_setAttachment(m->s, "F_Eye", "F_Eye_4");
        return;
    }
    // Amiya's automatic expressions share her relaxed brows and smile.
    // The eyes retain their own Spine and blink tracks beneath the smile.
    if (face >= 4 && face <= 6) {
        spSkeleton_setAttachment(m->s, "F_Eyebrow", "F_Eyebrow_4");
        spSkeleton_setAttachment(m->s, "F_Mouth", "F_Mouth_4");
        if (face == 5) spSkeleton_setAttachment(m->s, "F_Eye", "F_Eye_4");
        return;
    }
    static const char *slots[] = {"F_Eyebrow", "F_Mouth"};
    static const char *expressions[][2] = {
        {"F_Eyebrow_4", "F_Mouth_4"},
        {"F_Eyebrow_3", "F_Mouth_2"},
    };
    if (face < 1 || face > 2) return;
    for (int i = 0; i < 2; i++)
        spSkeleton_setAttachment(m->s, slots[i], expressions[face - 1][i]);
}

void model_action_face(Model *m, int face) {
    m->face = face;
    m->danceSmile = face == 1 ? .75f : 0.f;
    if (!m->variant || m->expressionSlot || m->mascotEyes || m->streamMouth) pose_face(m, face);
}

// Sample the live expression after model_step. Preserve painted mouth shapes
// where available and use the head's local axes on single-mouth rigs.
void model_live_face(Model *m, float blink, float smile, float mouth) {
    if (m->streamMouth) {
        const char *shape = mouth > .22f
            ? (smile > .4f || mouth > .7f ? "F_Mouth_04" : "F_Mouth_02")
            : (smile > .4f || m->standingStreamer ? "F_Mouth_01" : "F_Mouth_05");
        spSkeleton_setAttachment(m->s, m->streamMouth->data->name, shape);
        m->danceSmile = m->standingStreamer && mouth <= .22f ? .65f*smile : 0.f;
        m->face = m->danceSmile > 0.f ? DANCE_AUTO_FACE : 0;
    } else if (m->amiyaMouth || m->expressionSlot || m->mascotEyes) {
        model_action_face(m, smile > .4f ? 1 : 0);
        if (m->amiyaMouth && mouth > .25f)
            spSkeleton_setAttachment(m->s, "F_Mouth", "F_Mouth_2");
    } else {
        m->face = DANCE_AUTO_FACE;
        m->danceSmile = smile;
        m->jawOpen = mouth;
    }
    // A zero closure skips the track, leaving an idle blink on screen.
    model_blink(m, fmaxf(.001f, blink), 0);
}

// The exported characters share a head -> chest -> lower trunk chain, but
// some of them also parent the legs to that last bone.
static void bend_joint(spBone *bone, float degrees) {
    spBone *parent = bone->parent;
    float determinant = parent->a*parent->d - parent->b*parent->c;
    bone->rotation += determinant < 0.f ? -degrees : degrees;
}

typedef struct {
    float fold, thigh, shin, arm, forearm, reach;
} FlipPose;

static void pose_trunk(Model *m, const FlipPose *p, float turns[2][2]) {
    bend_joint(m->lowerBack, -.49f*p->fold);
    bend_joint(m->chest, -.37f*p->fold);
    bend_joint(m->head, -.14f*p->fold);
    for (int i = 0; i < 2; i++) {
        if (m->thigh[i]->parent == m->lowerBack)
            bend_joint(m->thigh[i], .49f*p->fold);
    }
    spSkeleton_updateWorldTransform(m->s);
    for (int i = 0; i < m->armCount; i++) {
        float arm = (p->arm + (i ? 3.f : -3.f)) * .017453293f;
        float elbow = p->forearm * .017453293f;
        aim_segment_continuous(m, m->arm[i], m->forearm[i], sinf(arm), -cosf(arm), p->reach,
                               turns ? &turns[i][0] : NULL);
        aim_segment_continuous(m, m->forearm[i], use_cuff(m, i) ? NULL : m->hand[i],
                               sinf(elbow), -cosf(elbow), p->reach, turns ? &turns[i][1] : NULL);
    }
}

// A pose-dependent rotation center keeps the head and knees coming toward
// each other even on the skins with long ears, wings or weapons.
void model_flip_center(Model *m, float *out) {
    spBone *nearHip = m->thigh[0], *farHip = m->thigh[1];
    out[0] = .56f*m->head->worldX + .20f*m->chest->worldX + .12f*(nearHip->worldX + farHip->worldX);
    out[1] = .56f*m->head->worldY + .20f*m->chest->worldY + .12f*(nearHip->worldY + farHip->worldY);
}

// Fallback for a missing seated clip: keep idle motion above the hips.
static void seat_legs(Model *m, float blend) {
    for (int i = 0; i < 2; i++) {
        float facing = knee_direction(m, i);
        spBone *hip = m->thigh[i], *knee = m->shin[i], *ankle = m->ankle[i];
        float thigh = turn_toward(knee->worldX-hip->worldX, knee->worldY-hip->worldY, facing, i ? -.28f : -.12f);
        float shin = turn_toward(ankle->worldX-knee->worldX, ankle->worldY-knee->worldY, facing*(i ? .08f : -.15f), -1.f);
        rotate_leg(m, i, thigh*blend, shin*blend, shin*.26f*blend);
    }
}

void model_hip(Model *m, float *out) {
    out[0] = .5f*(m->thigh[0]->worldX + m->thigh[1]->worldX);
    out[1] = .5f*(m->thigh[0]->worldY + m->thigh[1]->worldY);
}

void model_leg_pivot(Model *m, int side, float *out) {
    out[0] = m->thigh[side]->worldX;
    out[1] = m->thigh[side]->worldY;
}

// The window supports the pelvis. Swing each boot from its own knee without
// displacing the contact point or re-solving the upper-body animation.
void model_seat_swing(Model *m, float swing) {
    for (int i = 0; i < 2; ++i) {
        float kick = (i ? -1.f : 1.f) * swing;
        rotate_leg(m, i, 2.f*kick, 23.f*kick, 17.f*kick);
    }
}

// Distances left, right, above and below the hip across the seated loop.
// Only sampled at model load, so checking a moving window needs no rendering.
void model_seat_bounds(Model *m, float *out) {
    spAnimation *clip = m->sit ? m->sit : m->idle;
    memset(out, 0, 4*sizeof(*out));
    for (int i = 0; i < 16; ++i) {
        spSkeleton_setToSetupPose(m->s);
        spAnimation_apply(clip, m->s, -1.f, clip->duration*i/16.f, 0, NULL, NULL,
                          1.f, SP_MIX_BLEND_REPLACE, SP_MIX_DIRECTION_IN);
        for (int j = 0; j < m->weaponCount; ++j) spSlot_setAttachment(m->danceProps[j], NULL);
        spSkeleton_updateWorldTransform(m->s);
        if (!m->sit) seat_legs(m, 1.f);
        model_seat_swing(m, (i % 3) - 1.f);
        float hip[2];
        model_hip(m, hip);
        for (int j = 0; j < m->s->slotsCount; ++j) {
            spSlot *slot = m->s->slots[j];
            if (slot->color.a < .02f || !slot->bone->active) continue;
            const float *uv; const unsigned short *tri; int count;
            int n = geometry(slot, m->vertices, &uv, &tri, &count);
            for (int k = 0; k < n; k += 2) {
                float x = m->vertices[k] - hip[0], y = m->vertices[k+1] - hip[1];
                out[0] = fmaxf(out[0], -x); out[1] = fmaxf(out[1], x);
                out[2] = fmaxf(out[2], y);  out[3] = fmaxf(out[3], -y);
            }
        }
    }
    spSkeleton_setToSetupPose(m->s);
    spSkeleton_updateWorldTransform(m->s);
}

// Measure once at load time. The six dormitory rigs author their Sit clips
// in different coordinate systems, with some shoes below the model origin.
float model_seated_height(Model *m) {
    spSkeleton_setToSetupPose(m->s);
    spAnimation_apply(m->sit ? m->sit : m->idle, m->s, -1.f, 0.f, 1, NULL, NULL,
                      1.f, SP_MIX_BLEND_REPLACE, SP_MIX_DIRECTION_IN);
    spSkeleton_updateWorldTransform(m->s);
    if (!m->sit) seat_legs(m, 1.f);
    float hip[2], feet[4];
    for (int i=0; i<2; ++i) leg_headings(m, i, m->seatedLegs[i]);
    model_hip(m, hip);
    model_support(m, 0.f, feet);
    spSkeleton_setToSetupPose(m->s);
    spSkeleton_updateWorldTransform(m->s);
    return hip[1] - feet[2];
}

int model_set_mount_visible(Model *m, int visible, float dt) {
    if (!m->onFoot) return 0;
    spTrackEntry *entry = spAnimationState_getCurrent(m->state, 0);
    // Sit and Move use different origins. Let her stand up before the
    // sheep returns, or it appears to float above her shoulders mid-mix.
    int rising = entry->mixingFrom && entry->mixingFrom->animation == m->sit &&
                 entry->mixTime + dt < entry->mixDuration;
    m->dismounted = !visible || m->resting || rising;
    return !m->dismounted;
}

// Eyjafjalla's Special has a short interval with both feet planted beside
// the sheep. Recenter that pose, leaving her original hair and dress moving.
static void stand_beside_mount(Model *m, float time) {
    spSkeleton_setToSetupPose(m->s);
    spAnimation_apply(m->onFoot, m->s, -1.f, 5.3f + .31f*sinf(1.57f*time), 0, NULL, NULL,
                      1.f, SP_MIX_BLEND_REPLACE, SP_MIX_DIRECTION_IN);
    m->ankleIK[0]->target->parent->x = 0.f;
    // Special tucks both hands behind the apron. Restore the normal sleeve
    // layers so either hand can swing freely and reach a partner.
    memcpy(m->s->drawOrder, m->s->slots, m->s->slotsCount*sizeof(*m->s->drawOrder));
    for (int i = 0; i < 2; ++i) {
        m->arm[i]->rotation += i ? 20.f : -20.f;
        m->forearm[i]->rotation += i ? 12.f : -12.f;
    }
    for (int i = 0; i < m->s->slotsCount; ++i) {
        spSlot *slot = m->s->slots[i];
        const char *name = slot->data->name;
        // The scene has a separate prop layer, including a floating berry.
        if (slot->attachment && (!strncmp(name, "F_Sheep_", 8) || !strncmp(name, "C_", 2)))
            spSlot_setAttachment(slot, NULL);
    }
}

static void walk_on_foot(Model *m, float left) {
    float swing = sinf(6.2831853f*left);
    m->waist->y -= m->walkMix*(5.f + 6.f*swing*swing);
    for (int i = 0; i < 2; ++i) {
        // Slide the planted boot back at desktop speed. Recover its stride
        // in the air with matching endpoint velocities and no heel snap.
        float phase = remainderf(left - .5f*i, 1.f);
        float offset = -phase, lift = 0.f;
        if (fabsf(phase) > .25f) {
            float t = 2.f*(phase + (phase < 0.f ? .75f : -.25f));
            offset = -.25f - .5f*t + t*t*(3.f - 2.f*t);
            lift = sinf(3.14159265f*t);
        }
        spBone *goal = m->ankleIK[i]->target;
        goal->x += m->walkMix*(m->sole[i].anchor + m->stride*offset - m->idleSoleX[i]);
        goal->y += m->walkMix*17.f*lift*lift;
        m->arm[i]->rotation += m->walkMix*(i ? 1.f : -1.f)*(4.f - 16.f*swing);
    }
}

// Calibrate against the standing pose. Bindings called "L" are drawn on
// opposite sides in different exports, and their skeleton origins differ.
void model_dance_style(Model *m, const DanceStyle *style, float unit) {
    m->dance = *style;
    m->danceUnit = unit;
    if (m->onFoot) stand_beside_mount(m, 0.f);
    else {
        spSkeleton_setToSetupPose(m->s);
        spAnimation_apply(m->idle, m->s, -1.f, 0.f, 1, NULL, NULL,
                          1.f, SP_MIX_BLEND_REPLACE, SP_MIX_DIRECTION_IN);
    }
    spSkeleton_updateWorldTransform(m->s);
    for (int i=0; i<2; ++i)
        spBone_localToWorld(m->tread[i], m->sole[i].x, m->sole[i].y, &m->idleSoleX[i], &m->danceFloor[i]);
    m->danceCenter = .5f*(m->idleSoleX[0]+m->idleSoleX[1]);
    m->danceRightFoot = m->idleSoleX[1] > m->idleSoleX[0];
    spSkeleton_setToSetupPose(m->s);
    spSkeleton_updateWorldTransform(m->s);
}

static float ramp(float x);
static void pose_hands_behind_head(Model *m, float mix);

// Foot IK targets move into a different coordinate frame in the Sit clip.
// Interpolating their constraints can turn a shoe through half a circle.
// Keep each segment attached and turn it towards its seated heading instead.
static void blend_perch_legs(Model *m, float dt) {
    m->perchTime += dt;
    if (m->perchTime >= m->perchDuration) {
        m->perchDuration = 0.f;
        return;
    }
    float progress = m->perchTime/m->perchDuration;
    float seated = ramp(progress/.80f);
    // Before returning full control to the running seated clip, ease into
    // its current phase after the Spine mix and the held IK have finished.
    float live = ramp((progress-.80f)/.20f);
    for (int i=0; i<2; ++i) {
        float current[3], turn[3];
        leg_headings(m, i, current);
        for (int j=0; j<3; ++j) {
            float start = m->perchStartLegs[i][j];
            float heading = start + seated*remainderf(m->seatedLegs[i][j]-start, 360.f);
            turn[j] = (1.f-live)*remainderf(heading-current[j], 360.f);
        }
        rotate_leg(m, i, turn[0], turn[1], turn[2]);
    }
}

static float lift_outward(Model *m, int side) {
    if (m->armCount == 1) return m->singleArmOutward;
    return m->arm[side]->worldX > m->arm[1-side]->worldX ? 1.f : -1.f;
}

static float greeting_turn(float x, float y, float targetX, float targetY, float *previous) {
    float turn = turn_toward(x, y, targetX, targetY);
    // Keep the same arc through the entire raise and release. A resting
    // wrist can cross the shortest-angle seam while the overlay is blended.
    if (isfinite(*previous)) turn = *previous + remainderf(turn-*previous, 360.f);
    *previous = turn;
    return turn;
}

// Per-outfit flags: near sleeve above hair, wider arc, both sleeves above hair.
void model_greeting_style(Model *m, int flags) {
    m->armOverHair = flags & 4 ? 2 : flags & 1;
    m->wideGreeting = (flags & 2) != 0;
}

static void pose_greeting(Model *m, float weight) {
    for (int i = 0; i < m->armCount; ++i) {
        float *turn = m->greetingTurn[i];
        if (weight <= .001f) {
            turn[0] = turn[1] = turn[2] = NAN;
            continue;
        }
        spBone *arm = m->arm[i], *elbow = m->forearm[i], *wrist = m->hand[i];
        float outward = m->armCount == 1 ? m->singleArmOutward : i == m->greetingForward ? 1.f : -1.f;
        // The visible palm may be bound to the wrist's parent rather than
        // the wrist marker itself, e.g. when the marker is a finger pivot.
        spBone *palmBone = m->glove[i]->bone;
        if (palmBone != elbow && descends_from(wrist, palmBone) && descends_from(palmBone, elbow))
            wrist = palmBone;
        float wx = wrist->worldX, wy = wrist->worldY;
        int cuff = use_cuff(m, i);
        if (cuff) spBone_localToWorld(elbow, elbow->data->length, 0, &wx, &wy);
        float fx = wx-elbow->worldX, fy = wy-elbow->worldY;
        int draped = m->armOverHair;
        // Keep the near palm clear of the face as it passes over the hair.
        float upperY = draped ? (outward < 0.f ? .46f : .58f) : .42f;
        float lowerX = draped && outward > 0.f ? .56f : .64f;
        if (outward > 0.f && m->wideGreeting) {
            upperY = .26f;
            lowerX = 1.16f;
        }
        if (m->dismounted && !m->resting) {
            upperY = .12f;
            lowerX = 2.f;
        }
        float upper = greeting_turn(elbow->worldX-arm->worldX, elbow->worldY-arm->worldY,
                                   outward, upperY, turn);
        float lower = greeting_turn(fx, fy, lowerX*outward, 1.f, turn+1);
        float hand = 0.f;
        if (m->streamMouth && !m->standingStreamer && i == 1) {
            // The right hand wraps around a knee at rest. Uncurl the wrist
            // together with its ten finger joints when she waves.
            hand = turn_toward(wrist->a, wrist->c, fx, fy);
        } else if (!cuff && descends_from(palmBone, wrist) && m->glove[i]->attachment) {
            float palm[2];
            model_palm(m, i, palm);
            float px = palm[0]-wx, py = palm[1]-wy;
            float confidence = ramp((hypotf(px, py)/fmaxf(1.f, hypotf(fx, fy))-.08f)/.16f);
            if (confidence > 0.f) {
                // Uncurl an idle hand tucked against the chest, with a
                // limited bend at the wrist so glove and cuff still overlap.
                hand = greeting_turn(px, py, fx, fy, turn+2);
                hand = fmaxf(-38.f, fminf(38.f, .75f*hand))*confidence;
            }
        }
        float bend = fabsf(sinf(.008726646f*(lower-upper)));
        turn_arm(m, i, upper*weight, lower*weight, cuff ? NULL : wrist, hand*weight,
                 (.10f+.10f*bend)*weight);
    }
}

// The detached prop uses the same artwork as the skeleton's front board.
int model_clipboard_region(Model *m, int *out) {
    spAtlasRegion *r = m->clipboard ? spAtlas_findRegion(m->atlas, "F_Board") : NULL;
    if (!r) return 0;
    out[0] = r->x;
    out[1] = r->y;
    out[2] = r->rotate ? r->height : r->width;
    out[3] = r->rotate ? r->width : r->height;
    out[4] = r->degrees;
    return 1;
}

static void fade_free_props(Model *m, float weight) {
    for (int j = 0; j < m->freePropCount; ++j)
        m->danceProps[m->freePropStart+j]->color.a *= 1.f-ramp(weight*3.f);
}

void model_step(Model *m, float dt, int side, float weight, float lean,
                float air, float lag, float impact, int face, const FlipPose *flip, float greeting,
                int grip, int costume, int clipboardDropped) {
    for (int i = 0; i < m->armCount; ++i) {
        if (!m->contactAimed[i]) m->contactBend[i] = 0.f;
        m->contactAimed[i] = 0;
    }
    spSkeleton_setToSetupPose(m->s);
    spAnimationState_update(m->state, dt);
    spAnimationState_apply(m->state, m->s);
    if (m->standingStreamer) hide_studio_scenery(m);
    float left = sample_stride(m);
    if (m->dismounted) {
        spTrackEntry *entry = spAnimationState_getCurrent(m->state, 0);
        float seated = m->resting ? 1.f : 0.f;
        if (entry->mixingFrom && entry->mixDuration > 0.f &&
            (m->resting || entry->mixingFrom->animation == m->sit)) {
            float mix = fminf(1.f, entry->mixTime / entry->mixDuration);
            seated = m->resting ? mix : 1.f - mix;
        }
        if (seated < 1.f) {
            stand_beside_mount(m, entry->trackTime);
            if (!m->resting && m->walkMix > 0.f) walk_on_foot(m, left);
            if (seated > 0.f)
                spAnimation_apply(m->sit, m->s, -1.f, m->resting ? entry->trackTime : 0.f, 1,
                                  NULL, NULL, seated, SP_MIX_BLEND_REPLACE, SP_MIX_DIRECTION_IN);
        }
        // During the seat transition the boots still move below the origin.
        if (m->resting || seated > 0.f) m->walkMix = 0.f;
    }
    // Amiya switches forearms when she puts away her phone to ride.
    if (m->phoneHand && m->handlebarHand) {
        spSlot *oldGlove = m->glove[0];
        m->glove[0] = m->phoneHand->attachment ? m->phoneHand : m->handlebarHand;
        m->hand[0] = m->glove[0]->bone;
        m->forearm[0] = m->hand[0]->parent;
        if (oldGlove != m->glove[0]) bind_slot_parts(m);
    }
    for (int j=0; j<m->weaponCount; ++j) {
        spSlot *slot = m->danceProps[j];
        if (m->broom > 0.f && broom_attachment(slot))
            slot->color.a *= m->broom;
        else spSlot_setAttachment(slot, NULL);
    }
    if (clipboardDropped && m->clipboard)
        for (int j=m->weaponCount; j<m->propCount; ++j) spSlot_setAttachment(m->danceProps[j], NULL);
    fade_free_props(m, fmaxf(fmaxf(weight, greeting), flip ? flip->reach : 0.f));
    spSkeleton_updateWorldTransform(m->s);
    capture_drapes(m);
    m->autoDanceFace = face == DANCE_AUTO_FACE;
    m->jawOpen = 0.f;
    m->danceSmile = face == 1 ? .75f : 0.f;
    m->face = m->autoDanceFace ? 0 : face;
    m->danceArmInFront = 0;
    m->clipboardBehindHead = 0;
    float nape = (grip == LEG && m->napeFace && !flip)
        ? weight*ramp((fabsf(lean)-.95f)/1.05f) : 0.f;
    m->handsBehindHead = nape > .35f;
    float handLift = grip == HAND ? weight : 0.f;
    if (m->variant) {
        if (m->expressionSlot || m->mascotEyes || m->streamMouth) pose_face(m, m->face);
        if (weight > .001f || air > .001f || impact > .001f)
            pose_variant(m, side, handLift, air, lag, impact);
    } else {
        pose_legs(m, air, lag, impact, side);
        pose_face(m, m->face);
    }
    m->greeting = greeting;
    float freeArms = grip == HAND ? 0.f : fmaxf(weight, flip ? flip->reach : 0.f);
    if (freeArms > .001f) {
        // Procedural arm directions need both elbows free of idle constraints.
        for (int i = 0; i < m->s->ikConstraintsCount; i++) {
            spIkConstraint *ik = m->s->ikConstraints[i];
            for (int j = 0; j < ik->bonesCount; j++) {
                spBone *b = ik->bones[j];
                if (arm_joint(m, 0, b) || arm_joint(m, 1, b)) {
                    ik->mix *= 1.f - freeArms;
                    break;
                }
            }
        }
        spSkeleton_updateWorldTransform(m->s);
    }
    m->liftedSide = side;
    m->lift = handLift;
    if (handLift > .001f) {
        spBone *arm = m->arm[side], *elbow = m->forearm[side];
        float outward = lift_outward(m, side);
        float dx = outward * (m->armCount == 1 ? .80f : .56f) + lean * .22f;
        // Unwrap the IK angles as the authored sitting clip moves the shoulder
        // through the suspension line. A change from +180 to -180 during a
        // weighted release would swing the hand across the body in one frame.
        float *turn = m->resting ? m->perchArmTurn[side] : NULL;
        aim_segment_continuous(m, arm, elbow, dx, 1.f, weight, turn);
        aim_segment_continuous(m, elbow, use_cuff(m, side) ? NULL : m->hand[side], dx, 1.f,
                               weight, turn ? turn+1 : NULL);
    }
    if (grip != HAND && weight > .001f) {
        // In model space gravity turns with the window as the body tips over.
        float arm = grip == CHEST ? 10.f + lag*12.f : lean*57.29578f;
        FlipPose hang = {(grip == CHEST ? 25.f : 10.f)*weight, 0, 0,
                         arm, arm + (grip == CHEST ? 34.f : 14.f), weight*.90f};
        pose_trunk(m, &hang, m->resting ? m->perchArmTurn : NULL);
    }
    if (!m->sit) {
        m->seatBlend = fmaxf(0.f, fminf(1.f, m->seatBlend + (m->resting ? dt : -dt)/.26f));
        if (m->seatBlend > 0.f) {
            FlipPose rest = {8.f*m->seatBlend, 0, 0, 10.f, 58.f, .65f*m->seatBlend};
            pose_trunk(m, &rest, NULL);
        }
    }
    if (flip) pose_trunk(m, flip, NULL);
    if (nape > .001f) pose_hands_behind_head(m, nape);
    // Independent boot targets must follow the shin. Keep IK engaged until
    // the last Spine update, then swing the entire connected chain.
    if (m->mirroredGait) {
        if (air > .001f || impact > .001f) swing_legs(m, side, air, lag, impact);
        else for (int i = 0; i < 2; ++i) constrain_knee(m, i);
    }
    settle_walk_feet(m, left);
    if (m->seatBlend > 0.f) seat_legs(m, m->seatBlend);
    if ((grip != HAND || costume) && weight > .001f) {
        for (int i = 0; i < 2; i++) {
            float thigh = (i ? 34.f : 22.f) + lag*11.f;
            float shin = (i ? -40.f : -28.f) + lag*14.f;
            float shoeTurn = .34f*shin;
            spBone *hip = m->thigh[i], *knee = m->shin[i], *ankle = m->ankle[i];
            if (grip == LEG && i == side) {
                thigh = turn_toward(knee->worldX-hip->worldX, knee->worldY-hip->worldY, .04f, -1.f);
                shin = turn_toward(ankle->worldX-knee->worldX, ankle->worldY-knee->worldY, .08f, -1.f);
                shoeTurn = .34f*shin;
            } else if (costume) {
                // The whale's long skirt hides the knee. Let the free feet trail
                // below the hem instead of inheriting the donor rig's sideways kick.
                float sway = fmaxf(-1.f, fminf(1.f, lag));
                float soleX, soleY;
                spBone_localToWorld(m->tread[i], m->sole[i].x, m->sole[i].y, &soleX, &soleY);
                thigh = turn_toward(knee->worldX-hip->worldX, knee->worldY-hip->worldY,
                                    (i ? .22f : .10f) - .14f*sway, -1.f);
                shin = turn_toward(ankle->worldX-knee->worldX, ankle->worldY-knee->worldY,
                                   (i ? -.30f : -.08f) - .23f*sway, -1.f);
                shoeTurn = turn_toward(soleX-ankle->worldX, soleY-ankle->worldY,
                                       (i ? -.14f : -.05f) - .18f*sway, -1.f);
            }
            rotate_leg(m, i, thigh*weight, shin*weight, shoeTurn*weight);
        }
    }
    if (flip) {
        for (int i = 0; i < 2; i++)
            rotate_leg(m, i, flip->thigh, flip->shin, .22f*flip->shin);
    }
    if (m->perchDuration > 0.f) blend_perch_legs(m, dt);
    // Apply after the authored constraints and other world-transform updates.
    pose_greeting(m, greeting);
}

// Sample the existing looping rest clip without disturbing the walk/idle track.
// No foot planting, standing expression or blink overlays belong on this pose.
int model_sleep(Model *m, float elapsed) {
    spAnimation *clip = spSkeletonData_findAnimation(m->data, "Sleep");
    if (!clip) clip = spSkeletonData_findAnimation(m->data, "sleep");
    if (!clip) return 0;
    spSkeleton_setToSetupPose(m->s);
    spAnimation_apply(clip, m->s, -1.f, elapsed, 1, NULL, NULL, 1.f,
                      SP_MIX_BLEND_SETUP, SP_MIX_DIRECTION_IN);
    spSkeleton_updateWorldTransform(m->s);
    capture_drapes(m);
    m->face = m->autoDanceFace = m->danceArmInFront = m->clipboardBehindHead = m->handsBehindHead = 0;
    m->greeting = m->lift = m->danceSmile = m->jawOpen = 0.f;
    return 1;
}

static float ramp(float x) {
    x = fmaxf(0.f, fminf(1.f, x));
    return x*x*(3.f-2.f*x);
}

// Aim the visible palm, which can sit off the wrist bone or on a sleeve cuff.
// Hold the forward arm toward the stage; fold the other elbow around the nape.
static void reach_palm(float dx, float dy, float upperLength, float foreLength, float bend,
                       float *upperAngle, float *foreAngle) {
    float reach = fminf(upperLength+foreLength, fmaxf(fabsf(upperLength-foreLength)+.001f,hypotf(dx,dy)));
    float target = atan2f(dy,dx);
    float cosine = (upperLength*upperLength+reach*reach-foreLength*foreLength)/fmaxf(.001f,2.f*upperLength*reach);
    *upperAngle = target+bend*acosf(fmaxf(-1.f,fminf(1.f,cosine)));
    *foreAngle = atan2f(reach*sinf(target)-upperLength*sinf(*upperAngle),
                        reach*cosf(target)-upperLength*cosf(*upperAngle));
}

// Pose the two links in world space after the authored pose and leg IK.
// The visible palm, including its offset from the wrist, is the end effector.
static int aim_hand(Model *m, int side, float x, float y, float weight, int refine) {
    spBone *arm = m->arm[side], *elbow = m->forearm[side];
    float palm[2];
    model_palm(m, side, palm);
    float ux = elbow->worldX-arm->worldX, uy = elbow->worldY-arm->worldY;
    float fx = palm[0]-elbow->worldX, fy = palm[1]-elbow->worldY;
    float upperLength = hypotf(ux, uy), foreLength = hypotf(fx, fy);
    if (arm == elbow) {
        float angle = turn_toward(fx, fy, x-arm->worldX, y-arm->worldY);
        turn_arm(m, side, 0.f, angle*weight, NULL, 0.f, 0.f);
        return 0;
    }
    if (upperLength < .001f || foreLength < .001f) return 0;
    if (!m->contactBend[side]) {
        float cross = fx*uy-fy*ux;
        m->contactBend[side] = fabsf(cross) > .025f*upperLength*foreLength
            ? copysignf(1.f, cross) : -lift_outward(m, side);
        m->contactTurn[side][0] = m->contactTurn[side][1] = 0.f;
    }
    m->contactAimed[side] = 1;
    float dx = x-arm->worldX, dy = y-arm->worldY, upperAngle, foreAngle;
    if (hypotf(dx, dy) < .001f) {
        dx = ux+fx;
        dy = uy+fy;
    }
    reach_palm(dx, dy, upperLength, foreLength, m->contactBend[side], &upperAngle, &foreAngle);
    float degrees[2] = {
        turn_toward(ux, uy, cosf(upperAngle), sinf(upperAngle)),
        turn_toward(fx, fy, cosf(foreAngle), sinf(foreAngle))
    };
    if (!refine) {
        for (int i = 0; i < 2; ++i) {
            float previous = m->contactTurn[side][i];
            float turn = previous + remainderf(degrees[i]-previous, 360.f);
            m->contactTurn[side][i] = turn;
            degrees[i] = weight*turn;
        }
    }
    JointMotion fore = turn_arm(m, side, degrees[0], degrees[1], NULL, 0.f, 0.f);
    if (weight < 1.f) return 0;
    // A palm mesh can take some of its position from a non-wrist bone.
    // Compare to the clamped target so reaching beyond the arm still settles.
    model_palm(m, side, palm);
    float expectedX = fore.toX+foreLength*cosf(foreAngle);
    float expectedY = fore.toY+foreLength*sinf(foreAngle);
    return hypotf(palm[0]-expectedX, palm[1]-expectedY) > .03f;
}

void model_aim_hand(Model *m, int side, float x, float y, float weight) {
    if (weight <= 0.f) return;
    fade_free_props(m, weight);
    if (m->armCount == 1) side = 0;
    if (m->streamMouth && !m->standingStreamer && side == 1 && !m->contactAimed[side]) {
        spBone *wrist = m->hand[side], *elbow = m->forearm[side];
        // Solve IK against the extended palm, including its new wrist offset.
        float turn = turn_toward(wrist->a, wrist->c, wrist->worldX-elbow->worldX,
                                 wrist->worldY-elbow->worldY);
        turn_arm(m, side, 0.f, 0.f, wrist, turn*weight, 0.f);
    }
    for (int pass = 0; pass < 3; ++pass)
        if (!aim_hand(m, side, x, y, weight, pass > 0)) break;
}

// Pick the lower of the two IK solutions in unmirrored, Y-up space.
// Keep the bend through nearly vertical poses to avoid a sideways snap.
void model_aim_hand_low(Model *m, int side, float x, float y, float weight) {
    if (weight <= 0.f) return;
    if (m->armCount == 1) side = 0;
    float dx = x - m->arm[side]->worldX;
    if (!m->contactBend[side]) {
        m->contactTurn[side][0] = m->contactTurn[side][1] = 0.f;
        m->contactBend[side] = dx < 0.f ? 1.f : -1.f;
    } else if (fabsf(dx) > .06f*model_arm_span(m, side)) {
        m->contactBend[side] = dx < 0.f ? 1.f : -1.f;
    }
    model_aim_hand(m, side, x, y, weight);
}

static float wrist_offset(Model *m, int i, float palmX, float palmY) {
    spBone *elbow=m->forearm[i], *wrist=m->hand[i];
    float wx=wrist->worldX, wy=wrist->worldY;
    if (use_cuff(m,i)) spBone_localToWorld(elbow,elbow->data->length,0,&wx,&wy);
    return atan2f(wy-elbow->worldY,wx-elbow->worldX)-atan2f(palmY,palmX);
}

static void pose_hands_behind_head(Model *m, float mix) {
    float mid = .5f*(m->arm[0]->worldX+m->arm[1]->worldX);
    for (int i = 0; i < m->armCount; ++i) {
        spBone *shoulder = m->arm[i], *elbow = m->forearm[i];
        float side = shoulder->worldX > mid ? 1.f : -1.f;
        float palm[2], upper, fore;
        model_palm(m, i, palm);
        float px = palm[0]-elbow->worldX, py = palm[1]-elbow->worldY;
        float dx = m->head->worldX - (12.f-29.f*side)*m->danceUnit - shoulder->worldX;
        float dy = m->head->worldY + 48.f*m->danceUnit - shoulder->worldY;
        reach_palm(dx, dy, hypotf(elbow->worldX-shoulder->worldX, elbow->worldY-shoulder->worldY),
                   hypotf(px, py), -side, &upper, &fore);
        fore += wrist_offset(m, i, px, py);
        aim_segment(m, shoulder, elbow, cosf(upper), sinf(upper), mix);
        aim_segment(m, elbow, use_cuff(m, i) ? NULL : m->hand[i], cosf(fore), sinf(fore), mix);
    }
    if (m->handsBehindHead)
        for (int j = m->weaponCount; j < m->propCount; ++j)
            spSlot_setAttachment(m->danceProps[j], NULL);
}

// Keep the forward elbow bent and turn the palm up to support a small parcel.
// The walking animation still drives the shoulder and the rest of the body.
void model_carry(Model *m, int i, float mix) {
    fade_free_props(m, mix);
    // Muelsyse's authored walk carries an open clipboard in these same hands.
    // model_step restores its animated slots when the parcel is put down.
    if (m->clipboard && mix > .08f)
        for (int j = m->weaponCount; j < m->propCount; ++j)
            spSlot_setAttachment(m->danceProps[j], NULL);
    spBone *arm = m->arm[i], *elbow = m->forearm[i];
    for (int k=0; k<m->s->ikConstraintsCount; ++k) {
        spIkConstraint *ik = m->s->ikConstraints[k];
        for (int j=0; j<ik->bonesCount; ++j) {
            if (arm_joint(m, i, ik->bones[j])) {
                ik->mix *= 1.f-mix;
                break;
            }
        }
    }
    spSkeleton_updateWorldTransform(m->s);
    for (int side = 0; side < 2; ++side) constrain_knee(m, side);
    aim_segment(m, arm, elbow, .65f, -.85f, mix);
    float palm[2];
    model_palm(m, i, palm);
    float angle = .28f + wrist_offset(m, i, palm[0]-elbow->worldX, palm[1]-elbow->worldY);
    aim_segment(m, elbow, use_cuff(m,i) ? NULL : m->hand[i], cosf(angle), sinf(angle), mix);
}

static void cheer_arm(Model *m, int i, int rear, float extend,
                      float *upperX, float *upperY, float *foreX, float *foreY) {
    spBone *shoulder=m->arm[i], *elbow=m->forearm[i];
    float palm[2];
    model_palm(m,i,palm);
    float px=palm[0]-elbow->worldX, py=palm[1]-elbow->worldY;
    float foreLength=hypotf(px,py);
    float upperAngle=.52f+.06f*extend+.017453293f*m->dance.cheerPitch, foreAngle=upperAngle;
    if (rear) {
        float collar[2];
        model_grip(m,CHEST,i,collar);
        // Keep the supporting palm behind the collar on rigs with broad shoulders.
        float dx=fminf(.50f*(m->head->worldX-shoulder->worldX), collar[0]-.30f*foreLength-shoulder->worldX);
        // A high head pivot (Ifrit) can put the rear hand above the nape.
        float dy=fminf(.92f*(m->head->worldY-shoulder->worldY), collar[1]+25.f*m->danceUnit-shoulder->worldY);
        float upperLength=hypotf(elbow->worldX-shoulder->worldX,elbow->worldY-shoulder->worldY);
        reach_palm(dx,dy,upperLength,foreLength,1.f,&upperAngle,&foreAngle);
    }
    foreAngle += wrist_offset(m,i,px,py);
    *upperX=cosf(upperAngle); *upperY=sinf(upperAngle);
    *foreX=cosf(foreAngle); *foreY=sinf(foreAngle);
}

static void cheek_arm(Model *m, int i, int near, float bloom, float *upper, float *fore) {
    spBone *shoulder=m->arm[i], *elbow=m->forearm[i];
    float unit=m->danceUnit, palm[2];
    model_palm(m,i,palm);
    float px=palm[0]-elbow->worldX, py=palm[1]-elbow->worldY;
    float dx,dy;
    if (near) {
        float cheekX=fminf(-10.f*unit, m->head->worldX-shoulder->worldX-50.f*unit);
        dx = (1.f-bloom)*(-14.f*unit) + bloom*cheekX;
        dy = (1.f-bloom)*(-10.f*unit) + bloom*(m->head->worldY-shoulder->worldY-7.f*unit);
    } else {
        dx = m->head->worldX - shoulder->worldX + (17.f-7.f*bloom)*unit;
        dy = -.40f*(shoulder->worldY-m->waist->worldY);
    }
    reach_palm(dx,dy,hypotf(elbow->worldX-shoulder->worldX,elbow->worldY-shoulder->worldY),
               hypotf(px,py),1.f,upper,fore);
    *fore += wrist_offset(m,i,px,py);
}

// Opposing wrist directions must follow an arc. Their vector average is
// nearly zero halfway through a fade and can flip by 180 degrees in a frame.
static float blend_heading(float start, float target, float mix, float *lastArc) {
    if (mix <= .001f || mix >= .999f) {
        *lastArc = NAN;
        return mix < .5f ? start : target;
    }
    float arc = remainderf(target-start, 6.2831853f);
    if (isfinite(*lastArc)) arc = *lastArc + remainderf(arc-*lastArc,6.2831853f);
    *lastArc = arc;
    return start+mix*arc;
}

float model_dance_travel(Model *m, float beats) {
    return travel_offset(beats)*m->danceUnit;
}

static void hold_idle_body(Model *m, float weight) {
    // Settle the underlying idle sway while keeping all facial, hair, slot
    // and blink timelines on their normal clock.
    for (int j=0; j<m->idle->timelinesCount; ++j) {
        spTimeline *timeline=m->idle->timelines[j];
        if (timeline->type > SP_TIMELINE_SHEAR) continue;
        spBone *bone=m->s->bones[((spBaseTimeline*)timeline)->boneIndex];
        spBone *parent=bone->parent;
        while (parent && parent!=m->head) parent=parent->parent;
        if (!parent)
            spTimeline_apply(timeline,m->s,-1.f,0.f,NULL,NULL,weight,SP_MIX_BLEND_REPLACE,SP_MIX_DIRECTION_IN);
    }
    spSkeleton_updateWorldTransform(m->s);
}

float model_dance_stage(Model *m, float beats, float blend, float steps, float accent,
                        float cheer, float waveArms, const float *tracks, float turn, float quiet,
                        float travel, float knees, float courtesy, float flower, const float *stage) {
    if (blend <= 0.f) return 0.f;
    // Hide on the first blended frame. model_step restores the authored slots.
    for (int j=m->propCount; j<m->freePropStart; ++j) spSlot_setAttachment(m->danceProps[j], NULL);
    fade_free_props(m, blend);
    float soft = courtesy+flower;
    float stageWeight = 0.f;
    for (int j=0; stage && j<STAGE_DANCES; ++j) stageWeight += stage[j];
    if (cheer > .12f || turn > .01f || travel+knees+soft+stageWeight > .01f)
        for (int j=m->weaponCount; j<m->propCount; ++j) spSlot_setAttachment(m->danceProps[j], NULL);
    float groundBlend = blend;
    blend *= 1.f-quiet;
    float activeStage = ramp(stageWeight/fmaxf(.00001f,1.f-quiet));
    float activeFlower = fminf(1.f,flower/fmaxf(.00001f,1.f-quiet-stageWeight));
    float activeCourtesy = fminf(1.f,courtesy/fmaxf(.00001f,1.f-quiet-flower-stageWeight));
    float armBlend = blend;
    if (quiet > 0.f && soft+stageWeight > 0.f) {
        // A head nod uses the authored resting arms. Fade to those arms once,
        // rather than travelling via a generic dance pose on the way down.
        float softShare = fminf(1.f,(soft+stageWeight)/fmaxf(.00001f,1.f-quiet));
        armBlend += groundBlend*softShare*(ramp(1.f-quiet)-(1.f-quiet));
    }
    DanceStyle style = m->dance;
    float unit = m->danceUnit;
    // Two beats: compress, roll onto the toes, reach through the apex on
    // beat two, then absorb the landing before the next phrase.
    float t = fmodf(beats, 2.f);
    float flight = fmaxf(0.f, fminf(1.f, (t-.66f)/.68f));
    float arc = 4.f*flight*(1.f-flight);
    float push = ramp((t-.36f)/.32f)*(1.f-ramp((t-1.24f)/.32f));
    float extend = ramp((t-.42f)/.48f)*(1.f-ramp((t-1.18f)/.56f));
    float crouch = (ramp(t/.32f)*(1.f-ramp((t-.32f)/.33f)) +
                    ramp((t-1.30f)/.18f)*(1.f-ramp((t-1.48f)/.43f)))*cheer;
    // Mix in beat-keyed phrases. Convert arm headings to directions before
    // blending to avoid a long rotation when a wrist passes through 180°.
    float trackWeight = 0.f, shift = 0.f, dip = 0.f, lean = 0.f, hop = 0.f;
    float freeFoot[2] = {0}, upperX[2] = {0}, upperY[2] = {0}, foreX[2] = {0}, foreY[2] = {0};
    float toePoint[2] = {0};
    float courtesyUpper[2] = {0}, courtesyFore[2] = {0};
    for (int track = 0; track < 4; ++track) {
        float w = track == 3 ? courtesy : (tracks ? tracks[track] : 0.f);
        if (w < .0001f) continue;
        DanceTrackPose p = sample_dance_track(track, beats);
        trackWeight += w;
        shift += w*p.sway;
        dip += w*p.dip;
        lean += w*p.lean;
        hop += w*p.hop;
        for (int i=0; i<2; ++i) {
            float upper=p.upper[i]*.017453293f, fore=p.fore[i]*.017453293f;
            float extension = w*fmaxf(0.f, i ? -p.foot : p.foot);
            if (track == 3) {
                toePoint[i] = extension;
                courtesyUpper[i] = upper;
                courtesyFore[i] = fore;
                continue;
            }
            upperX[i] += w*cosf(upper);
            upperY[i] += w*sinf(upper);
            foreX[i] += w*cosf(fore);
            foreY[i] += w*sinf(fore);
            freeFoot[i] += extension;
        }
    }
    DanceFeet feet = sample_feet(beats);
    float footwork = travel+knees;
    trackWeight += footwork+flower+stageWeight;
    float phrase = fmodf(beats,8.f);
    if (phrase < 0.f) phrase += 8.f;
    if (stage && stage[LOOK_BACK]>.0001f) {
        float hold = ramp((phrase-1.5f)/1.5f)*(1.f-ramp((phrase-4.6f)/.8f)) +
                     ramp((phrase-5.4f)/.6f)*(1.f-ramp((phrase-6.9f)/.85f));
        if (hold>.001f) hold_idle_body(m,hold*stage[LOOK_BACK]*blend);
    }
    float stageUpper[2]={0}, stageFore[2]={0};
    float shoulderBeat=0.f, look=0.f, counterTilt=0.f;
    StageFeet stageFeet={0};
    for (int j=0; stage && j<STAGE_DANCES; ++j) {
        float w=stage[j];
        if (w < .0001f) continue;
        DanceTrackPose pose=sample_dance_track(4+j,phrase);
        StageFeet contact=stage_feet(j,phrase,pose.lean);
        shift += w*pose.sway;
        dip += w*pose.dip;
        lean += (j == LOOK_BACK ? -.5f : 1.f)*w*pose.lean;
        if (j == SHOULDER_GROOVE) {
            shoulderBeat += w*pose.lean;
            counterTilt -= .88f*w*pose.lean;
        } else if (j == LOOK_BACK) {
            look += w*pose.lean;
            counterTilt += 1.35f*w*pose.lean;
        } else if (j == CRESCENT) {
            counterTilt += .32f*w*pose.lean;
        }
        for (int i=0; i<2; ++i) {
            stageUpper[i] += w*pose.upper[i];
            stageFore[i] += w*pose.fore[i];
            stageFeet.x[i] += w*contact.x[i];
            stageFeet.lift[i] += w*contact.lift[i];
            stageFeet.toe[i] += w*contact.toe[i];
        }
    }
    float bloom = ramp((phrase-.65f)/1.6f)*(1.f-ramp((phrase-6.3f)/1.4f));
    // Hold the petal shape for several beats; shift its weight underneath.
    float rock = sinf(phrase*.78539816f);
    shift -= 4.5f*rock*flower;
    dip += (4.f+2.f*rock*rock)*flower;
    lean += 2.5f*rock*flower;
    float stepSide = feet.travelLift[1] - feet.travelLift[0];
    float kneeSide = feet.kneeLift[1] - feet.kneeLift[0];
    shift += 4.f*travel*stepSide + 9.f*knees*kneeSide;
    lean += 3.f*travel*stepSide - 5.f*knees*kneeSide;
    float landing = .5f+.5f*cosf(6.2831853f*(beats-.05f));
    dip += (10.f+7.f*landing)*travel + (7.f+9.f*landing)*knees;
    for (int i=0; i<2; ++i) {
        float across = i ? -1.f : 1.f;
        /* The arm opposite the raised knee comes forward. Elbows stay soft
           while the lateral steps open and gather at waist height. */
        upperX[i] += travel*(.66f+.24f*across*stepSide) + knees*(.44f+.20f*across*kneeSide);
        upperY[i] += -.75f*travel + knees*(-.85f+.32f*across*kneeSide);
        foreX[i] += travel*(.74f-.38f*across*stepSide) + knees*(.32f-.67f*across*kneeSide);
        foreY[i] += travel*(.30f+.37f*across*stepSide) + knees*(.64f+.35f*across*kneeSide);
    }
    // On rigs whose hair or headgear covers both raised gloves, move the
    // near sleeve and glove together while retaining the far arm behind the head.
    m->danceArmInFront = (m->raiseDanceArm && (trackWeight+waveArms)*blend > .15f) ||
                         (stage && stage[CRESCENT]*blend > .15f);
    m->clipboardBehindHead = m->clipboard && blend > .15f;
    if (m->autoDanceFace) {
        float heart = tracks ? tracks[0]*.65f*ramp((phrase-6.30f)/.65f)*(1.f-ramp((phrase-7.45f)/.55f)) : 0.f;
        m->danceSmile = fminf(1.f, (arc*cheer + hop/29.f + heart + .28f*courtesy +
                                   .45f*flower)*blend*style.smile);
        if (m->variant && m->danceSmile > .001f) m->face = DANCE_AUTO_FACE;
        if (m->mascotEyes && m->danceSmile > .3f) mascot_face(m, 5);
        if (m->smileMouth && m->danceSmile > .3f &&
            (m->smileSlot->attachment || strcmp(m->smileSlot->data->name, "F_dayan")))
            spSlot_setAttachment(m->smileSlot, m->smileMouth);
        if (!m->variant && m->danceSmile > .18f) {
            m->face = 4;
            pose_face(m, m->face);
        }
    }

    float swing = sinf(beats * 3.14159265f);
    float pulse = .5f + .5f*cosf(beats * 6.2831853f);
    float rhythmic = fmaxf(0.f,1.f-trackWeight);
    float sway = (5.f+8.f*steps)*swing*(rhythmic-cheer)+8.f*extend*cheer+shift;
    float sink = (3.f+4.f*steps)*pulse*rhythmic+20.f*crouch-8.f*push*cheer+dip;
    // Straight-legged idle poses need a little reserve to keep the support
    // shoe planted as the other leg crosses or lifts.
    sink += style.readyDip*(footwork+soft+stageWeight);
    offset_world(m->waist, sway*blend*unit*style.sway, -sink*blend*unit*style.dip);
    bend_joint(m->chest, ((3.f+5.f*accent)*swing*rhythmic-9.f*extend*cheer+lean)*blend);
    float nod = 5.f*sinf(beats*1.57079633f) + .85f*sinf(beats*3.14159265f-.25f);
    float half = fmodf(beats,4.f);
    float bow = ramp((half-1.55f)/.85f)*(1.f-ramp((half-2.45f)/.8f));
    bend_joint(m->head, ((-2.f*swing+3.f*pulse)*rhythmic+.36f*lean + counterTilt -
                        6.f*bow*courtesy + 7.f*bloom*flower)*blend + nod*quiet*groundBlend);
    spSkeleton_updateWorldTransform(m->s);
    release_dance_arm_ik(m, armBlend);
    if (stageWeight > .0001f) {
        // Shoulder isolation is independent of the hip line. For the glance,
        // draw the near shoulder back and turn the head over that shoulder.
        int near = m->arm[1]->worldX < m->arm[0]->worldX;
        for (int i=0; i<m->armCount; ++i) {
            float sign = i == near ? 1.f : -1.f;
            offset_world(m->arm[i], sign*(.27f*shoulderBeat+.26f*look)*unit*blend,
                         sign*(1.04f*shoulderBeat+.31f*look)*unit*blend);
        }
        if (look > .0001f) offset_world(m->head,-.57f*look*unit*blend,.09f*look*unit*blend);
    }
    spSkeleton_updateWorldTransform(m->s);
    // At an almost antipodal target the shortest turn changes sign. During a
    // partial blend the two solutions put the hand on opposite sides of the
    // elbow. Keep the same rotation branch until the transition finishes.
    int blendArms = ((footwork+soft+stageWeight) > .001f && quiet > .001f) ||
                    (stageWeight > .001f && groundBlend < .999f);
    if (blendArms && !m->blendingFootworkArms)
        for (int i=0; i<2; ++i) m->armBlendTurn[i][0] = m->armBlendTurn[i][1] = NAN;
    m->blendingFootworkArms = blendArms;
    for (int i=0; armBlend > .0001f && i<m->armCount; ++i) {
        float side = m->arm[i]->worldX < m->arm[1-i]->worldX ? -1.f : 1.f;
        int heading = side < 0.f;
        float wave = heading ? -swing : swing;
        float armX=side*(.42f+.48f*accent), armY=-.9f+accent*(.85f+.65f*wave);
        float handX=side*(.22f+.6f*wave), handY=-.45f+.65f*steps+.85f*accent;
        float base=1.f-cheer-waveArms-trackWeight;
        float cheerUpperX=0.f, cheerUpperY=0.f, cheerForeX=0.f, cheerForeY=0.f;
        if (cheer > .0001f) cheer_arm(m,i,heading,extend,&cheerUpperX,&cheerUpperY,&cheerForeX,&cheerForeY);
        armX=base*armX + cheer*cheerUpperX + waveArms*side*.85f;
        armY=base*armY + cheer*cheerUpperY + waveArms*(.35f+.76f*wave);
        handX=base*handX + cheer*cheerForeX + waveArms*side*(.22f-.50f*wave);
        handY=base*handY + cheer*cheerForeY + waveArms*1.2f;
        float angle=side*style.armOpen*(1.f-cheer)*.017453293f;
        float dx=armX+side*upperX[heading], dy=armY+upperY[heading];
        float fx=handX+side*foreX[heading], fy=handY+foreY[heading];
        if (soft > .0001f) {
            float upper=atan2f(dy,dx), fore=atan2f(fy,fx);
            float cu = courtesyUpper[heading], cf = courtesyFore[heading];
            upper = blend_heading(upper,heading ? 3.14159265f-cu : cu,activeCourtesy,&m->softArmTurn[i][0][0]);
            fore = blend_heading(fore,heading ? 3.14159265f-cf : cf,activeCourtesy,&m->softArmTurn[i][0][1]);
            float cheekUpper=0.f, cheekFore=0.f;
            if (flower>.001f) cheek_arm(m,i,heading || m->armCount == 1,bloom,&cheekUpper,&cheekFore);
            // Apply the arm-opening style only to free gestures. The cheek
            // target is defined on the character itself and must stay there.
            upper = blend_heading(upper+angle,cheekUpper,activeFlower,&m->softArmTurn[i][1][0]);
            fore = blend_heading(fore,cheekFore,activeFlower,&m->softArmTurn[i][1][1]);
            angle=0.f; dx=cosf(upper); dy=sinf(upper); fx=cosf(fore); fy=sinf(fore);
        }
        if (stageWeight > .0001f) {
            int stageHeading = m->armCount == 1 || heading;
            float su = stageUpper[stageHeading]*.017453293f/stageWeight;
            float sf = stageFore[stageHeading]*.017453293f/stageWeight;
            float upper = blend_heading(atan2f(dy,dx)+angle, stageHeading ? 3.14159265f-su : su,
                                        activeStage,&m->stageArmTurn[i][0]);
            float fore = blend_heading(atan2f(fy,fx), stageHeading ? 3.14159265f-sf : sf,
                                       activeStage,&m->stageArmTurn[i][1]);
            angle=0.f; dx=cosf(upper); dy=sinf(upper); fx=cosf(fore); fy=sinf(fore);
        }
        // Draw the elbows toward the ribs before pivoting on the support toe.
        dx += (side*.30f-dx)*turn;
        dy += ((heading ? -.65f : -.35f)-dy)*turn;
        aim_segment_continuous(m,m->arm[i],m->forearm[i],cosf(angle)*dx-sinf(angle)*dy,
                               sinf(angle)*dx+cosf(angle)*dy,armBlend,blendArms ? &m->armBlendTurn[i][0] : NULL);
        dx = fx; dy = fy;
        aim_segment_continuous(m,m->forearm[i],use_cuff(m,i) ? NULL : m->hand[i],
                    dx+(-side*.7f-dx)*turn,dy+(.76f-dy)*turn,armBlend,blendArms ? &m->armBlendTurn[i][1] : NULL);
    }
    for (int i=0; i<2; ++i) {
        spBone *ankle=m->ankle[i];
        float soleX,soleY;
        spBone_localToWorld(m->tread[i],m->sole[i].x,m->sole[i].y,&soleX,&soleY);
        int heading = m->variant ? i != m->danceRightFoot : i;
        float lift=fmaxf(0.f,heading ? swing : -swing)*(1.f-cheer-trackWeight);
        float outward=heading ? -1.f : 1.f;
        float stance=m->variant ? m->danceCenter + outward*style.stance*unit : m->sole[i].anchor + outward*12.f;
        float floor=m->variant ? m->danceFloor[i] : m->floor;
        float dx=stance + outward*unit*(lift*(11.f+15.f*accent)*steps+32.f*freeFoot[heading]) - soleX;
        float dy=floor + unit*(lift*lift*(13.f+12.f*accent)*steps + 24.f*freeFoot[heading]) - soleY;
        float closeStance = m->danceCenter + outward*unit*fminf(13.f,style.stance);
        dx += (closeStance-stance)*(footwork+soft+stageWeight) + unit*(knees*(4.f+23.f*outward)*feet.kneeLift[heading] +
              34.f*outward*toePoint[heading] + stageFeet.x[heading]);
        dy += (m->danceFloor[i]-floor)*(footwork+soft+stageWeight) +
              unit*(20.f*travel*feet.travelLift[heading] + 43.f*knees*feet.kneeLift[heading] + stageFeet.lift[heading]);
        dx += (stance-outward*(heading ? .68f : 0.f)*style.stance*unit-soleX-dx)*turn;
        dy += (floor+(heading ? 14.f : 0.f)*unit-soleY-dy)*turn;
        // Rotate the boot about its forward toe, carrying the ankle with it.
        float toeAngle = -26.f*push*cheer - (heading ? 13.f : 6.f)*turn + stageFeet.toe[heading];
        float roll = sinf(6.2831853f*beats);
        toeAngle -= 13.f*toePoint[heading] + travel*feet.travelLift[heading]*(3.f+11.f*roll) +
                    knees*feet.kneeLift[heading]*(8.f+6.f*roll);
        float radians = toeAngle*.017453293f;
        float rx = ankle->worldX-soleX-16.f*unit, ry = ankle->worldY-soleY;
        dx += (cosf(radians)-1.f)*rx - sinf(radians)*ry;
        dy += sinf(radians)*rx + (cosf(radians)-1.f)*ry + (heading ? 8.f*unit : 0.f)*arc*cheer;
        dx += (m->idleSoleX[i]-soleX-dx)*quiet;
        // Match the desktop window's weighted displacement even while fading
        // out of a stationary head nod.
        dx += unit*travel*feet.travelX[heading];
        dy += (m->danceFloor[i]-soleY-dy)*quiet;
        solve_ankle(m,i,ankle->worldX+dx,ankle->worldY+dy,toeAngle*(1.f-quiet),groundBlend);
    }
    float skip = style.bounce*(1.f-pulse)*steps*fmaxf(0.f,1.f-cheer-trackWeight);
    return ((40.f*arc*cheer+hop)*style.jump+skip)*unit*blend;
}

float model_dance_soft(Model *m, float beats, float blend, float steps, float accent,
                       float cheer, float waveArms, const float *tracks, float turn, float quiet,
                       float travel, float knees, float courtesy, float flower) {
    return model_dance_stage(m,beats,blend,steps,accent,cheer,waveArms,tracks,turn,quiet,
                             travel,knees,courtesy,flower,NULL);
}

float model_dance_footwork(Model *m, float beats, float blend, float steps, float accent,
                  float cheer, float waveArms, const float *tracks, float turn, float quiet,
                  float travel, float knees) {
    return model_dance_soft(m,beats,blend,steps,accent,cheer,waveArms,tracks,turn,quiet,travel,knees,0.f,0.f);
}

float model_dance(Model *m, float beats, float blend, float steps, float accent,
                  float cheer, float waveArms, const float *tracks, float turn, float quiet) {
    return model_dance_footwork(m,beats,blend,steps,accent,cheer,waveArms,tracks,turn,quiet,0.f,0.f);
}

static int lifted_slot(Model *m, spSlot *slot, int side) {
    if (m->drapeBySlot && m->drapeBySlot[slot->data->index])
        return m->greetingLayer[slot->data->index] == 1+side;
    if (slot == m->glove[side] || slot->bone == m->arm[side] ||
        slot->bone == m->forearm[side]) return 1;
    const char *name = slot->data->name;
    if (!strstr(name, "Hand") && !strstr(name, "Fin") && !strstr(name, "Palm")) return 0;
    for (spBone *b = slot->bone; b; b = b->parent)
        if (b == m->hand[side]) return 1;
    return 0;
}

static spSlot **nape_order(Model *m) {
    spSlot **order = m->s->drawOrder;
    int slots = m->s->slotsCount, write = 0;
    for (int i = 0; i < slots; ++i) {
        spSlot *slot = order[i];
        // Show the elbows above the coat and back hair, behind the face.
        if (slot == m->napeFace) {
            for (int j = 0; j < slots; ++j) {
                int layer = m->greetingLayer[order[j]->data->index];
                if (layer == 1 || layer == 2) m->greetingOrder[write++] = order[j];
            }
        }
        int layer = m->greetingLayer[slot->data->index];
        if (layer != 1 && layer != 2) m->greetingOrder[write++] = slot;
    }
    return m->greetingOrder;
}

static spSlot **forward_lift_order(Model *m) {
    spSlot **order = m->s->drawOrder;
    int slots = m->s->slotsCount, head = 0;
    while (head < slots) {
        spSlot *slot = order[head];
        if (m->greetingLayer[slot->data->index] == 3 && slot->attachment && slot->color.a > 0.f) break;
        ++head;
    }
    // Leave the background intact. Move only the forward arm's later slots
    // just behind the head, preserving the order of the parts within each layer.
    memcpy(m->greetingOrder, order, head * sizeof(*order));
    int write = head;
    for (int armPass = 1; armPass >= 0; --armPass) {
        for (int i = head; i < slots; ++i) {
            int isFarArm = m->greetingLayer[order[i]->data->index] == 1;
            if (isFarArm == armPass) m->greetingOrder[write++] = order[i];
        }
    }
    return m->greetingOrder;
}

static int front_greeting_arm(const Model *m, spSlot *slot, int side) {
    if (m->armOverHair == 2) {
        side = m->greetingLayer[slot->data->index] - 1;
        if (side < 0 || side > 1) return 0;
    }
    return m->armOverHair && m->greetingLayer[slot->data->index] == 1+side &&
           (slot == m->glove[side] || slot->bone == m->arm[side] ||
            descends_from(slot->bone, m->forearm[side]));
}

static spSlot **raised_greeting_order(Model *m) {
    spSlot **order = m->s->drawOrder;
    int slots = m->s->slotsCount, beforeFace = slots, firstHead = slots;
    int farLayer = m->armCount == 1 && m->singleArmOutward < 0.f ? -1 : 1+m->greetingForward;
    int nearSide = m->armCount == 1 ? 0 : 1-m->greetingForward;
    int nearLayer = 1+nearSide;
    int nearShoulder = slots;
    for (int i = 0; i < slots; ++i) {
        spSlot *slot = order[i];
        if (!slot->attachment || !slot->bone->active || slot->color.a <= 0.f) continue;
        int layer = m->greetingLayer[slot->data->index];
        if (layer == 3 && firstHead == slots) firstHead = i;
        if (layer == nearLayer && slot->bone == m->arm[nearSide] && nearShoulder == slots)
            nearShoulder = i;
        // Keep the forward shoulder under the chest panel as well as the
        // face, so the arm still emerges from the collar on coat-heavy rigs.
        if (beforeFace == slots && (slot->bone == m->head ||
                (slot->bone == m->chest && !strcmp(slot->data->name, m->chest->data->name))))
            beforeFace = i;
    }
    if (beforeFace == slots) beforeFace = firstHead;
    int write = 0;
    for (int i = 0; i <= slots; ++i) {
        if (i == beforeFace) {
            for (int j = 0; j < slots; ++j)
                if (!front_greeting_arm(m, order[j], nearSide) && m->greetingLayer[order[j]->data->index] == farLayer)
                    m->greetingOrder[write++] = order[j];
        }
        // Keep the near shoulder's authored depth under belts and collars.
        if (i == nearShoulder && nearLayer != farLayer) {
            for (int j = 0; j < slots; ++j)
                if (!front_greeting_arm(m, order[j], nearSide) && m->greetingLayer[order[j]->data->index] == nearLayer)
                    m->greetingOrder[write++] = order[j];
        }
        if (i < slots) {
            int layer = m->greetingLayer[order[i]->data->index];
            if (!front_greeting_arm(m, order[i], nearSide) && layer != farLayer && layer != nearLayer)
                m->greetingOrder[write++] = order[i];
        }
    }
    // Keep the sleeve, cuff and glove together in front of the hair.
    if (m->armOverHair)
        for (int i=0; i<slots; ++i)
            if (front_greeting_arm(m, order[i], nearSide)) m->greetingOrder[write++] = order[i];
    return m->greetingOrder;
}

static void remember_authored_clips(Model *m) {
    // Draw-order changes must not put a cuff inside an eye mask or move a
    // clipping end away from the slots it was authored to cover.
    spSlot *source = NULL;
    for (int i = 0; i < m->s->slotsCount; ++i) {
        spSlot *slot = m->s->drawOrder[i];
        m->clipSource[slot->data->index] = source;
        if (!source && slot->bone->active && slot->attachment && slot->attachment->type == SP_ATTACHMENT_CLIPPING)
            source = slot;
        if (source && ((spClippingAttachment*)source->attachment)->endSlot == slot->data)
            source = NULL;
    }
}

static void apply_authored_clip(Model *m, spSlot **active, int index) {
    spSlot *source = m->clipSource[index];
    if (source == *active) return;
    spSkeletonClipping_clipEnd2(m->clipper);
    if (source)
        spSkeletonClipping_clipStart(m->clipper, source, (spClippingAttachment*)source->attachment);
    *active = source;
}

static spSlot **coat_arm_order(Model *m, spSlot **order) {
    int slots = m->s->slotsCount, write = 0;
    for (int i = 0; i < slots; ++i) {
        spSlot *slot = order[i];
        if (slot == m->coatArmAnchor) {
            for (int j = 0; j < slots; ++j) {
                spSlot *armSlot = order[j];
                if (m->greetingLayer[armSlot->data->index] == 2)
                    m->coatArmOrder[write++] = armSlot;
            }
        }
        if (m->greetingLayer[slot->data->index] != 2)
            m->coatArmOrder[write++] = slot;
    }
    return m->coatArmOrder;
}

// Place R, B, G and A in separate 16-bit lanes. Each weighted sum,
// including the rounding offset, is at most 255*256+128.
static inline uint64_t expand_rgba(uint32_t color) {
    return (color | ((uint64_t)color << 24)) & UINT64_C(0x00ff00ff00ff00ff);
}

static inline uint64_t lerp_rgba(uint64_t a, uint64_t b, unsigned f) {
    uint64_t sum = a*(256-f) + b*f + UINT64_C(0x0080008000800080);
    return (sum >> 8) & UINT64_C(0x00ff00ff00ff00ff);
}

static inline uint32_t texel(const unsigned char *p) {
    uint32_t rgba;
    memcpy(&rgba, p, sizeof(rgba));
    return rgba;
}

// Pack the visible cells of an ARGB32 frame into Qt's MonoLSB format.
// At 2x, even one subpixel with alpha 1 must keep the logical cell visible.
// Hit testing instead uses Qt's nearest sample (top left) and threshold 128.
void model_alpha_mask(const unsigned char *src, int stride, unsigned char *mask, int maskStride,
                      int width, int height, int scale, int hitTest) {
    for (int y = 0; y < height; ++y) {
        const unsigned char *row = src + (size_t)y*scale*stride;
        unsigned char *out = mask + (size_t)y*maskStride;
        for (int x = 0; x < width; x += 8) {
            unsigned bits = 0;
            for (int bit = 0; bit < 8 && x+bit < width; ++bit) {
                const unsigned char *p = row + (size_t)(x+bit)*scale*4;
                uint32_t pixels = texel(p);
                if (scale == 2 && !hitTest)
                    pixels |= texel(p+4) | texel(p+stride) | texel(p+stride+4);
                bits |= (hitTest ? pixels >> 31 : (pixels >> 24) != 0) << bit;
            }
            out[x/8] = (unsigned char)bits;
        }
    }
}

int model_alpha_top(const unsigned char *src, int stride, int width, int height) {
    for (int y = 0; y < height; ++y) {
        const unsigned char *row = src + (size_t)y*stride;
        for (int x = 0; x < width; ++x)
            if (row[4*x+3] >= 128) return y;
    }
    return -1;
}

// Preserve faint pixels through Qt's smooth downsampling. Write the same
// grayscale values as the coverage palette without an intermediate Alpha8 image.
void model_alpha_coverage(const unsigned char *src, int srcStride, unsigned char *coverage,
                          int coverageStride, int width, int height) {
    for (int y = 0; y < height; ++y) {
        const unsigned char *row = src + (size_t)y*srcStride;
        unsigned char *out = coverage + (size_t)y*coverageStride;
        for (int x = 0; x < width; ++x)
            out[x] = row[4*x+3] ? 255 : 0;
    }
}

// Round dst * (255 - source alpha) / 255 in four independent lanes.
// The largest intermediate is 255*255 + 128 + 254, still below 65536.
static inline uint32_t source_over(uint32_t src, uint32_t dst) {
    const uint64_t mask = UINT64_C(0x00ff00ff00ff00ff);
    uint64_t lanes = expand_rgba(dst)*(255 - (src >> 24)) + UINT64_C(0x0080008000800080);
    lanes = ((lanes + ((lanes >> 8) & mask)) >> 8) & mask;
    return src + (uint32_t)(lanes | (lanes >> 24));
}

// The supplied atlases already contain premultiplied color. A few
// compressed edge texels exceed their alpha; repair only those channels.
void model_prepare_atlas(unsigned char *rgba, int pixels) {
    for (int i=0; i<pixels; i++, rgba+=4) {
        if (rgba[0] > rgba[3]) rgba[0] = rgba[3];
        if (rgba[1] > rgba[3]) rgba[1] = rgba[3];
        if (rgba[2] > rgba[3]) rgba[2] = rgba[3];
    }
}

typedef struct { int left, top, right, bottom; } AtlasBounds;

typedef struct {
    float position_uv[4], tint[4], tile[4], effect[4];
} MeshVertex;

typedef struct {
    MeshVertex *vertices;
    uint32_t *indices;
    int vertexCapacity, indexCapacity, vertexCount, indexCount;
} MeshOutput;

static void mesh_vertex(MeshVertex *out, const float *v, const float *uv, int i, float ox, float oy,
                        AtlasBounds tile, const float *tint, float across, float halo, float du, float dv) {
    *out = (MeshVertex){ {v[i]-ox, v[i+1]-oy, uv[i], uv[i+1]}, {tint[0], tint[1], tint[2], tint[3]},
                         {tile.left, tile.top, tile.right, tile.bottom}, {across, halo, du, dv} };
}

// Export the same clipped triangles and premultiplied tint used for the CPU hit image.
static void mesh_slot(MeshOutput *out, const float *v, int n, const float *uv, const unsigned short *tri, int count,
                      float ox, float oy, AtlasBounds tile, const float *tint, float halo,
                      const FaceAxis *axes, float curl, float mouthCenter, float mouthRadius) {
    int base = out->vertexCount, index = out->indexCount;
    out->vertexCount += curl > 0.f ? count : n/2;
    out->indexCount += count;
    if (out->vertexCount > out->vertexCapacity || out->indexCount > out->indexCapacity) return;
    if (curl <= 0.f) {
        for (int i=0; i<n; i+=2)
            mesh_vertex(out->vertices+base+i/2, v, uv, i, ox, oy, tile, tint, 0, halo, 0, 0);
        for (int i=0; i<count; ++i)
            out->indices[index+i] = base+tri[i];
        return;
    }
    for (int j=0; j<count; j+=3) {
        int a=2*tri[j], b=2*tri[j+1], c=2*tri[j+2];
        float bx=v[b]-v[a], by=v[b+1]-v[a+1], cx=v[c]-v[a], cy=v[c+1]-v[a+1];
        float det=bx*cy-by*cx;
        float du=0.f, dv=0.f;
        if (fabsf(det) >= 1e-5f) {
            float wu = (bx*axes->upY+by*axes->upX)*curl/det;
            float wv = (cx*axes->upY+cy*axes->upX)*curl/det;
            du = (uv[c]-uv[a])*wu - (uv[b]-uv[a])*wv;
            dv = (uv[c+1]-uv[a+1])*wu - (uv[b+1]-uv[a+1])*wv;
        }
        for (int k=0; k<3; ++k) {
            int i=2*tri[j+k];
            float across = (v[i]*axes->upY + v[i+1]*axes->upX - mouthCenter)/mouthRadius;
            mesh_vertex(out->vertices+base+j+k, v, uv, i, ox, oy, tile, tint, across, halo, du, dv);
            out->indices[index+j+k] = base+j+k;
        }
    }
}

static inline uint32_t border_texel(const unsigned char *texture, int stride, AtlasBounds tile, int x, int y) {
    if (x < tile.left || y < tile.top || x >= tile.right || y >= tile.bottom) return 0;
    return texel(texture + 4*(y*stride+x));
}

static inline unsigned lerp_alpha(unsigned a, unsigned b, unsigned fraction) {
    return (a*(256-fraction) + b*fraction + 128) >> 8;
}

static void draw_slot(Model *m, spSlot *slot, const FaceAxis *axes, float opacity,
                      unsigned char *dst, int width, int height, int stride, const unsigned char *tex, int tw, int th,
                      float scale, float ox, float oy, MeshOutput *mesh) {
    if (slot->color.a <= 0.f || opacity <= 0.f) return;
    const float *uv; const unsigned short *tri; int count;
    float *v = m->vertices;
    int n = posed_geometry(m, slot, v, &uv, &tri, &count);
    if (!n) return;
    extend_broom(m, slot, v, n);
    spAtlasRegion *region = slot->attachment->type == SP_ATTACHMENT_REGION ?
        ((spRegionAttachment*)slot->attachment)->rendererObject : ((spMeshAttachment*)slot->attachment)->rendererObject;
    AtlasBounds tile = {region->x, region->y, region->x + (region->rotate ? region->height : region->width),
                        region->y + (region->rotate ? region->width : region->height)};
    if (tile.left < 0 || tile.top < 0 || tile.right > tw || tile.bottom > th) return;
    if (slot == m->amiyaMouth && m->face >= 4 && n == 8) {
        // Keep the small upturned mouth legible at desktop-pet sizes.
        float cx = (v[0]+v[4])*.5f, cy = (v[1]+v[5])*.5f;
        for (int j = 0; j < n; j += 2) {
            v[j] = cx + 1.45f*(v[j]-cx);
            v[j+1] = cy + 1.45f*(v[j+1]-cy);
        }
    }
    if (spSkeletonClipping_isClipping(m->clipper)) {
        spSkeletonClipping_clipTriangles(m->clipper, v, n, (unsigned short*)tri, count, (float*)uv, 2);
        v = m->clipper->clippedVertices->items;
        n = m->clipper->clippedVertices->size;
        uv = m->clipper->clippedUVs->items;
        tri = m->clipper->clippedTriangles->items;
        count = m->clipper->clippedTriangles->size;
    }
    int part = m->variant ? m->facePart[slot->data->index] : FACE_NONE;
    if (part) expression_vertices(v, n, part, m, axes);
    for (int j=0;j<n;j+=2) { v[j]=ox+v[j]*scale; v[j+1]=oy-v[j+1]*scale; }
    // Sample an upward curve into the original mouth art. Use the head's
    // local axes so rotated atlas regions and tilted heads behave alike.
    float mouthCenter = 0.f, mouthRadius = 0.f, curl = 0.f;
    if (part == MOUTH && m->danceSmile > 0.f && n) {
        float low = FLT_MAX, high = -FLT_MAX;
        for (int j=0; j<n; j+=2) {
            float across = v[j]*axes->upY + v[j+1]*axes->upX;
            low = fminf(low, across); high = fmaxf(high, across);
        }
        mouthCenter = .5f*(low+high);
        mouthRadius = .5f*(high-low);
        if (mouthRadius > .01f) curl = mouthRadius*.33f*m->danceSmile;
    }
    float alpha = slot->color.a * opacity;
    float red = alpha*slot->color.r, green = alpha*slot->color.g, blue = alpha*slot->color.b;
    if (mesh) {
        const float tint[] = {red, green, blue, alpha};
        mesh_slot(mesh, v, n, uv, tri, count, ox, oy, tile, tint, slot == m->halo ? m->haloMode : 0,
                  axes, curl, mouthCenter, mouthRadius);
        if (!dst) return;
    }
    int untinted = alpha == 1.f && slot->color.r == 1.f && slot->color.g == 1.f && slot->color.b == 1.f;
    for (int j=0;j<count;j+=3) {
        int a=2*tri[j],b=2*tri[j+1],c=2*tri[j+2];
        float x=v[a], y=v[a+1], bx=v[b]-x, by=v[b+1]-y, cx=v[c]-x, cy=v[c+1]-y;
        float det=bx*cy-by*cx;
        if (fabsf(det)<1e-5f) continue;
        // Walk both sides from top to bottom. Adjacent triangles then
        // evaluate a shared edge from the same endpoint, with the same slope.
        int low=a, mid=b, high=c;
        if (v[low+1] > v[mid+1]) { int t=low; low=mid; mid=t; }
        if (v[mid+1] > v[high+1]) { int t=mid; mid=high; high=t; }
        if (v[low+1] > v[mid+1]) { int t=low; low=mid; mid=t; }
        float yLow=v[low+1], yMid=v[mid+1], yHigh=v[high+1];
        int top=(int)ceilf(yLow-.5f), bottom=(int)ceilf(yHigh-.5f);
        if (top < 0) top = 0;
        if (bottom > height) bottom = height;
        if (top >= bottom) continue;
        float longSlope = (v[high]-v[low])/(yHigh-yLow);
        float upperSlope = yMid>yLow ? (v[mid]-v[low])/(yMid-yLow) : 0.f;
        float lowerSlope = yHigh>yMid ? (v[high]-v[mid])/(yHigh-yMid) : 0.f;
        float invDet = 1.f / det;
        float duB = tw*(uv[b]-uv[a]), duC = tw*(uv[c]-uv[a]);
        float dvB = th*(uv[b+1]-uv[a+1]), dvC = th*(uv[c+1]-uv[a+1]);
        float du = (cy*duB - by*duC)*invDet, dv = (cy*dvB - by*dvC)*invDet;
        float duY = (bx*duC - cx*duB)*invDet, dvY = (bx*dvC - cx*dvB)*invDet;
        // Step in texels with 24 fractional bits, rounding to the filter's
        // eight bits at sample time. Bound both origin and travel so even
        // off-atlas coordinates fit in a signed int after the shift.
        const float precision = (float)(1 << 24), limit = (float)(1 << 29);
        float maxStep = limit/width;
        int affine = curl <= 0.f && fabsf(du) < maxStep && fabsf(dv) < maxStep;
        int64_t stepU = affine ? (int64_t)(du*precision) : 0;
        int64_t stepV = affine ? (int64_t)(dv*precision) : 0;
        for (int iy=top; iy<bottom; iy++) {
            float row = iy+.5f;
            float longX = v[low] + (row-yLow)*longSlope;
            float shortX = row<yMid ? v[low]+(row-yLow)*upperSlope : v[mid]+(row-yMid)*lowerSlope;
            int first = (int)ceilf((longX < shortX ? longX : shortX)-.5f);
            int end = (int)ceilf((longX > shortX ? longX : shortX)-.5f);
            if (first < 0) first = 0;
            if (end > width) end = width;
            if (first >= end) continue;
            float rowU = tw*uv[a] - .5f + (row-y)*duY;
            float rowV = th*uv[a+1] - .5f + (row-y)*dvY;
            float dx=first+.5f-x;
            float startU = rowU+dx*du, startV = rowV+dx*dv;
            int linear = affine && fabsf(startU) < limit && fabsf(startV) < limit;
            int64_t scanU = linear ? (int64_t)(startU*precision) + (1 << 15) : 0;
            int64_t scanV = linear ? (int64_t)(startV*precision) + (1 << 15) : 0;
            for (int ix=first; ix<end; ix++, scanU+=stepU, scanV+=stepV) {
                unsigned char *q = dst + 4*(iy*stride+ix);
                // The Quick view already draws the color. Opaque coverage
                // below this slot stays opaque regardless of this sample.
                if (mesh && q[3] == 255) continue;
                int64_t u=scanU, t=scanV;
                if (!linear) {
                    // Curved mouths and very thin triangles use the original
                    // projection. Clip before narrowing extreme coordinates.
                    float dx = ix+.5f-x;
                    float sampleU = rowU+dx*du, sampleV = rowV+dx*dv;
                    if (curl > 0.f) {
                        float across = ((ix+.5f)*axes->upY + row*axes->upX - mouthCenter)/mouthRadius;
                        float shift = curl*(across*across-.28f);
                        sampleU += shift*(duY*axes->upY-du*axes->upX);
                        sampleV += shift*(dvY*axes->upY-dv*axes->upX);
                    }
                    if (!(sampleU > tile.left-1 && sampleU < tile.right &&
                          sampleV > tile.top-1 && sampleV < tile.bottom)) continue;
                    u = (int64_t)(sampleU*precision) + (1 << 15);
                    t = (int64_t)(sampleV*precision) + (1 << 15);
                }
                int u0=(int)(u >> 24), t0=(int)(t >> 24);
                uint32_t tl, tr, bl, br;
                if (u0 >= tile.left && t0 >= tile.top && u0+1 < tile.right && t0+1 < tile.bottom) {
                    const unsigned char *p = tex + 4*(t0*tw+u0);
                    tl=texel(p); tr=texel(p+4); bl=texel(p+4*tw); br=texel(p+4*tw+4);
                } else {
                    if (u0+1 < tile.left || t0+1 < tile.top || u0 >= tile.right || t0 >= tile.bottom) continue;
                    // Spine mesh UVs can extend into a trimmed transparent
                    // margin. Filter it as transparent black on all four taps.
                    tl=border_texel(tex,tw,tile,u0,t0); tr=border_texel(tex,tw,tile,u0+1,t0);
                    bl=border_texel(tex,tw,tile,u0,t0+1); br=border_texel(tex,tw,tile,u0+1,t0+1);
                }
                if (!(tl | tr | bl | br)) continue;
                unsigned fu=(u >> 16) & 255, ft=(t >> 16) & 255;
                if (mesh) {
                    unsigned upper = lerp_alpha(tl >> 24, tr >> 24, fu);
                    unsigned lower = lerp_alpha(bl >> 24, br >> 24, fu);
                    unsigned a = lerp_alpha(upper, lower, ft);
                    if (alpha != 1.f) a = (unsigned)(a*alpha + .5f);
                    q[3] = a + (q[3]*(255-a) + 127)/255;
                    continue;
                }
                uint64_t upper = lerp_rgba(expand_rgba(tl), expand_rgba(tr), fu);
                uint64_t lower = lerp_rgba(expand_rgba(bl), expand_rgba(br), fu);
                uint64_t filtered = lerp_rgba(upper, lower, ft);
                uint32_t color = (uint32_t)(filtered | (filtered >> 24));
                if (slot == m->halo && m->haloMode) {
                    unsigned a = color >> 24;
                    unsigned rgb = 0;
                    for (int k = 0; k < 3; k++) {
                        unsigned value = (color >> (8*k)) & 255;
                        value = m->haloMode < 0 ? value*40/100 : value + (a-value)*38/100;
                        rgb |= value << (8*k);
                    }
                    color = rgb | (a << 24);
                }
                unsigned ca = color >> 24;
                if (!untinted) {
                    unsigned r = (unsigned)((color & 255)*red + .5f);
                    unsigned g = (unsigned)(((color >> 8) & 255)*green + .5f);
                    unsigned b = (unsigned)(((color >> 16) & 255)*blue + .5f);
                    ca = (unsigned)(ca*alpha + .5f);
                    color = r | (g << 8) | (b << 16) | (ca << 24);
                }
                if (!ca) continue;
                if (ca < 255) color = source_over(color, texel(q));
                memcpy(q, &color, sizeof(color));
            }
        }
    }
}

static void draw_greeting_tile(Model *m, unsigned char *dst, int width, int height, int stride,
                               const unsigned char *tex, int tw, int th, float scale, float ox, float oy,
                               int parts, MeshOutput *mesh) {
    // Draw each complete arm once. A second, faded copy darkens the outlines
    // and makes the sleeve appear to split around the head as it moves.
    spSlot **order = raised_greeting_order(m);
    if (m->clipSource) remember_authored_clips(m);
    spSlot *activeClip = NULL;
    FaceAxis axes = face_axis(m);
    for (int i = 0; i < m->s->slotsCount; ++i) {
        spSlot *slot = order[i];
        int index = slot->data->index;
        if (!slot->bone->active || !slot->attachment || slot->color.a <= 0.f ||
            !(parts & m->slotPart[index]) ||
            (m->separateBroom && broom_attachment(slot)) ||
            slot->attachment->type == SP_ATTACHMENT_CLIPPING) continue;
        if (m->clipSource) apply_authored_clip(m, &activeClip, index);
        draw_slot(m, slot, &axes, 1.f, dst, width, height, stride, tex, tw, th, scale, ox, oy, mesh);
    }
    spSkeletonClipping_clipEnd2(m->clipper);
}

// Composite atlas triangles directly into Qt's premultiplied RGBA framebuffer.
static void draw_tile(Model *m, unsigned char *dst, int width, int height, int stride, const unsigned char *tex,
                      int tw, int th, float scale, float ox, float oy, int parts, MeshOutput *mesh) {
    // The caller clears the previous pose and supplies a transparent tile.
    parts = visible_parts(m, parts);
    if ((m->streamMouth && (m->contactAimed[0] || m->contactAimed[1])) ||
        (m->greeting > .001f && m->greeting > m->lift && !m->handsBehindHead && !m->danceArmInFront)) {
        draw_greeting_tile(m, dst, width, height, stride, tex, tw, th, scale, ox, oy, parts, mesh);
        return;
    }
    int slots = m->s->slotsCount;
    // The base rig draws the face over the hands. Bring the raised glove and
    // sleeve forward gradually so the contact stays visible as the arm lifts.
    // The unmirrored model faces +X. Qt mirrors the final composite as a unit.
    int farSide = m->armCount <= 1 || m->arm[1]->worldX > m->arm[0]->worldX ? 1 : 0;
    spSlot **order = m->s->drawOrder;
    // Talulah's only shoulder is on the forward side of the three-quarter
    // figure. Keep that arm and its ribbon on the same layer as it rises.
    int singleForwardLift = m->armCount == 1 && m->singleArmOutward > 0.f && m->lift > .001f;
    if (m->handsBehindHead) order = nape_order(m);
    else if (singleForwardLift) order = forward_lift_order(m);
    if (m->clipboardBehindHead) {
        // Muelsyse carries the board up to eye level. Keep her notes in hand
        // but place them below the first head layer, outside the eye clips.
        int head = slots, board = slots;
        for (int i=0; i<slots; ++i) {
            if (order[i] == m->clipboard) board = i;
            if (head == slots && m->greetingLayer[order[i]->data->index] == 3 && order[i]->attachment) head = i;
        }
        if (head < board && board < slots) {
            memcpy(m->greetingOrder, order, slots*sizeof(*order));
            memmove(m->greetingOrder+head+1, order+head, (board-head)*sizeof(*order));
            m->greetingOrder[head] = m->clipboard;
            order = m->greetingOrder;
        }
    }
    if (m->danceArmInFront) {
        // Stable partition, so opaque slots and their antialiased edges are
        // composited just once. Preserve the authored order within each group.
        int n = 0;
        for (int foreground=0; foreground<=1; ++foreground) {
            for (int i=0; i<slots; ++i) {
                spSlot *slot = m->s->drawOrder[i];
                if ((m->greetingLayer[slot->data->index] == 2-farSide) == foreground)
                    m->greetingOrder[n++] = slot;
            }
        }
        order = m->greetingOrder;
    }
    if (m->coatArmAnchor) order = coat_arm_order(m, order);
    int reordered = m->clipSource && order != m->s->drawOrder;
    if (reordered) remember_authored_clips(m);
    float front = fminf(1, fmaxf(0, (m->lift-.30f)/.65f));
    if (m->handsBehindHead || singleForwardLift) front = 0.f;
    FaceAxis axes = face_axis(m);
    for (int pass = 0; pass < (front > 0.f ? 2 : 1); ++pass) {
        spSlot *activeClip = NULL;
        for (int i = 0; i < slots; ++i) {
            spSlot *slot = order[i];
            spAttachment *a = slot->attachment;
            if (slot->bone->active && a) {
                if (a->type == SP_ATTACHMENT_CLIPPING) {
                    if (!reordered) spSkeletonClipping_clipStart(m->clipper, slot, (spClippingAttachment*)a);
                } else if (!(m->separateBroom && broom_attachment(slot)) &&
                           (parts & m->slotPart[slot->data->index])) {
                    int raised = front > 0.f && lifted_slot(m, slot, m->liftedSide);
                    float opacity = pass ? (raised ? front : 0.f) : (raised && front >= 1.f ? 0.f : 1.f);
                    if (opacity > 0.f) {
                        if (reordered) apply_authored_clip(m, &activeClip, slot->data->index);
                        draw_slot(m, slot, &axes, opacity, dst, width, height, stride, tex, tw, th, scale, ox, oy, mesh);
                    }
                }
            }
            // An invisible or empty end slot still terminates the clipping interval.
            if (!reordered) spSkeletonClipping_clipEnd(m->clipper, slot);
        }
        spSkeletonClipping_clipEnd2(m->clipper);
    }
}

void model_draw_tile(Model *m, unsigned char *dst, int width, int height, int stride, const unsigned char *tex,
                     int tw, int th, float scale, float ox, float oy) {
    draw_tile(m, dst, width, height, stride, tex, tw, th, scale, ox, oy, -1, NULL);
}

void model_draw_mesh_tile(Model *m, unsigned char *dst, int width, int height, int stride, const unsigned char *tex,
                          int tw, int th, float scale, float ox, float oy, MeshVertex *vertices, int vertexCapacity,
                          uint32_t *indices, int indexCapacity, int *counts) {
    MeshOutput mesh = {vertices, indices, vertexCapacity, indexCapacity, 0, 0};
    draw_tile(m, dst, width, height, stride, tex, tw, th, scale, ox, oy, -1, &mesh);
    counts[0] = mesh.vertexCount;
    counts[1] = mesh.indexCount;
}

void model_draw_parts_tile(Model *m, unsigned char *dst, int width, int height, int stride,
                           const unsigned char *tex, int tw, int th, float scale, float ox, float oy, int parts) {
    draw_tile(m, dst, width, height, stride, tex, tw, th, scale, ox, oy, parts, NULL);
}

void model_draw_arm_tile(Model *m, unsigned char *dst, int width, int height, int stride,
                         const unsigned char *tex, int tw, int th, float scale, float ox, float oy, int side) {
    draw_tile(m, dst, width, height, stride, tex, tw, th, scale, ox, oy, arm_parts(m->armCount == 1 ? 0 : side), NULL);
}

void model_draw_broom_tile(Model *m, unsigned char *dst, int width, int height, int stride,
                          const unsigned char *tex, int tw, int th, float scale, float ox, float oy) {
    const FaceAxis axes = {0.f, 1.f};
    for (int i=0; i<m->s->slotsCount; ++i) {
        spSlot *slot = m->s->drawOrder[i];
        if (slot->bone->active && slot->color.a > 0.f && broom_attachment(slot))
            draw_slot(m, slot, &axes, 1.f, dst, width, height, stride, tex, tw, th, scale, ox, oy, NULL);
    }
}

void model_draw(Model *m, unsigned char *dst, int size, const unsigned char *tex,
                int tw, int th, float scale, float ox, float oy) {
    memset(dst, 0, (size_t)size*size*4);
    model_draw_tile(m, dst, size, size, size, tex, tw, th, scale, ox, oy);
}

// World-space animation landmarks for an independently illustrated paper doll.
void model_costume_pose(Model *m, float *points) {
    spBone *bones[] = {m->head, m->chest, m->waist, m->arm[0], m->forearm[0], m->hand[0],
                       m->arm[1], m->forearm[1], m->hand[1], m->thigh[0], m->shin[0], m->ankle[0],
                       m->thigh[1], m->shin[1], m->ankle[1]};
    for (int i = 0; i < 15; ++i) {
        points[2*i] = bones[i]->worldX;
        points[2*i+1] = -bones[i]->worldY;
    }
    for (int side = 0; side < 2; ++side) {
        float palm[2];
        model_palm(m, side, palm);
        points[10+6*side] = palm[0];
        points[11+6*side] = -palm[1];
        spBone_localToWorld(m->tread[side], m->sole[side].x, m->sole[side].y,
                            &points[30+2*side], &points[31+2*side]);
        points[31+2*side] *= -1;
    }
    points[34] = atan2f(-m->head->c, m->head->a)*57.29578f;
    points[35] = m->danceSmile;
}

static int pose_bounds(Model *m, float *bounds, int parts, float margin, int broom) {
    parts = visible_parts(m, parts);
    float left=FLT_MAX, bottom=FLT_MAX, right=-FLT_MAX, top=-FLT_MAX;
    for (int i=0; i<m->s->slotsCount; ++i) {
        spSlot *slot=m->s->slots[i];
        if (!slot->bone->active || slot->color.a<=0.f) continue;
        if ((broom || m->separateBroom) && broom_attachment(slot) != broom) continue;
        if (!(parts & m->slotPart[i])) continue;
        const float *uv; const unsigned short *tri; int count;
        int n=posed_geometry(m,slot,m->vertices,&uv,&tri,&count);
        extend_broom(m, slot, m->vertices, n);
        for (int j=0; j<n; j+=2) {
            float x=m->vertices[j], y=m->vertices[j+1];
            left=fminf(left,x); right=fmaxf(right,x);
            bottom=fminf(bottom,y); top=fmaxf(top,y);
        }
    }
    if (left == FLT_MAX) {
        memset(bounds, 0, 4*sizeof(*bounds));
        return 0;
    }
    bounds[0]=left-margin;
    bounds[1]=top+margin;
    bounds[2]=right+margin;
    bounds[3]=bottom-margin;
    return 1;
}

// Include expression warps around mouths and eyebrows in the full frame.
void model_pose_bounds(Model *m, float *bounds) {
    pose_bounds(m, bounds, -1, 12.f, 0);
}

int model_parts_bounds(Model *m, int parts, float *bounds) {
    return pose_bounds(m, bounds, parts, (parts & PART_HEAD) ? 12.f : 0.f, 0);
}

int model_arm_bounds(Model *m, int side, float *bounds) {
    return pose_bounds(m, bounds, arm_parts(m->armCount == 1 ? 0 : side), 0.f, 0);
}

int model_broom_bounds(Model *m, float *bounds) {
    return m->broom > 0.f && pose_bounds(m, bounds, -1, 2.f, 1);
}

#include "room.h"
