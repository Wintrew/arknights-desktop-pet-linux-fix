// Offline tool. Use the same Spine loader and premultiplied mesh rasterizer as the pet.
#include "../../native/amiya.c"

Model *hang_open(const char *a, int len, unsigned char *s, int size) {
    Model *m = calloc(1, sizeof(*m));
    m->clipper = spSkeletonClipping_create();
    m->atlas = spAtlas_create(a, len, "", NULL);
    if (!m->atlas) goto fail;
    spSkeletonBinary *reader = spSkeletonBinary_create(m->atlas);
    m->data = spSkeletonBinary_readSkeletonData(reader, s, size);
    spSkeletonBinary_dispose(reader);
    if (!m->data) goto fail;
    m->s = spSkeleton_create(m->data);
    m->vertices = calloc(32768, sizeof(float));
    m->idle = spSkeletonData_findAnimation(m->data, "Idle");
    m->legGroup = calloc(m->s->bonesCount, 1);
    if (!m->idle || !m->vertices || !m->legGroup) goto fail;
    return m;
fail:
    model_close(m);
    return NULL;
}

void hang_reset(Model *m, float phase) {
    spSkeleton_setToSetupPose(m->s);
    spAnimation_apply(m->idle, m->s, -1.f, m->idle->duration * phase, 0,
                      NULL, NULL, 1.f, SP_MIX_BLEND_REPLACE, SP_MIX_DIRECTION_IN);
    spSkeleton_updateWorldTransform(m->s);
}

void hang_hide(Model *m, const char *prefix) {
    for (int i=0; i<m->s->slotsCount; ++i) {
        spSlot *slot = m->s->slots[i];
        if (!strncmp(slot->data->name, prefix, strlen(prefix))) spSlot_setAttachment(slot, NULL);
    }
}

static int descendant(spBone *b, spBone *root) {
    for (; b; b=b->parent) if (b == root) return 1;
    return 0;
}

static void rotate_tree(Model *m, spBone *root, float deg) {
    float angle = deg * .017453293f, c = cosf(angle), s = sinf(angle);
    float x = root->worldX, y = root->worldY;
    for (int i=0; i<m->s->bonesCount; ++i) {
        spBone *bone = m->s->bones[i];
        if (!descendant(bone, root)) continue;
        float dx = bone->worldX-x, dy = bone->worldY-y;
        CONST_CAST(float, bone->worldX) = x+c*dx-s*dy;
        CONST_CAST(float, bone->worldY) = y+s*dx+c*dy;
        spBone_rotateWorld(bone, deg);
    }
}

static void palm_center(Model *m, spSlot *palm, float *x, float *y) {
    const float *uv; const unsigned short *tri;
    int ct, n=geometry(palm, m->vertices, &uv, &tri, &ct);
    if (!n) { *x=palm->bone->worldX; *y=palm->bone->worldY; return; }
    *x = *y = 0.f;
    for (int i=0; i<n; i+=2) {
        *x += m->vertices[i]; *y += m->vertices[i+1];
    }
    *x /= n/2; *y /= n/2;
}

// Two-link solve uses the visible palm, rather than the often offset wrist origin.
int hang_arm(Model *m, const char *armName, const char *elbowName, const char *palmName,
             float side, float progress, float *pos, int measure) {
    spBone *arm=spSkeleton_findBone(m->s,armName), *elbow=spSkeleton_findBone(m->s,elbowName);
    spSlot *palm=spSkeleton_findSlot(m->s,palmName);
    if (!arm || !elbow || !palm || !palm->attachment) return 0;
    float px,py;
    palm_center(m,palm,&px,&py);
    float ax=arm->worldX, ay=arm->worldY;
    float ux=elbow->worldX-ax, uy=elbow->worldY-ay;
    float fx=px-elbow->worldX, fy=py-elbow->worldY;
    float upper=hypotf(ux,uy), lower=hypotf(fx,fy), len=upper+lower;
    if (measure) {
        pos[0]=ax+side*.63f*len;
        pos[1]=ay+len*(-.36f+1.12f*progress);
        return 1;
    }
    float dx=pos[0]-ax, dy=pos[1]-ay, length=hypotf(dx,dy);
    float reach=fminf(length,len-.02f);
    float along=(upper*upper-lower*lower+reach*reach)/(2.f*reach);
    float perp=sqrtf(fmaxf(0.f,upper*upper-along*along));
    float ex=(dx*along+side*dy*perp)/length, ey=(dy*along-side*dx*perp)/length;
    rotate_tree(m, arm, turn_toward(ux,uy,ex,ey));
    palm_center(m,palm,&px,&py);
    rotate_tree(m, elbow, turn_toward(px-elbow->worldX,py-elbow->worldY,
                ax+dx*reach/length-elbow->worldX,ay+dy*reach/length-elbow->worldY));
    palm_center(m,palm,&pos[0],&pos[1]);
    return 1;
}

