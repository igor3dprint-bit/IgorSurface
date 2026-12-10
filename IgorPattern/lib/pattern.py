"""2D pattern layouts on a developed (unrolled) surface. Pure Python, no Fusion imports.
Coordinates: u = along the wall (arc length around the part), v = height. Units: cm."""
import math, random

# ---------- region ----------

def in_region(p, box, r):
    """p inside box (u0, v0, u1, v1) with corners rounded by r. Unbounded sides use +-inf."""
    u, v = p
    u0, v0, u1, v1 = box
    if not (u0 <= u <= u1 and v0 <= v <= v1):
        return False
    if r <= 0:
        return True
    cu = min(max(u, u0 + r), u1 - r) if math.isfinite(u0) and math.isfinite(u1) else u
    cv = min(max(v, v0 + r), v1 - r) if math.isfinite(v0) and math.isfinite(v1) else v
    if not math.isfinite(u0) or not math.isfinite(u1):  # wrapped wall: only top/base corners don't exist
        return True
    return (u - cu)**2 + (v - cv)**2 <= r*r + 1e-12

def in_loops(p, loops, margin):
    """Planar face: p inside the outer loop, outside the inner ones (even-odd), and >= margin from every edge
    (the margin offset rounds the face's corners by itself)."""
    inside = False
    for lp in loops:
        for i in range(len(lp)):
            a, b = lp[i-1], lp[i]
            if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < a[0] + (b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1]):
                inside = not inside
            if margin > 0:
                ex, ey = b[0]-a[0], b[1]-a[1]
                l2 = ex*ex + ey*ey or 1e-24
                t = max(0.0, min(1.0, ((p[0]-a[0])*ex + (p[1]-a[1])*ey) / l2))
                if (p[0]-a[0]-ex*t)**2 + (p[1]-a[1]-ey*t)**2 < margin*margin:
                    return False
    return inside

def keep(shapes, box, r):
    """Shapes (lists of (u, v) outline points) whose whole outline sits inside the region."""
    return [s for s in shapes if all(in_region(p, box, r) for p in s)]

# ---------- layouts ----------

def grid_centers(box, cols, rows, brick=False, wrap=False):
    """cols x rows centers evenly spread over box; brick: every other row shifted half a step
    (one fewer on an open wall; same count when the wall wraps around)."""
    u0, v0, u1, v1 = box
    du, dv = (u1 - u0) / cols, (v1 - v0) / rows
    out = []
    for j in range(rows):
        shift = 0.5 if brick and j % 2 else 0.0
        n = cols - 1 if brick and j % 2 and not wrap else cols
        for i in range(n):
            out.append((u0 + du*(i + 0.5 + shift), v0 + dv*(j + 0.5)))
    return out

def place(outline, centers):
    """Copy a centered 2D outline to every center."""
    return [[(cu + x, cv + y) for x, y in outline] for cu, cv in centers]

def circle(d, n=24):
    return [(d/2*math.cos(2*math.pi*k/n), d/2*math.sin(2*math.pi*k/n)) for k in range(n)]

def centered(pts):
    """Outline moved so its bounding-box center is at the origin."""
    us, vs = [p[0] for p in pts], [p[1] for p in pts]
    cu, cv = (min(us) + max(us)) / 2, (min(vs) + max(vs)) / 2
    return [(x - cu, y - cv) for x, y in pts]

# ---------- the developed wall: a section polyline walked by arc length ----------

def _sub(a, b): return (a[0]-b[0], a[1]-b[1], a[2]-b[2])
def _len(a): return math.sqrt(a[0]*a[0] + a[1]*a[1] + a[2]*a[2])

