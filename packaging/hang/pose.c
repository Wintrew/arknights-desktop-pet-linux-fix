// Offline tool. Use the same Spine loader and premultiplied mesh rasterizer as the pet.
#include "../../native/amiya.c"

typedef struct {
    Model model;
    spBone *articulation, *hinge;
} BakeModel;

Model *hang_open(const char *a, int len, unsigned char *s, int size) {
    Model *m = calloc(1, sizeof(BakeModel));
    if (!m) return NULL;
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
    if (!m->idle) m->idle = spSkeletonData_findAnimation(m->data, "Relax");
    m->legGroup = calloc(m->s->bonesCount, 1);
    if (!m->idle || !m->vertices || !m->legGroup) goto fail;
    return m;
fail:
    model_close(m);
    return NULL;
}

// The ensemble baker samples named clips on the original mesh and attachments.
const char *hang_clip(Model *m, int index) {
    if (index < 0 || index >= m->data->animationsCount) return NULL;
    return m->data->animations[index]->name;
}

int hang_select(Model *m, const char *clip) {
    spAnimation *animation = spSkeletonData_findAnimation(m->data, clip);
    if (animation) m->idle = animation;
    return animation != NULL;
}

int hang_panel(Model *m, const char *torso, const char *slot, const char *anchor) {
    m->chest = spSkeleton_findBone(m->s, torso);
    return model_bind_drape(m, slot, anchor);
}

// Some rigs parent the visible forearm to an offset control while the
// elbow sits on a sibling. Rotate the full subtree around the actual seam.
int hang_hinge(Model *m, const char *branch, const char *hinge) {
    BakeModel *b = (BakeModel*)m;
    b->articulation = spSkeleton_findBone(m->s, branch);
    b->hinge = spSkeleton_findBone(m->s, hinge);
    return b->articulation && b->hinge;
}

static spBone *pivot(Model *m, spBone *bone) {
    BakeModel *b = (BakeModel*)m;
    return bone == b->articulation ? b->hinge : bone;
}

