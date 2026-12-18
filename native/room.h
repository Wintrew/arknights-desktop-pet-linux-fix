// Static room meshes use the same packed RGBA sampler as the character renderer.
// The camera has already projected x/y. Depth t runs from 0 (near) to 1 (far).
#ifndef DESKPET_ROOM_H
#define DESKPET_ROOM_H

enum { ROOM_OPAQUE, ROOM_MASK, ROOM_BLEND, ROOM_SHADOW, ROOM_LIGHT, ROOM_WALL, ROOM_FLOOR, ROOM_FRAME };

typedef struct {
    float x, y, t, u, v;
} RoomVertex;

// Transform an immutable XYZUV stream in one pass. Keep the room math in
// double precision until writing the same float vertices the rasterizer uses.
void room_project(const RoomVertex *src, RoomVertex *dst, int count, int rotation,
                  double model_w, double model_d, double x0, double y0, double z0,
                  double center, double half_cols, double rows, double unit,
                  double near_y, double far_scale, double span) {
    const double perspective = 1./far_scale-1.;
    for (int i=0; i<count; ++i) {
        double x=src[i].x, z=src[i].t;
        if (rotation==1) { x=model_d-src[i].t; z=src[i].x; }
        else if (rotation==2) { x=model_w-x; z=model_d-z; }
        else if (rotation==3) { x=src[i].t; z=model_w-src[i].x; }
        z=fmin(z+z0, rows*1.9);
        double scale=1./(1.+(1.-z/rows)*perspective);
        double t=(1.-scale)/(1.-far_scale);
        dst[i].x=(float)(center+(x+x0-half_cols)*unit*scale);
        dst[i].y=(float)(near_y-span*t-(src[i].y+y0)*unit*scale);
        dst[i].t=(float)t;
        dst[i].u=src[i].u;
        dst[i].v=src[i].v;
    }
}

typedef struct {
    const unsigned char *pixels;
    int width, height, stride, mode;
    float cutoff, tint[4], far_scale;
} RoomMaterial;

// Clamp UVs at the image border, including the half texel at each end.
static uint32_t room_sample(const RoomMaterial *m, float u, float v) {
    float x = fminf(m->width-1, fmaxf(0, u*m->width-.5f));
    float y = fminf(m->height-1, fmaxf(0, v*m->height-.5f));
    int ix = (int)x, iy = (int)y;
    unsigned fx = (unsigned)((x-ix)*256+.5f), fy = (unsigned)((y-iy)*256+.5f);
    const unsigned char *p = m->pixels + (size_t)iy*m->stride + 4*ix;
    const unsigned char *q = iy+1 < m->height ? p+m->stride : p;
    int step = ix+1 < m->width ? 4 : 0;
    uint64_t top = lerp_rgba(expand_rgba(texel(p)), expand_rgba(texel(p+step)), fx);
    uint64_t bot = lerp_rgba(expand_rgba(texel(q)), expand_rgba(texel(q+step)), fx);
    uint64_t rgba = lerp_rgba(top, bot, fy);
    return (uint32_t)(rgba | (rgba >> 24));
}

static inline int room_edge(float pos, int size) {
    return (int)ceilf(fminf(size, fmaxf(0.f, pos-.5f)));
}

// One-row light textures are falloff ramps on UV spheres. Sample by the
// sphere normal's view component, so the UV seam cannot light up one side.
static float room_glow(const RoomVertex *p) {
    return fabsf(sinf(6.2831853f*p->u)*sinf(3.14159265f*p->v));
}

// Glass panels are selectable in the editor. Only solid fragments should
// cut holes in the operator window, including when seated behind a divider.
enum { ROOM_NO_HIT, ROOM_SOLID_HIT, ROOM_GLASS_HIT };

// Textures have straight alpha. The destination is RGBA8888 premultiplied.
static int room_fragment(const RoomMaterial *m, unsigned char *dst, uint32_t rgba) {
    float alpha = (rgba >> 24)*m->tint[3]/255.f;
    if (m->mode == ROOM_MASK && alpha < m->cutoff) return 0;
    if (m->mode == ROOM_SHADOW || m->mode == ROOM_LIGHT) {
        for (int i=0; i<3; ++i) {
            float c = ((rgba >> (i*8)) & 255)*m->tint[i];
            float out = m->mode == ROOM_SHADOW ? dst[i]*(1-alpha*(1-c/255.f)) : dst[i]+c*alpha;
            dst[i] = (unsigned char)fminf(out+.5f, dst[3]);
        }
        return 0;
    }
    if (m->mode >= ROOM_WALL) {
        rgba |= 0xff000000u;
        memcpy(dst, &rgba, sizeof(rgba));
        return 1;
    }
    if (m->mode != ROOM_BLEND) alpha = 1.f;
    if (alpha < .5f/255.f) return 0;
    uint32_t color = (unsigned)(alpha*255+.5f) << 24;
    for (int i=0; i<3; ++i) {
        float c = ((rgba >> (8*i)) & 255)*m->tint[i];
        color |= (unsigned)(fminf(255.f,c)*alpha+.5f) << (8*i);
    }
    if (alpha < 1.f) color = source_over(color, texel(dst));
    memcpy(dst, &color, sizeof(color));
    if (alpha < .25f) return ROOM_NO_HIT;
    return alpha < .7f ? ROOM_GLASS_HIT : ROOM_SOLID_HIT;
}