class Path:
    """3D polyline (the wall's cross-section). at(u) -> (point, unit tangent); closed paths wrap u."""
    def __init__(self, pts, closed):
        clean = [pts[0]]
        for q in pts[1:]:  # stroke joints repeat points; tiny back-and-forth bits read as fake corners
            if _len(_sub(q, clean[-1])) > 1e-4:
                clean.append(q)
        pts = clean
        if closed and _len(_sub(pts[0], pts[-1])) < 1e-4:
            pts = pts[:-1]
        self.pts, self.closed = pts, closed
        segs = list(zip(pts, pts[1:] + (pts[:1] if closed else [])))
        self.segs = [(a, b) for a, b in segs if _len(_sub(b, a)) > 1e-12]
        self.acc = [0.0]
        for a, b in self.segs:
            self.acc.append(self.acc[-1] + _len(_sub(b, a)))
        self.length = self.acc[-1]

    def _seg(self, u):
        if self.closed:
            u %= self.length
        u = min(max(u, 0.0), self.length)
        lo, hi = 0, len(self.segs) - 1
        while lo < hi:  # binary search on the arc-length table
            m = (lo + hi) // 2
            if self.acc[m+1] < u:
                lo = m + 1
            else:
                hi = m
        return lo, u

    def at(self, u):
        i, u = self._seg(u)
        a, b = self.segs[i]
        l = self.acc[i+1] - self.acc[i]
        t = (u - self.acc[i]) / l
        d = _sub(b, a)
        return (a[0]+d[0]*t, a[1]+d[1]*t, a[2]+d[2]*t), (d[0]/l, d[1]/l, d[2]/l)

    def turning(self, u0, u1):
        """Total direction change (radians) between arc lengths u0 and u1: a crisp corner or tight fillet there."""
        i0, _ = self._seg(u0)
        i1, _ = self._seg(u1)
        idx = range(i0, i1 + 1) if i1 >= i0 else list(range(i0, len(self.segs))) + list(range(0, i1 + 1))
        tot, prev = 0.0, None
        for i in idx:
            a, b = self.segs[i]
            d = _sub(b, a); l = _len(d); d = (d[0]/l, d[1]/l, d[2]/l)
            if prev:
                c = max(-1.0, min(1.0, prev[0]*d[0] + prev[1]*d[1] + prev[2]*d[2]))
                tot += math.acos(c)
            prev = d
        return tot

def chain3(segs, tol=1e-5):
    """Loose 3D segments -> polylines [(pts, closed)], longest first."""
    key = lambda p: (round(p[0]/tol), round(p[1]/tol), round(p[2]/tol))
    adj = {}
    for a, b in segs:
        adj.setdefault(key(a), []).append((b, a)); adj.setdefault(key(b), []).append((a, b))
    used, out = set(), []
    for a, b in segs:
        if (key(a), key(b)) in used:
            continue
        used.add((key(a), key(b))); used.add((key(b), key(a)))
        line = [a, b]
        for end in (1, 0):  # grow forward from b, then backward from a
            while True:
                tip = line[-1] if end else line[0]
                nxt = next((q for q, _ in adj.get(key(tip), ()) if (key(tip), key(q)) not in used), None)
                if nxt is None:
                    break
                used.add((key(tip), key(nxt))); used.add((key(nxt), key(tip)))
                if end:
                    line.append(nxt)
                else:
                    line.insert(0, nxt)
        closed = key(line[0]) == key(line[-1]) and len(line) > 3
        out.append((line, closed))
    return sorted(out, key=lambda c: -sum(_len(_sub(c[0][i+1], c[0][i])) for i in range(len(c[0])-1)))

def ray_hit(o, d, segs, eps=1e-6):
    """Nearest t > eps where o + t*d crosses a 3D segment lying in the same plane (section), else None."""
    best = None
    for a, b in segs:
        e = _sub(b, a); w = _sub(a, o)
        # solve o + t d = a + s e in the plane: use the 2x2 system on the two largest axes of d x e normal
        n = (d[1]*e[2]-d[2]*e[1], d[2]*e[0]-d[0]*e[2], d[0]*e[1]-d[1]*e[0])
        nn = n[0]*n[0] + n[1]*n[1] + n[2]*n[2]
        if nn < 1e-18:
            continue
        cw_e = (w[1]*e[2]-w[2]*e[1], w[2]*e[0]-w[0]*e[2], w[0]*e[1]-w[1]*e[0])
        cw_d = (w[1]*d[2]-w[2]*d[1], w[2]*d[0]-w[0]*d[2], w[0]*d[1]-w[1]*d[0])
        t = (cw_e[0]*n[0] + cw_e[1]*n[1] + cw_e[2]*n[2]) / nn
        s_ = (cw_d[0]*n[0] + cw_d[1]*n[1] + cw_d[2]*n[2]) / nn
        if t > eps and -1e-9 <= s_ <= 1 + 1e-9 and (best is None or t < best):
            best = t
    return best

