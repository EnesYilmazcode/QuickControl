"""Hand-like cursor paths for the drawn cursor. Pure maths, no model.

People do not move a mouse in one straight, even sweep. A fast first reach
bows slightly and lands near the target, then a small correction overlaps it
and finishes the job (Meyer's submovement model). Each part follows a
minimum-jerk speed curve (Flash and Hogan), and the total time grows with the
log of the distance (Fitts's law).
"""
import math
import random

FPS = 60


def min_jerk(t):
    t = min(1.0, max(0.0, t))
    return t * t * t * (10 - 15 * t + 6 * t * t)


def duration(dist):
    """Seconds for a typical move of this many pixels."""
    return 0.14 + 0.085 * math.log2(1 + dist / 30)


def human_path(start, end, rng=random, fps=FPS):
    """Points from start (excluded) to end (included), and the frame delay."""
    (x0, y0), (x1, y1) = start, end
    dx, dy = x1 - x0, y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 4:
        return [], 0.0
    ux, uy = dx / dist, dy / dist
    clip = lambda v, m: max(-m, min(m, v))

    # Where the first reach lands: usually short, sometimes past, a bit sideways.
    along = dist + clip(rng.gauss(-0.035, 0.03) * dist, 45)
    side = clip(rng.gauss(0, 0.015) * dist, 18)
    bow = rng.choice((-1, 1)) * min(70, dist * rng.uniform(0.02, 0.08))
    lean = rng.uniform(0.8, 1.1)         # where along the way the bow is widest
    early = rng.uniform(0.78, 0.9)       # below 1 puts top speed before halfway
    fix_at = rng.uniform(0.58, 0.68)     # the correction starts before the reach ends
    reach_end = rng.uniform(0.8, 0.88)
    wobble = min(1.2, dist / 300)
    hz, phase = rng.uniform(5, 8), rng.uniform(0, math.tau)

    secs = duration(dist) * rng.uniform(0.9, 1.12)
    frames = max(4, round(secs * fps))
    points = []
    for i in range(1, frames):
        t = i / frames
        k = min_jerk((t / reach_end) ** early)
        fix = min_jerk((t - fix_at) / (1 - fix_at))
        a = along * k + (dist - along) * fix
        s = side * k - side * fix + bow * math.sin(math.pi * k ** lean)
        s += wobble * math.sin(math.tau * hz * t * secs + phase) * math.sin(math.pi * t)
        points.append((round(x0 + ux * a - uy * s), round(y0 + uy * a + ux * s)))
    points.append((x1, y1))
    return points, secs / frames