void hang_reset(Model *m, float phase) {
    spSkeleton_setToSetupPose(m->s);
    spAnimation_apply(m->idle, m->s, -1.f, m->idle->duration * phase, 0,
                      NULL, NULL, 1.f, SP_MIX_BLEND_REPLACE, SP_MIX_DIRECTION_IN);
    spSkeleton_updateWorldTransform(m->s);
    capture_drapes(m);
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

// Several source Idle clips include bowing or strumming. Sample the
// original head, hair and face timelines, holding all other timelines at
// their authored first pose. A null branch plays a verified full idle.
float hang_quiet(Model *m, const char *branch, float phase) {
    spBone *root = branch ? spSkeleton_findBone(m->s, branch) : NULL;
    if (branch && !root) return 0.f;
    spSkeleton_setToSetupPose(m->s);
    for (int i=0; i<m->idle->timelinesCount; ++i) {
        const spTimeline *track = m->idle->timelines[i];
        spBone *bone = NULL;
        int slot = -1;
        switch (track->type) {
            case SP_TIMELINE_ROTATE:
            case SP_TIMELINE_TRANSLATE:
            case SP_TIMELINE_SCALE:
            case SP_TIMELINE_SHEAR: bone = m->s->bones[((const spBaseTimeline*)track)->boneIndex]; break;
            case SP_TIMELINE_ATTACHMENT: slot = ((const spAttachmentTimeline*)track)->slotIndex; break;
            case SP_TIMELINE_COLOR: slot = ((const spColorTimeline*)track)->slotIndex; break;
            case SP_TIMELINE_TWOCOLOR: slot = ((const spTwoColorTimeline*)track)->slotIndex; break;
            case SP_TIMELINE_DEFORM: slot = ((const spDeformTimeline*)track)->slotIndex; break;
            default: break;
        }
        if (slot >= 0) bone = m->s->slots[slot]->bone;
        float t = (!root || descendant(bone, root)) ? m->idle->duration * phase : 0.f;
        spTimeline_apply(track, m->s, -1.f, t, NULL, NULL, 1.f, SP_MIX_BLEND_REPLACE, SP_MIX_DIRECTION_IN);
    }
    spSkeleton_updateWorldTransform(m->s);
    return m->idle->duration;
}

static void rotate_tree(Model *m, spBone *root, float deg) {
    float angle = deg * .017453293f, c = cosf(angle), s = sinf(angle);
    spBone *joint = pivot(m, root);
    float x = joint->worldX, y = joint->worldY;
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
             float side, float spread, float progress, float *pos, int measure) {
    spBone *arm=spSkeleton_findBone(m->s,armName), *forearm=spSkeleton_findBone(m->s,elbowName);
    spSlot *palm=spSkeleton_findSlot(m->s,palmName);
    if (!arm || !forearm || !palm || !palm->attachment) return 0;
    spBone *elbow=pivot(m,forearm);
    float px,py;
    palm_center(m,palm,&px,&py);
    float ax=arm->worldX, ay=arm->worldY;
    // Some costumes paint each whole limb on one rigid sprite. Swing it
    // about the shoulder, using the distal half as the grip, without IK.
    if (arm == forearm) {
        float angle=2.15f*(progress-.5f);
        float x=side*cosf(angle), y=sinf(angle);
        float reach=1.75f*hypotf(px-ax,py-ay);
        if (!measure) rotate_tree(m,arm,turn_toward(px-ax,py-ay,x,y));
        pos[0]=ax+reach*x;
        pos[1]=ay+reach*y;
        return 1;
    }
    float ux=elbow->worldX-ax, uy=elbow->worldY-ay;
    float fx=px-elbow->worldX, fy=py-elbow->worldY;
    float upper=hypotf(ux,uy), lower=hypotf(fx,fy), len=upper+lower;
    if (measure) {
        pos[0]=ax+side*spread*len;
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
    rotate_tree(m, forearm, turn_toward(px-elbow->worldX,py-elbow->worldY,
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
    if (hip == knee) {
        rotate_tree(m,hip,side*62.f*(1.f-t));
        return 1;
    }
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
               float scale, int feetOnly, const char *hand1, const char *hand2,
               const char *graspRoot1, const char *graspRoot2,
               const char *footSlot1, const char *footSlot2) {
    memset(out,0,(size_t)dim*dim*4);
    const FaceAxis axes={0.f,1.f};
    spBone *grasp1=graspRoot1 ? spSkeleton_findBone(m->s,graspRoot1) : NULL;
    spBone *grasp2=graspRoot2 ? spSkeleton_findBone(m->s,graspRoot2) : NULL;
    spSlot *boot1=footSlot1 ? spSkeleton_findSlot(m->s,footSlot1) : NULL;
    spSlot *boot2=footSlot2 ? spSkeleton_findSlot(m->s,footSlot2) : NULL;
    for (int pass=0; pass<(feetOnly||!hand1 ? 1:2); ++pass) {
      for(int j=0;j<m->s->slotsCount;++j) {
        spSlot *s=m->s->drawOrder[j];spAttachment *a=s->attachment;
        // The fingers curl around the near side of the ledge. Draw these
        // in the foreground, so a wide hair mesh cannot hide both grips.
        Drape *panel = m->drapeBySlot ? m->drapeBySlot[s->data->index] : NULL;
        int grasp = hand1 && (!panel || panel->anchor != m->chest) && (!strcmp(s->data->name,hand1) ||
                              (hand2 && !strcmp(s->data->name,hand2)) ||
                              descendant(s->bone,grasp1) || descendant(s->bone,grasp2));
        if (!feetOnly && ((pass == 1) != grasp)) continue;
        if (feetOnly && (footSlot1 ? s != boot1 && s != boot2 :
                         !strstr(s->data->name,"Foot") && !strstr(s->data->name,"Shoes"))) continue;
        if (s->bone->active && a) {
            if (a->type==SP_ATTACHMENT_CLIPPING) spSkeletonClipping_clipStart(m->clipper,s,(spClippingAttachment*)a);
            else draw_slot(m,s,&axes,1.f,out,dim,dim,dim,tex,tw,th,scale,dim*.5f,dim*.72f,NULL);
        }
        spSkeletonClipping_clipEnd(m->clipper,s);
    }
      spSkeletonClipping_clipEnd2(m->clipper);
    }
}