# ---------- voronoi ----------

def seeds(box, spacing, seed=1, period=None):
    """Blue-noise seeds at least `spacing` apart (dart throwing on a jittered grid). period: wrap u (closed wall)."""
    rnd = random.Random(seed)
    u0, v0, u1, v1 = box
    pts = []
    cell = spacing / math.sqrt(2)
    grid = {}
    def near(p):
        return any(near1((p[0]+sh, p[1]), p) for sh in ((0,) if not period else (0, period, -period)))
    def near1(g, p):
        gi, gj = int((g[0]-u0)//cell), int((g[1]-v0)//cell)
        for di in range(-2, 3):
            for dj in range(-2, 3):
                for q in grid.get((gi+di, gj+dj), ()):
                    du = abs(q[0]-p[0])
                    if period:
                        du = min(du, period - du)
                    if du*du + (q[1]-p[1])**2 < spacing*spacing:
                        return True
        return False
    nu, nv = max(1, int((u1-u0)/spacing*3)), max(1, int((v1-v0)/spacing*3))
    cand = [(u0 + (i + rnd.random())*(u1-u0)/nu, v0 + (j + rnd.random())*(v1-v0)/nv) for i in range(nu) for j in range(nv)]
    rnd.shuffle(cand)
    for p in cand:
        if not near(p):
            pts.append(p)
            grid.setdefault((int((p[0]-u0)//cell), int((p[1]-v0)//cell)), []).append(p)
    return pts

def _clip(poly, a, b):
    """Keep the part of poly closer to a than to b (half-plane of the bisector)."""
    mx, my = (a[0]+b[0])/2, (a[1]+b[1])/2
    nx, ny = b[0]-a[0], b[1]-a[1]
    side = lambda p: (p[0]-mx)*nx + (p[1]-my)*ny
    out = []
    for i in range(len(poly)):
        p, q = poly[i], poly[(i+1) % len(poly)]
        sp, sq = side(p), side(q)
        if sp <= 0:
            out.append(p)
        if (sp <= 0) != (sq <= 0):
            t = sp / (sp - sq)
            out.append((p[0] + (q[0]-p[0])*t, p[1] + (q[1]-p[1])*t))
    return out

def voronoi(pts, spacing, size=0.75, period=None):
    """Cells around each seed, shrunk toward it by `size` (0..1; the rest is the rib). period: wrap u."""
    R = spacing * 2.5
    cells = []
    for a in pts:
        poly = [(a[0]-R, a[1]-R), (a[0]+R, a[1]-R), (a[0]+R, a[1]+R), (a[0]-R, a[1]+R)]
        for b in pts:
            for sh in ((0,) if not period else (0, period, -period)):
                bb = (b[0]+sh, b[1])
                if bb != a and abs(bb[0]-a[0]) < R and abs(bb[1]-a[1]) < R:
                    poly = _clip(poly, a, bb)
                    if not poly:
                        break
        if len(poly) >= 3:
            cells.append([(a[0] + (x-a[0])*size, a[1] + (y-a[1])*size) for x, y in poly])
    return cells

def inset(poly, d):
    """Convex polygon moved in by d on every side (equal rib all around); [] when it collapses."""
    if d <= 0:
        return poly
    area = sum(poly[i-1][0]*poly[i][1] - poly[i][0]*poly[i-1][1] for i in range(len(poly))) / 2
    sgn = 1 if area > 0 else -1  # CCW: inside is to the left
    out = poly
    for i in range(len(poly)):
        a, b = poly[i-1], poly[i]
        ex, ey = b[0]-a[0], b[1]-a[1]
        l = math.hypot(ex, ey)
        if l < 1e-12:
            continue
        nx, ny = -ey/l*sgn, ex/l*sgn  # inward normal
        side = lambda p: -((p[0]-a[0]-nx*d)*nx + (p[1]-a[1]-ny*d)*ny)  # <= 0 keeps the inner side
        res = []
        for k in range(len(out)):
            p, q = out[k], out[(k+1) % len(out)]
            sp, sq = side(p), side(q)
            if sp <= 0:
                res.append(p)
            if (sp <= 0) != (sq <= 0):
                t = sp / (sp - sq)
                res.append((p[0] + (q[0]-p[0])*t, p[1] + (q[1]-p[1])*t))
        out = res
        if len(out) < 3:
            return []
    return out

def clip_box(poly, box):
    """Polygon cut to the box (u0, v0, u1, v1); infinite sides are left alone."""
    u0, v0, u1, v1 = box
    for k, lim, sgn in ((0, u0, 1), (0, u1, -1), (1, v0, 1), (1, v1, -1)):
        if not math.isfinite(lim) or not poly:
            continue
        side = lambda p: (p[k] - lim) * sgn  # >= 0 keeps
        out = []
        for i in range(len(poly)):
            p, q = poly[i], poly[(i+1) % len(poly)]
            sp, sq = side(p), side(q)
            if sp >= 0:
                out.append(p)
            if (sp >= 0) != (sq >= 0):
                t = sp / (sp - sq)
                out.append((p[0] + (q[0]-p[0])*t, p[1] + (q[1]-p[1])*t))
        poly = out
    return poly if len(poly) >= 3 else []

def convex(poly):
    """True if the polygon turns the same way at every corner."""
    sg = 0
    for i in range(len(poly)):
        a, b, c = poly[i-2], poly[i-1], poly[i]
        z = (b[0]-a[0])*(c[1]-b[1]) - (b[1]-a[1])*(c[0]-b[0])
        if abs(z) > 1e-12:
            if sg and (z > 0) != (sg > 0):
                return False
            sg = z
    return True

def clip_convex(poly, win):
    """Polygon cut to a convex window (Sutherland-Hodgman); [] if nothing is left."""
    area = sum(win[i-1][0]*win[i][1] - win[i][0]*win[i-1][1] for i in range(len(win)))
    sgn = 1 if area > 0 else -1
    for i in range(len(win)):
        a, b = win[i-1], win[i]
        side = lambda p: ((b[0]-a[0])*(p[1]-a[1]) - (b[1]-a[1])*(p[0]-a[0])) * sgn  # >= 0 inside
        out = []
        for k in range(len(poly)):
            p, q = poly[k], poly[(k+1) % len(poly)]
            sp, sq = side(p), side(q)
            if sp >= 0:
                out.append(p)
            if (sp >= 0) != (sq >= 0):
                t = sp / (sp - sq)
                out.append((p[0] + (q[0]-p[0])*t, p[1] + (q[1]-p[1])*t))
        poly = out
        if len(poly) < 3:
            return []
    return poly

def round_convex(poly, r, n=6):
    """Convex polygon with EVERY corner an arc of radius r (inset by r, then arcs around the inset corners),
    outline unchanged along the sides. r shrinks only if the cell is too small to hold it."""
    if r <= 0 or len(poly) < 3:
        return poly
    q = inset(poly, r)
    while not q and r > 1e-4:
        r /= 2
        q = inset(poly, r)
    if not q:
        return poly
    area = sum(q[i-1][0]*q[i][1] - q[i][0]*q[i-1][1] for i in range(len(q)))
    sgn = 1 if area > 0 else -1
    out = []
    for i in range(len(q)):
        a, b, c = q[i-1], q[i], q[(i+1) % len(q)]
        a0 = math.atan2(-(b[0]-a[0])*sgn, (b[1]-a[1])*sgn)  # outward normal of the incoming side
        a1 = math.atan2(-(c[0]-b[0])*sgn, (c[1]-b[1])*sgn)  # outward normal of the outgoing side
        da = (a1 - a0) * sgn
        while da < 0:
            da += 2*math.pi
        da *= sgn
        for k in range(n+1):
            t = a0 + da*k/n
            out.append((b[0] + r*math.cos(t), b[1] + r*math.sin(t)))
    return out

def round_poly(poly, r, n=4):
    """Corners rounded by r (approx, n points per corner); r clamped to a third of the shorter side."""
    if r <= 0 or len(poly) < 3:
        return poly
    out = []
    for i in range(len(poly)):
        p0, p, p1 = poly[i-1], poly[i], poly[(i+1) % len(poly)]
        a = (p0[0]-p[0], p0[1]-p[1]); b = (p1[0]-p[0], p1[1]-p[1])
        la, lb = math.hypot(*a), math.hypot(*b)
        if la < 1e-12 or lb < 1e-12:
            continue
        rr = min(r, la/3, lb/3)
        s, e = (p[0]+a[0]/la*rr, p[1]+a[1]/la*rr), (p[0]+b[0]/lb*rr, p[1]+b[1]/lb*rr)
        for k in range(n+1):  # quadratic bezier s -> p -> e
            t = k/n
            out.append(((1-t)**2*s[0] + 2*(1-t)*t*p[0] + t*t*e[0], (1-t)**2*s[1] + 2*(1-t)*t*p[1] + t*t*e[1]))
    return out

if __name__ == '__main__':
    box = (0.0, 0.0, 10.0, 5.0)
    c = grid_centers(box, 5, 2); assert len(c) == 10 and c[0] == (1.0, 1.25)
    b = grid_centers(box, 5, 2, brick=True); assert len(b) == 9 and b[5][0] == 2.0  # 2nd row sits between
    assert in_region((0.05, 0.05), box, 0) and not in_region((0.05, 0.05), box, 1.0)
    s = seeds(box, 1.0)
    assert all(math.hypot(p[0]-q[0], p[1]-q[1]) >= 1.0 - 1e-9 for p in s for q in s if p != q) and len(s) > 25
    cells = voronoi(s, 1.0, 0.8)
    assert len(cells) == len(s)
    sp = seeds(box, 1.0, period=10.0)
    assert all(min(abs(p[0]-q[0]), 10-abs(p[0]-q[0]))**2 + (p[1]-q[1])**2 >= 1-1e-9 for p in sp for q in sp if p != q)
    # path: unit square loop; corner turning, wrap, thickness ray
    sq = Path([(0,0,0), (1,0,0), (1,1,0), (0,1,0)], True)
    assert abs(sq.length - 4) < 1e-12 and sq.at(4.5)[0] == (0.5, 0.0, 0.0)
    assert abs(sq.turning(0.8, 1.2) - math.pi/2) < 1e-9 and sq.turning(0.2, 0.6) == 0
    ch = chain3([((1,0,0),(1,1,0)), ((0,0,0),(1,0,0)), ((1,1,0),(0,1,0)), ((0,1,0),(0,0,0))])
    assert len(ch) == 1 and ch[0][1] and len(ch[0][0]) == 5, ch
    assert abs(ray_hit((0.5, 0.2, 0), (0, 1, 0), sq.segs) - 0.8) < 1e-12
    sq2 = [[(0,0), (4,0), (4,4), (0,4)], [(1.5,1.5), (2.5,1.5), (2.5,2.5), (1.5,2.5)]]
    assert in_loops((0.7, 0.7), sq2, 0.5) and not in_loops((2, 2), sq2, 0) and not in_loops((0.3, 2), sq2, 0.5)
    sqi = inset([(0,0),(4,0),(4,4),(0,4)], 0.5)
    assert sorted(sqi) == [(0.5,0.5),(0.5,3.5),(3.5,0.5),(3.5,3.5)], sqi
    assert inset([(0,0),(1,0),(1,1),(0,1)], 0.6) == []
    rc = round_convex([(0,0),(4,0),(4,4),(0,4)], 1.0)
    assert all(abs(x) > -1e-9 and x < 4+1e-9 and -1e-9 < y < 4+1e-9 for x, y in rc), rc
    assert min(math.hypot(x-4, y-4) for x, y in rc) > 0.4  # corner cut by the arc (sharp corner would be 0)
    assert any(abs(x-4) < 1e-9 and abs(y-1) < 1e-9 for x, y in rc)  # sides keep their place
    assert sorted(clip_box([(-1,-1),(2,-1),(2,2),(-1,2)], (0, 0, 1, math.inf))) == [(0,0),(0,2),(1,0),(1,2)]
    assert convex([(0,0),(1,0),(1,1),(0,1)]) and not convex([(0,0),(2,0),(1,0.5),(2,2),(0,2)])
    assert sorted(clip_convex([(-1,-1),(3,-1),(3,3),(-1,3)], [(0,0),(2,0),(2,2),(0,2)])) == [(0,0),(0,2),(2,0),(2,2)]
    print('pattern ok', len(s), 'seeds')
