"""Shared curves. Distances are Spine model units, angles are degrees, Y points up."""
from math import acos, atan2, cos, degrees, hypot, pi, sin

BPM = 185
STRIDE = 152
REST = 145.45
THIGH, SHIN, SOLE = 63, 64, 21
HIP = 19


def foot_angles(x, down, pitch=0):
    """Bake the knee solution so a plain region rig also works without a runtime IK solver."""
    r = hypot(x, down)
    if not abs(THIGH - SHIN) < r < THIGH + SHIN + .001:
        raise ValueError(f"Unreachable step {x}, {down}")
    a = atan2(x, down) + acos(min(1, (THIGH**2 + r*r - SHIN**2) / (2*THIGH*r)))
    b = -acos(min(1, (r*r - THIGH**2 - SHIN**2) / (2*THIGH*SHIN)))
    return degrees(a), degrees(b), pitch - degrees(a+b)


def walk_step(t):
    if t <= .5:
        return STRIDE * (.25 - t), 0, 0
    t = (t-.5) * 2
    h = sin(pi*t)**2
    # The derivative at each end of the swing matches the planted foot speed.
    return (-STRIDE / 4 * (cos(pi*t) + sin(2*pi*t)/pi),
            19*h, -13*h*sin(2*pi*t))


# Upper arm and elbow for near and far sides, body tilt, head tilt, weight shift.
# A shoulder angle of zero lets the upper arm hang vertically.
POSES = {
    "low":   (-18,  8,   16,  6,  0,  0,  0),
    "left":  (-93, -4,   28, 98,  6, -9,-10),
    "right": (-29,-99,   98, -3, -6,  8, 10),
    "up":    (-132,-18, 135, 15,  0,  4,  0),
    "curl":  (-24, 127,  23,-123, 1, -5,  0),
    "wave":  (-95,-62,   17, 15,  8, -6,-13),
    "punch": (-18,-12,  105, 43, -8,  5, 13),
    "open":  (-73, -6,   72, 10,  1,  5,  0),
}


def pose_at(beat, reply):
    # Four unison accents, then each dancer takes a short turn.
    order = (["open", "left", "up", "curl", "wave", "right", "low", "low"]
             if not reply else
             ["open", "left", "up", "curl", "low", "low", "punch", "left"])
    i = int(beat) % len(order)
    t = beat % 1
    before = POSES[order[i]]
    after = POSES[order[(i+1) % len(order)]]
    # Preserve the silhouette through most of the beat. Accelerate over the
    # last quarter of a beat, settle a small overshoot on the following beat.
    u = max(0., (t-.72)/.28)
    blend = u*u*(2.4-1.4*u)
    rebound = .038 * sin(pi*min(1, t/.26))
    previous = POSES[order[(i-1) % len(order)]]
    return [a + (b-a)*blend + (a-c)*rebound for c,a,b in zip(previous,before,after)]


def clip(action, costume):
    moving, dancing = action == "Move", action == "Dance"
    frames, duration = {"Move":(40, 1.), "Relax":(40, 3.2),
                        "Dance":(8*20, 8*60/BPM)}[action]
    tracks = {}
    for frame in range(frames+1):
        phase = (frame % frames) / frames
        angle = 2*pi*phase
        beat = phase*8
        clock = beat*2*pi if dancing else angle*2 if moving else angle
        rise = -cos(clock)
        t = round(frame*duration/frames, 6)

        def key(bone, kind, **values):
            dst = tracks.setdefault(bone, {}).setdefault(kind, [])
            dst.append({"time":t, **{k:round(v, 4) for k,v in values.items()}})

        def rot(bone, value):
            key(bone, "rotate", angle=value)

        if moving:
            h = 140.5 + 4.7*rise
            x = 0
            chest, head = -2.6 + 1.8*sin(clock), 2.2 - 2.3*sin(clock-.55)
        elif dancing:
            l_arm, l_elbow, r_arm, r_elbow, chest, head, x = pose_at(beat, costume["reply"])
            h = 138.25 + 6.1*rise
            chest += 1.2*sin(clock*.5)
            head += 2.4*sin(clock-.45)
        else:
            h = REST + .65*rise
            x = 1.4*sin(angle)
            chest, head = 1.5*sin(angle), -2.5*sin(angle-.65)
        key("F_Waist", "translate", x=x, y=h-REST)
        key("F_Chest", "translate", x=0, y=rise*(1.5 if not dancing else 1.9))
        rot("F_Chest", chest)
        rot("F_Head", head)
        for side, sign in [("L",1), ("R",-1)]:
            p = "F_" + side + "_"
            if moving:
                along = (phase + (.5 if side == "R" else 0)) % 1
                dx, lift, pitch = walk_step(along)
                arm = -sign*13 - 26*cos(2*pi*along-.12)
                elbow = 10 - 6*cos(2*pi*along-.27)
                wrist = -4 + 5*sin(2*pi*along-.6)
                if side == "R":
                    # Fold the far elbow during the backswing so the fist
                    # clears the hem instead of peeking out between the knees.
                    back = min(1., max(0., (.5+.5*cos(2*pi*along-.12)-.12)/.69))
                    fold = back*back*(3-2*back)
                    arm -= 52*fold
                    elbow += 88*fold
            elif dancing:
                dx = -sign*14 - x
                lift = max(0., -sign * sin(clock*.5))**3 * (1+rise)*7
                pitch = -lift*.7
                arm, elbow = (l_arm, l_elbow) if side == "L" else (r_arm, r_elbow)
                wrist = 10*sign*sin(clock-.8)
            else:
                dx, lift, pitch = -sign*10-x, 0, 0
                arm = -sign*(15 + 2.5*sin(angle-.25))
                elbow = sign*3 + 2*sin(angle-.9)
                wrist = -3 + 2*sin(angle-1.1)
            for bone, value in zip(("Leg", "Calf", "Foot"), foot_angles(dx, h-SOLE-lift, pitch)):
                rot(p+bone, value)
            rot(p+"Arm", arm)
            rot(p+"Forearm", elbow)
            rot(p+"Hand", wrist)
            # Each swappable hair piece has its own spring response.
            if costume["hair"][int(side == "R")] is None:
                continue
            spring = costume["spring"]
            lag = sin(clock-.96 + sign*.24)
            if dancing:
                swing = -(chest + head)*.6 + spring*(lag*3.6 - sign*2.2)
            elif moving:
                swing = spring*(-5.5 + 2.9*lag + 2.1*sign*sin(angle))
            else:
                swing = spring*(1.9*lag - sign*.7)
            rot(p+"Hair", swing)
            if costume["articulated_hair"]:
                # The distal half of the long tail trails the upper hinge.
                tip = (4.1 if dancing else 3.3 if moving else 1.5)*sin(clock-2.0+sign*.16)
                rot(p+"Flow", tip - .3*swing)
    # Keep constant channels small without introducing changes in the loop.
    for timelines in tracks.values():
        for name, keys in timelines.items():
            if all(tuple(k.values())[1:]==tuple(keys[0].values())[1:] for k in keys):
                timelines[name] = [keys[0], keys[-1]]
    return {"bones": tracks}