// The original skeletons mix parented feet and independent IK-controlled shoes.
int hang_leg(Model *m, const char *hipName, const char *kneeName, const char *ankleName,
             float side, float t) {
    spBone *hip=spSkeleton_findBone(m->s,hipName), *knee=spSkeleton_findBone(m->s,kneeName);
    spBone *ankle=spSkeleton_findBone(m->s,ankleName);
    if (!hip || !knee || !ankle) return 0;
    m->thigh[0]=hip; m->shin[0]=knee; m->ankle[0]=ankle;
    for (int j=0;j<m->s->bonesCount;++j) {
        spBone *b=m->s->bones[j];
        m->legGroup[j]=descendant(b,ankle)?3:descendant(b,knee)?2:descendant(b,hip)?1:0;
    }
    // Begin knees up and heels tucked, allowing the knees to uncurl just behind the hips.
    float thigh=(side*(60.f*(1.f-t)+6.f))* .017453293f;
    float shin=(-side*(67.f*(1.f-t)+3.f))* .017453293f;
    float u=turn_toward(knee->worldX-hip->worldX,knee->worldY-hip->worldY,sinf(thigh),-cosf(thigh));
    float l=turn_toward(ankle->worldX-knee->worldX,ankle->worldY-knee->worldY,sinf(shin),-cosf(shin));
    rotate_leg(m,0,u,l,-side*12.f*(1.f-t));
    return 1;
}

void hang_draw(Model *m, unsigned char *out, int dim, const unsigned char *tex, int tw, int th,
               float scale, int feetOnly, const char *hand1, const char *hand2, const char *elbow1, const char *elbow2) {
    memset(out,0,(size_t)dim*dim*4);
    EyeLine eyes={0,1,{0,0}};
    spBone *fore1=elbow1 ? spSkeleton_findBone(m->s,elbow1) : NULL;
    spBone *fore2=elbow2 ? spSkeleton_findBone(m->s,elbow2) : NULL;
    for (int pass=0; pass<(feetOnly||!hand1 ? 1:2); ++pass) {
      for(int j=0;j<m->s->slotsCount;++j) {
        spSlot *s=m->s->drawOrder[j];spAttachment *a=s->attachment;
        // The fingers curl around the near side of the ledge. Draw these
        // in the foreground, so a wide hair mesh cannot hide both grips.
        int grasp = hand1 && (!strcmp(s->data->name,hand1) ||
                              (hand2 && !strcmp(s->data->name,hand2)) ||
                              descendant(s->bone,fore1) || descendant(s->bone,fore2));
        if (!feetOnly && ((pass == 1) != grasp)) continue;
        if (feetOnly && !strstr(s->data->name,"Foot") && !strstr(s->data->name,"Shoes")) continue;
        if (s->bone->active && a) {
            if (a->type==SP_ATTACHMENT_CLIPPING) spSkeletonClipping_clipStart(m->clipper,s,(spClippingAttachment*)a);
            else draw_slot(m,s,&eyes,1.f,out,dim,dim,dim,tex,tw,th,scale,dim*.5f,dim*.72f);
        }
        spSkeletonClipping_clipEnd(m->clipper,s);
    }
      spSkeletonClipping_clipEnd2(m->clipper);
    }
}
