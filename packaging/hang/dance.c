// Compile this translation unit in place of pose.c to bake the dance sheets.
#include "pose.c"

int dance_turn_bone(Model *m, const char *name, float degrees) {
    spBone *bone = spSkeleton_findBone(m->s, name);
    if (!bone) return 0;
    rotate_tree(m, bone, degrees);
    return 1;
}

int dance_bind_legs(Model *m, const char **names) {
    for (int side=0; side<2; ++side) {
        spBone **chain[] = {&m->thigh[side], &m->shin[side], &m->ankle[side]};
        for (int part=0; part<3; ++part) {
            spBone *bone = spSkeleton_findBone(m->s, names[3*side+part]);
            if (!bone) return 0;
            *chain[part] = bone;
            m->legGroup[bone->data->index] = 3*side+part+1;
        }
    }
    for (int i=0; i<m->s->bonesCount; ++i) {
        spBone *bone = m->s->bones[i];
        if (!m->legGroup[i] && bone->parent)
            m->legGroup[i] = m->legGroup[bone->parent->data->index];
    }
    return 1;
}

void dance_hips(Model *m, float shiftX, float shiftY, float leftX, float leftY,
                float rightX, float rightY) {
    float offsetX[] = {leftX, rightX}, offsetY[] = {leftY, rightY};
    for (int i=0; i<m->s->bonesCount; ++i) {
        spBone *bone = m->s->bones[i];
        CONST_CAST(float, bone->worldX) += shiftX;
        CONST_CAST(float, bone->worldY) += shiftY;
    }
    for (int i=0; i<2; ++i) {
        spBone *h=m->thigh[i], *k=m->shin[i], *foot=m->ankle[i];
        float ux=k->worldX-h->worldX, uy=k->worldY-h->worldY;
        float vx=foot->worldX-k->worldX, vy=foot->worldY-k->worldY;
        float x=ux+vx+offsetX[i]-shiftX, y=uy+vy+offsetY[i]-shiftY;
        float distance=hypotf(x,y), upper=hypotf(ux,uy), lower=hypotf(vx,vy);
        if (distance < .001f || upper < .001f || lower < .001f) continue;
        float reach=fmaxf(fabsf(upper-lower)+.01f,fminf(upper+lower,distance));
        float along=(upper*upper-lower*lower+reach*reach)/(2.f*reach);
        // Keep the bend on the side of the knee in this character's authored pose.
        float bend=copysignf(sqrtf(fmaxf(0.f,upper*upper-along*along)),(ux+vx)*uy-(uy+vy)*ux);
        float kneeX=(x*along-y*bend)/distance, kneeY=(y*along+x*bend)/distance;
        rotate_leg(m,i,turn_toward(ux,uy,kneeX,kneeY),
                   turn_toward(vx,vy,x*reach/distance-kneeX,y*reach/distance-kneeY),0.f);
    }
}