// Color compositing uses a float z-buffer. The byte depth exported for live
// character occlusion is separate so the room shell never hides a walking pet.
int room_draw_region(int width, int height, unsigned char *image, float *z,
                     unsigned char *depth, uint16_t *pick, int item,
                     const RoomVertex *vertices, int count, const uint32_t *indices, int n,
                     const RoomMaterial *m, int x0, int y0, int x1, int y1) {
    // Clip only the scan loops. Keep full-frame coordinates for lighting,
    // interpolation and edge rounding so an edit matches a full redraw.
    if (x0<0 || y0<0 || x1>width || y1>height || x0>x1 || y0>y1) return 0;
    const float perspective = 1.f - m->far_scale;
    for (int j=0; j<n; j+=3) {
        uint32_t a=indices[j], b=indices[j+1], c=indices[j+2];
        if (a >= (uint32_t)count || b >= (uint32_t)count || c >= (uint32_t)count) return 0;
        const RoomVertex *p=&vertices[a], *q=&vertices[b], *r=&vertices[c], *tmp;
        // Scan both edges from their upper endpoint to avoid seams on adjacent faces.
        if (p->y > q->y) { tmp=p; p=q; q=tmp; }
        if (q->y > r->y) { tmp=q; q=r; r=tmp; }
        if (p->y > q->y) { tmp=p; p=q; q=tmp; }
        float bx=q->x-p->x, by=q->y-p->y, cx=r->x-p->x, cy=r->y-p->y;
        float det=bx*cy-by*cx;
        if (!isfinite(det) || fabsf(det)<1.e-6f) continue;
        int top=room_edge(p->y,height), bottom=room_edge(r->y,height);
        if (top<y0) top=y0;
        if (bottom>y1) bottom=y1;
        if (top>=bottom) continue;
        float slope=cx/cy;
        float upper=by>0 ? bx/by : 0, lower=r->y>q->y ? (r->x-q->x)/(r->y-q->y) : 0;
        // A subtle top-left key light separates furniture faces. Estimate the
        // screen-space normal from depth gradients, leaving front faces neutral.
        RoomMaterial face=*m;
        float ua=p->u, ub=q->u, uc=r->u;
        if (m->mode == ROOM_LIGHT && m->height == 1 && m->width > 1) {
            ua=room_glow(p); ub=room_glow(q); uc=room_glow(r);
            // Both halves of the volume contribute to the same pixel.
            face.tint[3] *= .075f;
        } else if (m->mode == ROOM_OPAQUE || m->mode == ROOM_MASK) {
            float factor=.27f*width/det;
            float nx=factor*(cy*(q->t-p->t)-by*(r->t-p->t));
            float ny=factor*(cx*(q->t-p->t)-bx*(r->t-p->t));
            float lit=(.4f+ny-.3f*nx)/sqrtf(1.f+nx*nx+ny*ny);
            float gain=.948f+.13f*fmaxf(0.f,lit);
            for (int i=0; i<3; ++i) face.tint[i] *= gain;
        }
        // Reciprocal homogeneous w is linear in screen space, as are u/w and v/w.
        float wa=1-perspective*p->t, wb=1-perspective*q->t, wc=1-perspective*r->t;
        for (int y=top; y<bottom; ++y) {
            float py=y+.5f-p->y;
            float first=p->x+py*slope;
            float last=y+.5f<q->y ? p->x+py*upper : q->x+(y+.5f-q->y)*lower;
            int left=room_edge(fminf(first,last),width), right=room_edge(fmaxf(first,last),width);
            if (left<x0) left=x0;
            if (right>x1) right=x1;
            for (int x=left; x<right; ++x) {
                int at=y*width+x;
                float px=x+.5f-p->x;
                float b1=(px*cy-py*cx)/det, b2=(bx*py-by*px)/det, b0=1-b1-b2;
                float t=p->t+(q->t-p->t)*b1+(r->t-p->t)*b2;
                if (!isfinite(t) || t > z[at]+1.e-6f) continue;
                float w=1-perspective*t;
                if (w<.01f) continue;
                b0*=wa; b1*=wb; b2*=wc;
                float u=(ua*b0+ub*b1+uc*b2)/w;
                float v=(p->v*b0+q->v*b1+r->v*b2)/w;
                int hit=room_fragment(&face,image+4*at,room_sample(m,u,v));
                if (hit == ROOM_NO_HIT) continue;
                z[at]=t;
                int prop=item && m->mode < ROOM_WALL;
                if (hit == ROOM_SOLID_HIT)
                    depth[at]=prop ? (unsigned char)(255*fminf(1,fmaxf(0,t))+.5f) : 255;
                pick[at]=prop ? (uint16_t)item : 0;
            }
        }
    }
    return 1;
}

int room_draw(int width, int height, unsigned char *image, float *z,
              unsigned char *depth, uint16_t *pick, int item,
              const RoomVertex *vertices, int count, const uint32_t *indices, int n,
              const RoomMaterial *m) {
    return room_draw_region(width, height, image, z, depth, pick, item,
                            vertices, count, indices, n, m, 0, 0, width, height);
}

// Sample in logical pixel centres so native hit masks match the scaled room.
// Return false on clear tiles and avoid creating a platform bitmap that frame.
int room_occluded(const unsigned char *depth, int width, int height, int limit,
                  double x0, double y0, double dx, double dy,
                  unsigned char *mask, int stride, int cols, int rows) {
    int covered=0;
    for (int y=0; y<rows; ++y) {
        double sy=y0+y*dy;
        if (!(sy>=0 && sy<height)) continue;
        const unsigned char *src=depth+(size_t)(int)sy*width;
        unsigned char *row=mask+(size_t)y*stride;
        for (int x=0; x<cols; ++x) {
            double sx=x0+x*dx;
            if (sx>=0 && sx<width && src[(int)sx]<limit) {
                row[x>>3] |= (unsigned char)(1u<<(x&7));
                covered=1;
            }
        }
    }
    return covered;
}

// Distance to the nearest pixel on the opposite side of a visible silhouette.
// Orthogonal steps cost 3, diagonal steps 4. The first channel of the output
// doubles as scratch space until both passes are complete.
void room_outline(int width, int height, const uint16_t *ids, int stride, int item,
                  unsigned char *rgba, float pixel) {
    for (int step=1; step>=-1; step-=2) {
        for (int y=step>0 ? 0 : height-1; y>=0 && y<height; y+=step) {
            for (int x=step>0 ? 0 : width-1; x>=0 && x<width; x+=step) {
                int at=y*width+x;
                int inside=ids[y*stride+x]==item;
                int d=step>0 ? 255 : rgba[4*at];
                for (int k=0; k<4; ++k) {
                    int nx=x+(k ? k-2 : -step), ny=k ? y-step : y;
                    if (nx<0 || nx>=width || ny<0 || ny>=height) continue;
                    int same=(ids[ny*stride+nx]==item)==inside;
                    int cost=(k==1 || k==3 ? 4 : 3) + (same ? rgba[4*(ny*width+nx)] : 0);
                    if (cost<d) d=cost;
                }
                rgba[4*at]=(unsigned char)d;
            }
        }
    }
    // A pale yellow rim, a broader golden halo, and just a little light on
    // the inner edge. Distances are in logical screen pixels at any zoom.
    // A saturated distance also denotes "no boundary" in a uniform tile.
    unsigned char palette[2][256][4]={0};
    for (int inside=0; inside<=1; ++inside) {
        for (int i=0; i<255; ++i) {
            float d=(i/3.f-.5f)*pixel;
            float core=expf(-d*d/(inside ? 1.8f : 3.4f));
            float haze=expf(-d*d/(inside ? 9.f : 32.f));
            float alpha=inside ? .64f*core+.15f*haze : .58f*core+.42f*haze;
            unsigned char *p=palette[inside][i];
            p[0]=p[3]=(unsigned char)(255*alpha+.5f);
            p[1]=(unsigned char)((188+53*core)*alpha+.5f);
            p[2]=(unsigned char)((12+117*core)*alpha+.5f);
        }
    }
    for (int y=0; y<height; ++y) {
        for (int x=0; x<width; ++x) {
            unsigned char *p=rgba+4*(y*width+x);
            memcpy(p, palette[ids[y*stride+x]==item][p[0]], 4);
        }
    }
}

#endif
