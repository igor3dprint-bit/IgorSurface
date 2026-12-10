"""Padrão: holes / engraving / relief in a pattern over a wall (wrapped around the part) or a flat face.
Convex holes on curved walls use planar-sided frusta aligned to local edge normals.
All prisms are unioned in memory and applied with ONE combine feature (fast, one timeline entry)."""
import gc, math, time
import adsk.core, adsk.fusion
from ...lib import ui, pattern as pt

CMD_ID = 'IgorPattern_pattern'
KINDS = ('Círculo', 'Esboço', 'Desenho', 'Voronoi')  # Desenho: the whole flat sketch wrapped as drawn
OPS = ('Vazar', 'Rebaixo', 'Relevo')
BLUE = (47, 143, 216)
P = adsk.core.Point3D.create
_state = {}
_bench_log = None  # dev: set by dev/pat_bench.py

def start():
    ui.add_command(CMD_ID, 'Padrão',
                   'Furos, rebaixos ou relevos em padrão (círculo, esboço, tijolo, Voronoi) na parede ou numa face. '
                   'Em paredes curvas, as laterais dos furos convexos seguem a curvatura local.', created)

def stop():
    ui.remove_command(CMD_ID)

# ---------- dialog ----------

def created(args):
    cmd = args.command
    inp = cmd.commandInputs
    f = inp.addSelectionInput('faces', 'Faces', 'A parede (uma ou mais faces que dão a volta) ou uma face plana')
    f.addSelectionFilter('Faces'); f.setSelectionLimits(1, 0)
    a = inp.addSelectionInput('axis', 'Eixo', 'Opcional: eixo da peça (padrão: eixo do cilindro, senão Z)')
    for flt in ('ConstructionLines', 'LinearEdges', 'CylindricalFaces'):
        a.addSelectionFilter(flt)
    a.setSelectionLimits(0, 1)
    k = inp.addRadioButtonGroupCommandInput('kind', 'Forma')  # all options visible (a dropdown hid them)
    for i, n in enumerate(KINDS):
        k.listItems.add(n, i == 0)
    s = inp.addSelectionInput('shape', 'Esboço', 'Perfil fechado do esboço (o formato do furo)')
    s.addSelectionFilter('Profiles'); s.setSelectionLimits(0, 1)
    dr = inp.addSelectionInput('drawing', 'Desenho', 'Todos os perfis do padrão desenhado no plano (a chapa planificada)')
    dr.addSelectionFilter('Profiles'); dr.setSelectionLimits(0, 0)
    inp.addValueInput('dia', 'Diâmetro', 'mm', adsk.core.ValueInput.createByString('5 mm'))
    inp.addIntegerSpinnerCommandInput('cols', 'Quant. na volta', 1, 500, 1, 12)
    inp.addIntegerSpinnerCommandInput('rows', 'Quant. na altura', 1, 500, 1, 4)
    inp.addBoolValueInput('brick', 'Tijolo', True, '', False).tooltip = 'A linha de cima nasce entre duas peças da de baixo.'
    spacing_row = inp.addTableCommandInput('seedgap_row', '', 3, '2:2:1')
    spacing_row.minimumVisibleRows = spacing_row.maximumVisibleRows = 1
    spacing_row.hasGrid = False
    spacing_row.isFullWidth = True
    label = inp.addTextBoxCommandInput('seedgap_label', '', 'Dist. sementes', 1, True)
    spacing = inp.addValueInput('seedgap', 'Dist. sementes', 'mm', adsk.core.ValueInput.createByString('8 mm'))
    apply_spacing = inp.addBoolValueInput('seedgap_apply', 'Aplicar', False, '', False)
    apply_spacing.tooltip = 'Atualizar a prévia depois de terminar de digitar a distância.'
    apply_spacing.isEnabled = False
    for col, control in enumerate((label, spacing, apply_spacing)):
        spacing_row.addCommandInput(control, 0, col)
    inp.addValueInput('rib', 'Nervura', 'mm', adsk.core.ValueInput.createByString('1.5 mm')).tooltip = \
        'Parede que sobra entre um furo e outro (igual em todo o padrão).'
    inp.addValueInput('cround', 'Arredondar células', 'mm', adsk.core.ValueInput.createByString('1 mm')).tooltip =         'Raio dos cantos de cada célula do Voronoi.'
    inp.addIntegerSpinnerCommandInput('seed', 'Variação', 1, 9999, 1, 1).tooltip = 'Troque para outro sorteio do Voronoi.'
    mm = lambda id_, label, tip: setattr(inp.addValueInput(id_, label, 'mm', adsk.core.ValueInput.createByString('5 mm')), 'tooltip', tip)
    mm('mtop', 'Margem topo', 'Distância livre até a borda de cima. 0 = o padrão vai até a borda.')
    mm('mbase', 'Margem base', 'Distância livre até a borda de baixo. 0 = o padrão vai até a borda.')
    mm('mside', 'Margem laterais', 'Laterais da parede (quando ela não dá a volta inteira) ou a borda da face plana.')
    inp.addValueInput('round', 'Arredondar borda', 'mm', adsk.core.ValueInput.createByString('3 mm'))
    o = inp.addRadioButtonGroupCommandInput('op', 'Operação')
    for i, n in enumerate(OPS):
        o.listItems.add(n, i == 0)
    inp.addValueInput('depth', 'Profund./Altura', 'mm', adsk.core.ValueInput.createByString('1 mm')).tooltip = \
        'Rebaixo: profundidade. Relevo: altura. Vazar atravessa a parede sozinho.'
    sk = inp.addSelectionInput('skip', 'Suprimir', 'Clique num furo da prévia para tirá-lo (de novo devolve)')
    sk.addSelectionFilter('SolidBodies'); sk.setSelectionLimits(0, 0)
    inp.addBoolValueInput('unskip', 'Devolver todos', False, '', False)
    inp.addTextBoxCommandInput('info', '', 'Escolha a parede ou a face.', 3, True).isFullWidth = True
    _state.clear()
    _state['off'] = set()
    _state['seedgap_applied'] = spacing.value
    _state['seedgap_pending'] = False
    visibility(inp)
    ui.on(('inputChanged', cmd.inputChanged), lambda e: changed(e))
    ui.on(('select', cmd.select), lambda e: toggle(e, inp))
    ui.on(('select', cmd.unselect), lambda e: toggle(e, inp))  # clicking the same body again is another hole
    ui.on(('command', cmd.executePreview), lambda e: preview(inp))
    ui.on(('command', cmd.execute), lambda e: run(e, inp))
    ui.on(('command', cmd.destroy), lambda e: clear())

def key(i, c):
    return (i, round(c[0], 4), round(c[1], 4))

def toggle(args, inp):
    """Suprimir: the click lands on the (still uncut) body; the nearest pattern item is switched off/on."""
    if args.activeInput is None or args.activeInput.id != 'skip':
        return
    if _state.get('seedgap_pending') and inp.itemById('kind').selectedItem.name == 'Voronoi':
        return
    ws = wall(inp)
    if not ws:
        return
    q = xyz(args.selection.point)
    best = None
    for i, c, o in layout_all(inp, ws):
        p, _ = surf(ws[i], c[0], c[1], 0.0, 0.0)
        d = math.sqrt(dot(vec(p, q), vec(p, q)))
        reach = max(math.hypot(x, y) for x, y in o) * 1.3
        if d <= reach and (best is None or d < best[0]):
            best = (d, key(i, c))
    if best:
        _state['off'] ^= {best[1]}

def changed(args):
    if args.input.id in ('seedgap', 'seedgap_apply'):
        spacing = args.inputs.itemById('seedgap')
        apply_spacing = args.inputs.itemById('seedgap_apply')
        valid = spacing.isValidExpression and spacing.value > 0
        if args.input.id == 'seedgap_apply' and args.input.value and valid:
            _state['seedgap_applied'] = spacing.value
            _state['seedgap_pending'] = False
            apply_spacing.isEnabled = False
            args.input.value = False
        elif args.input.id == 'seedgap':
            pending = not valid or abs(spacing.value - _state['seedgap_applied']) > 1e-9
            _state['seedgap_pending'] = pending
            apply_spacing.isEnabled = pending and valid
            if pending:
                args.inputs.itemById('info').text = 'Dist. sementes alterada. Clique em Aplicar para atualizar a prévia.'
    if args.input.id == 'unskip':
        _state['off'] = set()
        args.input.value = False
    if args.input.id in ('faces', 'axis'):
        _state.pop('wall', None)  # geometry changed: rebuild the developed wall
    visibility(args.inputs)

def visibility(inp):
    kind = inp.itemById('kind').selectedItem.name
    vor = kind == 'Voronoi'
    inp.itemById('shape').isVisible = kind == 'Esboço'
    inp.itemById('drawing').isVisible = kind == 'Desenho'
    inp.itemById('dia').isVisible = kind == 'Círculo'
    for i in ('cols', 'rows', 'brick'):
        inp.itemById(i).isVisible = kind in ('Círculo', 'Esboço')
    for i in ('seedgap_row', 'seedgap_label', 'seedgap', 'seedgap_apply', 'rib', 'cround', 'seed'):
        inp.itemById(i).isVisible = vor
    inp.itemById('depth').isVisible = inp.itemById('op').selectedItem.name != 'Vazar'

# ---------- the developed surface ----------

def vec(a, b): return (b[0]-a[0], b[1]-a[1], b[2]-a[2])
def xyz(p): return (p.x, p.y, p.z)
def dot(a, b): return a[0]*b[0] + a[1]*b[1] + a[2]*b[2]
def cross(a, b): return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])
def unit(a):
    l = math.sqrt(dot(a, a)) or 1.0
    return (a[0]/l, a[1]/l, a[2]/l)
def add(a, b, s=1.0): return (a[0]+b[0]*s, a[1]+b[1]*s, a[2]+b[2]*s)

def strokes(edge, tol=0.005):
    ev = edge.evaluator
    _, a, b = ev.getParameterExtents()
    _, pts = ev.getStrokes(a, b, tol)
    return [xyz(p) for p in pts]

def section_segs(entity, origin, normal, copy=True):
    """Segments where a plane cuts a body/face (temporary BRep, nothing added to the design)."""
    try:  # Fusion raises (not None) when the plane misses this face; the error can surface on get()/copy() too
        tm = adsk.fusion.TemporaryBRepManager.get()
        body = tm.copy(entity) if copy else entity
        wire = tm.planeIntersection(body, adsk.core.Plane.create(P(*origin), adsk.core.Vector3D.create(*normal)))
    except RuntimeError:  # Fusion raises (not None) when the plane misses this face, e.g. a top/base face picked too
        return []
    segs = []
    if wire:
        for e in wire.edges:
            s = strokes(e)
            segs += list(zip(s, s[1:]))
    return segs

def axis_of(inp, faces):
    sel = inp.itemById('axis')
    e = sel.selection(0).entity if sel.selectionCount else None
    for cand in ([e] if e else []) + list(faces):
        g = getattr(cand, 'geometry', None)
        if isinstance(g, (adsk.core.Cylinder, adsk.core.Cone)):
            return xyz(g.origin), unit(xyz(g.axis))
        if isinstance(g, adsk.core.InfiniteLine3D):
            return xyz(g.origin), unit(xyz(g.direction))
        if isinstance(g, adsk.core.Line3D):
            return xyz(g.startPoint), unit(vec(xyz(g.startPoint), xyz(g.endPoint)))
    return (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)

def outward(body, p, n):
    """n flipped if it points into the material."""
    q = P(*add(p, n, 0.01))
    inside = body.pointContainment(q) == adsk.fusion.PointContainment.PointInsidePointContainment
    return tuple(-x for x in n) if inside else n

def wall(inp):
    """Cached list of developed regions: the wall around the part (with its base/top round-overs unrolled
    as bands) and every flat base/top face, each a dict(mode, body, ...)."""
    if 'wall' in _state:
        return _state['wall']
    sel = inp.itemById('faces')
    faces = [sel.selection(i).entity for i in range(sel.selectionCount)]
    if not faces:
        return None
    body = faces[0].body
    if len(faces) == 1 and isinstance(faces[0].geometry, adsk.core.Plane):
        ws = [flat_face(body, faces[0])]
    else:
        w = wrapped(inp, body, faces)
        ws = ([w] if w else []) + [flat_face(body, f, w['A'] if w else None) for f in (w or {}).get('caps', [])]
    _state['wall'] = ws or None
    return _state['wall']

def flat_face(body, face, A=None):
    """A planar face as its own region. A: wall axis, tells a base (margin 'base') from a top ('top')."""
    g = face.geometry
    n = outward(body, xyz(face.pointOnFace), unit(xyz(g.normal)))
    h = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
    U = unit(cross(n, h)); V = cross(n, U)
    o = xyz(face.pointOnFace)
    loops = []
    for lp in face.loops:  # walk co-edges in loop order so the polygon is consecutive
        ring = []
        for ce in lp.coEdges:
            s = strokes(ce.edge)
            ring += (s[::-1] if ce.isOpposedToEdge else s)[:-1]
        loops.append([(dot(vec(o, p), U), dot(vec(o, p), V)) for p in ring])
    vs = [p[1] for lp in loops for p in lp] or [0]
    us = [p[0] for lp in loops for p in lp] or [0]
    edge = 'mside' if A is None else ('mbase' if dot(n, A) < 0 else 'mtop')
    return dict(mode='flat', body=body, o=o, U=U, V=V, N=n, loops=loops, edge=edge,
                box=(min(us), min(vs), max(us), max(vs)), thick=thickness(body, o, n))

def thickness(body, p, n):
    """Material depth below p along -n (ray against the body's own section through p)."""
    side = unit(cross(n, (0.0, 0.0, 1.0) if abs(n[2]) < 0.9 else (1.0, 0.0, 0.0)))
    segs = section_segs(body, p, side)
    t = pt.ray_hit(add(p, n, 0.001), tuple(-x for x in n), segs, 0.002)
    return (t - 0.001) if t else 1.0

def wrapped(inp, body, faces):
    o, A = axis_of(inp, faces)
    # only faces that stand along the axis are wall; base/top and their round-overs lie across it
    def standing(f):
        _, n = f.evaluator.getNormalAtPoint(f.pointOnFace)
        return abs(dot(unit(xyz(n)), A)) < 0.35
    lying = [f for f in faces if not standing(f)]
    faces = [f for f in faces if standing(f)] or faces
    caps = [f for f in lying if isinstance(f.geometry, adsk.core.Plane)]  # flat base/top: their own pattern
    rounds = [f for f in lying if not isinstance(f.geometry, adsk.core.Plane)]  # round-overs: the wall continues
    # ponytail: picking the flat base/top also takes the round-over between it and the wall (no need to click it)
    near = {f.tempId for c in caps for e in c.edges for f in e.faces}
    have = {f.tempId for f in rounds}
    rounds += [f for f in body.faces if f.tempId in near and f.tempId not in have
               and not isinstance(f.geometry, adsk.core.Plane) and not standing(f)]
    hs = [dot(vec(o, p), A) for f in faces for e in f.edges for p in strokes(e)]
    h0, h1 = min(hs), max(hs)
    hm = (h0 + h1) / 2
    c = add(o, A, hm)
    segs = []
    for f in faces:  # section of the chosen faces only: that is the strip we unroll
        segs += section_segs(f, c, A)
    chains = pt.chain3(segs)
    if not chains:
        return None
    pts, closed = chains[0]
    path = pt.Path(pts, closed)
    whole = section_segs(body, c, A)  # for the wall thickness
    p0, t0 = path.at(path.length / 2)
    n0 = outward(body, p0, unit(cross(t0, A)))
    flip = dot(n0, unit(cross(t0, A))) < 0  # the same side for every point of the path
    t = pt.ray_hit(add(p0, n0, 0.001), tuple(-x for x in n0), whole, 0.002)
    w = dict(mode='wrap', body=body, path=path, A=A, hm=hm, h0=h0, h1=h1, flip=flip, closed=closed,
             caps=caps, rounds=rounds, mer={}, lo=0.0, hi=0.0, thick=(t - 0.001) if t else 1.0,
             levels=levels(faces, o, A, h0, h1, path, closed))
    rh = [dot(vec(o, p), A) for f in rounds for e in f.edges for p in strokes(e)]
    w.update(o=o, rlo=min(rh, default=h0), rhi=max(rh, default=h1))
    if rounds:  # how far the band reaches: the shortest round-over along the wall, below and above
        us = [path.length * k / 12 for k in range(12)]
        w['lo'] = min(meridian(w, u, -1).length for u in us)
        w['hi'] = min(meridian(w, u, 1).length for u in us)
    w['box'] = (0.0, h0 - w['lo'], path.length, h1 + w['hi'])
    return w

def levels(faces, o, A, h0, h1, ref, closed):
    """The wall's section at several heights, all starting at the same side of the part and running the same
    way as `ref`, so a vase or a cone (section changing with height) unrolls right: [(h, Path)]."""
    n = max(6, min(40, int((h1 - h0) / 0.25)))
    eps = min(0.01, (h1 - h0) / 100)
    start, t0 = ref.at(0.0)
    out = []
    for k in range(n + 1):
        h = h0 + eps + (h1 - h0 - 2*eps) * k / n
        c = add(o, A, h)
        segs = []
        for f in faces:
            segs += section_segs(f, c, A)
        ch = pt.chain3(segs)
        if not ch:
            continue
        pts = ch[0][0]
        if closed:
            if math.sqrt(dot(vec(pts[0], pts[-1]), vec(pts[0], pts[-1]))) < 1e-4:
                pts = pts[:-1]
            # same seam: the point nearest the reference start seen from the axis; same running direction
            a = add(o, A, h)
            r = vec(add(o, A, dot(vec(o, start), A)), start)
            i = max(range(len(pts)), key=lambda j: dot(unit(vec(a, pts[j])), unit(r)))
            pts = pts[i:] + pts[:i]
            if dot(vec(pts[0], pts[1 % len(pts)]), t0) < 0:
                pts = [pts[0]] + pts[1:][::-1]
        elif dot(vec(pts[0], pts[-1]), vec(ref.pts[0], ref.pts[-1])) < 0:
            pts = pts[::-1]
        out.append((h, pt.Path(pts, closed)))
    return out

def meridian(w, u, side):
    """The round-over below (side -1) or above (+1) the wall at u, as a path starting at the wall's edge.
    Cached per 0.1 mm of u. Empty path when nothing is there."""
    k = (round(round((u % w['path'].length if w['closed'] else u) / 0.05) * 0.05, 3), side)  # ponytail: 0.5 mm steps
    if k not in w['mer']:
        e, T, _, _ = frame(w, k[0], w['h0'] if side < 0 else w['h1'])
        # section of the WHOLE body (single round faces cut unreliably), walked from the wall's edge
        # away from the wall until it passes the round-overs' far end (where the flat base/top starts)
        lim = w['rlo'] if side < 0 else w['rhi']
        ht = lambda p: dot(vec(w['o'], p), w['A'])
        best = None
        if 'tb' not in w:  # one copy of the body for every cut (copying it per cut froze Fusion)
            w['tb'] = adsk.fusion.TemporaryBRepManager.get().copy(w['body'])
        for pts, closed in pt.chain3(section_segs(w['tb'], e, T, copy=False)):
            if closed and len(pts) > 1 and pts[0] == pts[-1]:
                pts = pts[:-1]
            i = min(range(len(pts)), key=lambda j: dot(vec(e, pts[j]), vec(e, pts[j])))
            d = math.sqrt(dot(vec(e, pts[i]), vec(e, pts[i])))
            if d > 0.05 or (best and d >= best[0]):
                continue
            for step in (1, -1):
                walk, j = [e], i
                while True:
                    j += step
                    if not closed and not 0 <= j < len(pts) or len(walk) > len(pts):
                        break
                    p = pts[j % len(pts)]
                    if (ht(p) - ht(e)) * side < -1e-4:  # heading back into the wall: wrong way
                        break
                    if (ht(p) - lim) * side > 1e-4:  # past the round-over
                        break
                    walk.append(p)
                    if abs(ht(p) - lim) < 1e-4:  # reached the base/top
                        break
                if len(walk) > 1 and (not best or d < best[0] or len(walk) > len(best[1])):
                    best = (d, walk)
        w['mer'][k] = pt.Path(best[1], False) if best else pt.Path([e, e], False)
    return w['mer'][k]

def frame(w, uc, vc):
    """Point, tangent (u), up (v), outward normal at developed (uc, vc)."""
    if w['mode'] == 'flat':
        return add(add(w['o'], w['U'], uc), w['V'], vc), w['U'], w['V'], w['N']
    p, T, up, n = on_wall(w, uc, vc)
    for side, edge in ((-1, w['h0']), (1, w['h1'])):
        s_ = (vc - edge) * side
        if s_ > 0 and (w['lo'] if side < 0 else w['hi']) > 0:  # on the round-over: walk down/up its section
            m = meridian(w, uc, side)
            if m.length > 0:
                q, t = m.at(min(s_, m.length))
                sgn = 1 if dot(unit(cross(m.at(0)[1], T)), n) > 0 else -1  # continuous with the wall's normal
                n2 = tuple(x * sgn for x in unit(cross(t, T)))
                return q, T, tuple(x * side for x in t), n2
    return p, T, up, n

def on_wall(w, uc, vc):
    """Wall point between the two measured sections around height vc (same fraction of the way round),
    with the true surface normal: on a cone or vase it leans with the wall, so holes stay square to it."""
    L = w['levels']
    if len(L) < 2:
        p, T = w['path'].at(uc)
        n = unit(cross(T, w['A']))
        return add(p, w['A'], vc - w['hm']), T, w['A'], (tuple(-x for x in n) if w['flip'] else n)
    j = 1
    while j < len(L) - 1 and L[j][0] < vc:
        j += 1
    (ha, pa), (hb, pb) = L[j-1], L[j]
    f = uc / w['path'].length
    qa, ta = pa.at(f * pa.length)
    qb, tb = pb.at(f * pb.length)
    t = (vc - ha) / (hb - ha)
    p = add(qa, vec(qa, qb), t)
    T = unit(add(ta, vec(ta, tb), t))
    up = vec(qa, qb)
    up = unit(up) if dot(up, up) > 1e-18 else w['A']
    n = unit(cross(T, up))
    return p, T, up, (tuple(-x for x in n) if w['flip'] else n)

# ---------- layout ----------

def profile_pts(prof):
    """Outer loop of a sketch profile as 2D points in its sketch's (x, y)."""
    sk = prof.parentSketch
    X, Y = xyz(sk.xDirection), xyz(sk.yDirection)
    o = xyz(sk.origin)
    lp = max(prof.profileLoops, key=lambda l: l.isOuter)
    pts = []
    for c in lp.profileCurves:
        g = c.geometry
        ok, a, b = g.evaluator.getParameterExtents()
        ok, ps = g.evaluator.getStrokes(a, b, 0.002)
        ps = [sk.sketchToModelSpace(q) for q in ps]
        ps = [(dot(vec(o, xyz(q)), X), dot(vec(o, xyz(q)), Y)) for q in ps]
        if pts and math.hypot(ps[-1][0]-pts[-1][0], ps[-1][1]-pts[-1][1]) < math.hypot(ps[0][0]-pts[-1][0], ps[0][1]-pts[-1][1]):
            ps.reverse()  # profile curves come unordered in direction: chain them end to start
        pts += ps[:-1]
    return pts

def outline(inp):
    """The hole shape, centered, in (x along the wall, y up)."""
    if inp.itemById('kind').selectedItem.name == 'Esboço':
        s = inp.itemById('shape')
        pts = profile_pts(s.selection(0).entity) if s.selectionCount else []
        return pt.centered(pts) if len(pts) >= 3 else None
    return pt.circle(inp.itemById('dia').value, 24)

def layout_all(inp, ws):
    """[(region index, center, outline)] over every region."""
    return [(i, c, o) for i, w in enumerate(ws) for c, o in layout(inp, w)]

def layout(inp, w):
    """[(center, outline relative to center)] that fit the allowed region."""
    u0, v0, u1, v1 = w['box']
    mt, mb, ms = (inp.itemById(i).value for i in ('mtop', 'mbase', 'mside'))  # any number: < 0 runs past the edge
    if w['mode'] == 'flat':
        ms = inp.itemById(w['edge']).value  # a base face keeps the base margin, a top face the top one
    r = max(0.0, inp.itemById('round').value)
    vor = inp.itemById('kind').selectedItem.name == 'Voronoi'
    wrap = w['mode'] == 'wrap' and w['closed']
    if w['mode'] == 'flat':
        lay = (u0 + ms, v0 + ms, u1 - ms, v1 - ms)
        fits = (lambda s: True) if ms < 0 else (lambda s: all(pt.in_loops(p, w['loops'], ms) for p in s))
    else:
        side = 0.0 if wrap else ms
        lay = (u0 + side, v0 + mb, u1 - side, v1 - mt)
        reg = (-math.inf if wrap else lay[0], lay[1], math.inf if wrap else lay[2], lay[3])
        fits = lambda s: pt.keep([s], reg, r if min(mt, mb) > 0 else 0)  # rounded limit only inside the edges
    if lay[2] <= lay[0] or lay[3] <= lay[1]:
        return []
    if vor:
        gap = inp.itemById('seedgap').value
        S = pt.seeds(lay, gap, inp.itemById('seed').value, w['path'].length if wrap else None)
        cells = pt.voronoi(S, gap, 1.0, w['path'].length if w['mode'] == 'wrap' and wrap else None)
        cr, rib = inp.itemById('cround').value, inp.itemById('rib').value
        clipbox = (-math.inf if wrap else lay[0], lay[1], math.inf if wrap else lay[2], lay[3])
        # border cells are trimmed at the margin (not dropped), then every cell is inset: equal rib everywhere
        cells = [pt.clip_box(c, clipbox) for c in cells]
        if w['mode'] == 'flat' and len(w['loops']) == 1 and pt.convex(w['loops'][0]):
            win = pt.inset(w['loops'][0], ms) if ms > 0 else w['loops'][0]
            cells = [pt.clip_convex(c, win) if c and win else [] for c in cells]  # trimmed at the face's own edge
        cells = [pt.inset(c, rib / 2) if c else [] for c in cells]  # same order as the seeds
        shapes = [(sd, [(x - sd[0], y - sd[1]) for x, y in pt.round_convex(c, cr, 6)]) for sd, c in zip(S, cells) if c]
    elif inp.itemById('kind').selectedItem.name == 'Desenho':
        sel = inp.itemById('drawing')
        polys = [p for p in (profile_pts(sel.selection(i).entity) for i in range(sel.selectionCount)) if len(p) >= 3]
        if not polys:
            return []
        xs = [x for p in polys for x, _ in p]; ys = [y for p in polys for _, y in p]
        # the drawing's center lands on the middle of the allowed area; sketch x runs along the wall, y up
        du = (lay[0] + lay[2]) / 2 - (min(xs) + max(xs)) / 2
        dv = (lay[1] + lay[3]) / 2 - (min(ys) + max(ys)) / 2
        shapes = []
        for p in polys:
            c = pt.centered(p)
            cu = (min(x for x, _ in p) + max(x for x, _ in p)) / 2 + du
            cv = (min(y for _, y in p) + max(y for _, y in p)) / 2 + dv
            shapes.append(((cu, cv), c))
    else:
        o = outline(inp)
        if not o:
            return []
        cs = pt.grid_centers(lay, inp.itemById('cols').value, inp.itemById('rows').value,
                             inp.itemById('brick').value, wrap)
        shapes = [(c, o) for c in cs]
    out = []
    for c, o in shapes:
        if not fits([(c[0] + x, c[1] + y) for x, y in o]):
            continue
        out.append((c, o))
    return out

def surf(w, uc, vc, x, y):
    """Point and outward normal of outline point (x, y) of a hole centered at (uc, vc): on a wall it follows
    the wall (bends over fillets and corners like a folded sheet); on a flat face it is just the plane."""
    if w['mode'] == 'wrap':
        p, _, _, n = frame(w, uc + x, vc + y)
        return p, n
    p, T, V, n = frame(w, uc, vc)
    return add(add(p, T, x), V, y), n

# ---------- preview / build ----------

def clear():
    cg = _state.pop('cg', None)
    if cg and cg.isValid:
        cg.deleteMe()

def preview(inp):
    if _state.get('seedgap_pending') and inp.itemById('kind').selectedItem.name == 'Voronoi':
        return
    ws = wall(inp)
    clear()
    if not ws:
        return
    items = layout_all(inp, ws)
    on, off = [], []
    for i, (uc, vc), o in items:
        ring = [add(q, n, 0.01) for q, n in (surf(ws[i], uc, vc, x, y) for x, y in o)]  # 0.1 mm over the surface
        segs = off if key(i, (uc, vc)) in _state['off'] else on
        for a, b in zip(ring, ring[1:] + ring[:1]):
            segs += a + b
    d = adsk.fusion.Design.cast(adsk.core.Application.get().activeProduct)
    g = d.rootComponent.customGraphicsGroups.add()
    g.id = ui.CG_ID
    for coords, rgb, wt in ((on, BLUE, 2), (off, (150, 150, 150), 1)):  # suppressed: thin grey, click again to bring back
        if coords:
            ln = g.addLines(adsk.fusion.CustomGraphicsCoordinates.create(coords), list(range(len(coords) // 3)), False)
            ln.weight = wt; ln.depthPriority = 2
            ln.color = adsk.fusion.CustomGraphicsSolidColorEffect.create(adsk.core.Color.create(*rgb, 255))
    _state['cg'] = g
    items = [it for it in items if key(it[0], it[1]) not in _state['off']]
    txt = '%d peças no padrão (%d região(ões)).' % (len(items), len(ws)) if items else 'Nada cabe: diminua a borda ou o tamanho.'
    inp.itemById('info').text = txt

def prism(poly, top):
    """Planar-faced solid between corresponding planar polygon caps (temporary BRep)."""
    nw = [0.0, 0.0, 0.0]  # Newell normal: the loop must wind against the sweep or the body comes out inside-out
    for i in range(len(poly)):
        p, q = poly[i-1], poly[i]
        nw[0] += (p[1]-q[1])*(p[2]+q[2]); nw[1] += (p[2]-q[2])*(p[0]+q[0]); nw[2] += (p[0]-q[0])*(p[1]+q[1])
    if dot(nw, vec(poly[0], top[0])) > 0:
        poly = poly[::-1]
        top = top[::-1]
    bd = adsk.fusion.BRepBodyDefinition.create()
    sh = bd.lumpDefinitions.add().shellDefinitions.add()
    n = len(poly)
    bot = [P(*p) for p in poly]
    top = [P(*p) for p in top]
    vb = [bd.createVertexDefinition(p) for p in bot]
    vt = [bd.createVertexDefinition(p) for p in top]
    L = adsk.core.Line3D.create
    eb = [bd.createEdgeDefinitionByCurve(vb[i], vb[(i+1) % n], L(bot[i], bot[(i+1) % n])) for i in range(n)]
    et = [bd.createEdgeDefinitionByCurve(vt[i], vt[(i+1) % n], L(top[i], top[(i+1) % n])) for i in range(n)]
    es = [bd.createEdgeDefinitionByCurve(vb[i], vt[i], L(bot[i], top[i])) for i in range(n)]
    def face(pts, loop):
        a, b, c = (xyz(q) for q in pts)
        f = sh.faceDefinitions.add(adsk.core.Plane.create(pts[0], adsk.core.Vector3D.create(*cross(vec(a, b), vec(a, c)))), False)
        lp = f.loopDefinitions.add()
        for e, opp in loop:
            lp.bRepCoEdgeDefinitions.add(e, opp)
    face(bot[:3], [(eb[i], True) for i in reversed(range(n))])
    face(top[:3], [(et[i], False) for i in range(n)])
    for i in range(n):
        j = (i+1) % n
        face([bot[i], bot[j], top[j]], [(eb[i], False), (es[j], False), (et[i], True), (es[i], True)])
    bd.doFullHealing = True
    return bd.createBody()

def solid(tris):
    """Closed body from planar polygons with outward winding (shared corners merged)."""
    bd = adsk.fusion.BRepBodyDefinition.create()
    sh = bd.lumpDefinitions.add().shellDefinitions.add()
    key = lambda q: (round(q[0], 7), round(q[1], 7), round(q[2], 7))
    verts, edges = {}, {}
    def vtx(q):
        k = key(q)
        if k not in verts:
            verts[k] = bd.createVertexDefinition(P(*q))
        return k
    def edge(a, b):
        k = (a, b) if a < b else (b, a)
        if k not in edges:
            edges[k] = bd.createEdgeDefinitionByCurve(verts[k[0]], verts[k[1]],
                                                      adsk.core.Line3D.create(P(*k[0]), P(*k[1])))
        return edges[k], k[0] != a
    for t in tris:
        ks = [vtx(q) for q in t]
        if len(set(ks)) < 3:
            continue
        nrm = tuple(sum(cross(vec(t[0], t[k]), vec(t[0], t[k+1]))[j]
                        for k in range(1, len(t)-1)) for j in range(3))
        if dot(nrm, nrm) < 1e-20:
            continue
        f = sh.faceDefinitions.add(adsk.core.Plane.create(P(*t[0]), adsk.core.Vector3D.create(*nrm)), False)
        lp = f.loopDefinitions.add()
        for a, b in zip(ks, ks[1:] + ks[:1]):
            e, opp = edge(a, b)
            lp.bRepCoEdgeDefinitions.add(e, opp)
    bd.doFullHealing = True
    return bd.createBody()

def bulge(w, uc, vc, o, p, N):
    """How far the real surface leaves the hole's flat tangent plane across its width (curved walls):
    the prism starts that far out so its whole outline cuts from outside the material."""
    if w['mode'] == 'flat':
        return 0.0
    # every outline point plus the middle of each side: a round-over bends across the height too
    pts = list(o) + [((o[k-1][0] + o[k][0]) / 2, (o[k-1][1] + o[k][1]) / 2) for k in range(len(o))]
    return max(abs(dot(vec(p, surf(w, uc, vc, x, y)[0]), N)) for x, y in pts)

def dedupe(o, tol=2e-3):
    """Outline without near-repeated points (< 0.02 mm) or points sitting on a straight run: slivers there make
    Fusion reject the WHOLE combine (ASM_INCONS_FACE)."""
    out = []
    for p in o:
        if not out or math.hypot(p[0]-out[-1][0], p[1]-out[-1][1]) > tol:
            out.append(p)
    while len(out) > 2 and math.hypot(out[0][0]-out[-1][0], out[0][1]-out[-1][1]) <= tol:
        out.pop()
    changed = True
    while changed and len(out) > 3:
        changed = False
        for i in range(len(out)):
            a, b, c = out[i-1], out[i], out[(i+1) % len(out)]
            if abs((b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])) < tol * 1e-3:
                del out[i]
                changed = True
                break
    return out

def apply(body, tool, op_type):
    """All tool bodies in one base feature + one combine. False (and nothing left behind) if Fusion refuses."""
    comp = body.parentComponent
    d = adsk.fusion.Design.cast(adsk.core.Application.get().activeProduct)
    bf = None
    if d.designType == adsk.fusion.DesignTypes.ParametricDesignType:
        bf = comp.features.baseFeatures.add()
        bf.startEdit()
        for b in tool:
            comp.bRepBodies.add(b, bf)
        bf.finishEdit()
        bf.name = 'IgorPattern'
        tbs = list(bf.bodies)
    else:
        tbs = [comp.bRepBodies.add(b) for b in tool]
    tools = adsk.core.ObjectCollection.create()
    for tb in tbs:
        tools.add(tb)
    ci = comp.features.combineFeatures.createInput(body, tools)
    ci.operation = op_type
    try:
        comp.features.combineFeatures.add(ci)
        return True
    except RuntimeError:
        if bf:
            bf.deleteMe()
        else:
            for tb in tbs:
                tb.deleteMe()
        return False

def ray_depth(body, q, n):
    """Material under surface point q along -n, measured on the real part (corners can be much thicker
    than the wall). None if the ray finds nothing."""
    hits = adsk.core.ObjectCollection.create()
    start = add(q, n, -0.002)
    d = adsk.fusion.Design.cast(adsk.core.Application.get().activeProduct)
    ents = d.rootComponent.findBRepUsingRay(P(*start), adsk.core.Vector3D.create(*(-x for x in n)),
                                             adsk.fusion.BRepEntityTypes.BRepFaceEntityType, -1, False, hits)
    tok = body.entityToken
    for k in range(ents.count):
        if ents.item(k).body.entityToken == tok:
            t = math.sqrt(dot(vec(start, xyz(hits.item(k))), vec(start, xyz(hits.item(k)))))
            if t > 0.0005:
                return t + 0.002
    return None

def through(w, c, o):
    """Deepest material under the piece: center + the outline's farthest points."""
    # ponytail: every outline point + side midpoints + halfway to centre, rays along the CUT direction (N);
    # 7 samples along each point's own normal missed thicker spots on non-uniform parts -> uncut pieces
    N = frame(w, c[0], c[1])[3]
    mids = [((o[k-1][0] + o[k][0]) / 2, (o[k-1][1] + o[k][1]) / 2) for k in range(len(o))]
    pts = [(0.0, 0.0)] + list(o) + mids + [(x / 2, y / 2) for x, y in o + mids]
    ds = [ray_depth(w['body'], surf(w, c[0], c[1], x, y)[0], N) for x, y in pts]
    ds = [x for x in ds if x]
    return (max(ds) if ds else w['thick']) + 0.075  # +0.75 mm overshoot (Igor: 0.5-1 mm) so the exit is always clean

def clipped_frustum(outer, normals, N, depth):
    """Convex intersection of the same side planes when an inner edge collapses.
    No triangulation: inactive side planes disappear, so there are at most n+2 faces.
    """
    centre = tuple(sum(q[j] for q in outer) / len(outer) for j in range(3))
    U = unit(vec(outer[0], outer[1])); V = cross(N, U)
    extent = 100 * (depth + max(math.sqrt(dot(vec(centre, q), vec(centre, q))) for q in outer) + 1)
    ring = [add(add(centre, U, x*extent), V, y*extent) for x,y in ((-1,-1),(1,-1),(1,1),(-1,1))]
    end = [add(q, N, -depth) for q in ring]
    faces = [ring, end[::-1]] + [[ring[k], end[k], end[(k+1)%4], ring[(k+1)%4]] for k in range(4)]
    def clean(poly):
        out = []
        for q in poly:
            if not out or dot(vec(q, out[-1]), vec(q, out[-1])) > 1e-18:
                out.append(q)
        if len(out)>1 and dot(vec(out[0],out[-1]),vec(out[0],out[-1])) <= 1e-18:
            out.pop()
        return out
    for k, a in enumerate(outer):
        n = unit(cross(vec(a, outer[(k+1)%len(outer)]), add(normals[k], normals[(k+1)%len(outer)])))
        if dot(n, vec(a, centre)) > 0:
            n = tuple(-x for x in n)
        kept, cut = [], {}
        for face in faces:
            polygon = []
            for b, c in zip(face, face[1:]+face[:1]):
                db, dc = dot(n,vec(a,b)), dot(n,vec(a,c))
                inside_b, inside_c = db <= 1e-10, dc <= 1e-10
                if inside_b:
                    polygon.append(b)
                if inside_b != inside_c:
                    q = add(b, vec(b,c), db/(db-dc))
                    polygon.append(q)
                    cut[tuple(round(x,8) for x in q)] = q
            polygon = clean(polygon)
            if len(polygon) >= 3:
                kept.append(polygon)
        if len(cut) >= 3:
            cap = list(cut.values())
            mid = tuple(sum(q[j] for q in cap)/len(cap) for j in range(3))
            u = unit(vec(mid, cap[0])); v = cross(n,u)
            cap.sort(key=lambda q: math.atan2(dot(vec(mid,q),v),dot(vec(mid,q),u)))
            kept.append(cap)
        faces = kept
    # The large construction box must not impose any boundary on the resulting tool.
    for face in faces:
        for q in face:
            if max(abs(dot(vec(centre,q),U)), abs(dot(vec(centre,q),V))) >= extent*.99:
                raise ValueError('Unbounded pattern side planes')
    return solid(faces)


def frustum_end(outer, normals, N, depth):
    """Intersect adjacent local-normal side planes with a parallel inner cap."""
    sides = [unit(cross(vec(a, outer[(k+1) % len(outer)]),
                        add(normals[k], normals[(k+1) % len(outer)])))
             for k, a in enumerate(outer)]
    inner = []
    for k, a in enumerate(outer):
        direction = unit(cross(sides[k-1], sides[k]))
        inward = -dot(direction, N)
        if abs(inward) < 1e-8:
            direction = tuple(-x for x in N)
            inward = 1.0
        elif inward < 0:
            direction = tuple(-x for x in direction)
            inward = -inward
        inner.append(add(a, direction, depth / inward))
    return inner


def make_tool(w, c, o, op, depth, extra=0.0):
    """The solid that cuts (or adds) one pattern piece. extra: more clearance, for a retry."""
    uc, vc = c
    p, T, V, N = frame(w, uc, vc)
    xs = [x for x, _ in o]
    ys = [y for _, y in o]
    thick = through(w, c, o) if op == 'Vazar' else w['thick']
    lift = 0.02 + extra + bulge(w, uc, vc, o, p, N)
    # each corner = its REAL surface point projected on the center's tangent plane: laying (x, y) flat on that
    # plane overshoots on curved walls (arc > chord), holes grew and ate the rib between neighbours
    base, normals = [], []
    for x, y in o:
        q, n = surf(w, uc, vc, x, y)
        normals.append(n)
        base.append(add(q, N, -dot(vec(p, q), N)))
    if op == 'Relevo':
        bottom = [add(b, N, -lift) for b in base]
        return prism(bottom, [add(b, N, lift + depth) for b in bottom])
    outer = [add(b, N, lift) for b in base]
    if w['mode'] != 'flat' and pt.convex(o):
        go = thick + lift if op == 'Vazar' else lift + depth
        inner = frustum_end(outer, normals, N, go)
        if any(dot(vec(outer[k-1], outer[k]), vec(inner[k-1], inner[k])) <= 0 for k in range(len(outer))):
            return clipped_frustum(outer, normals, N, go)
        return prism(outer, inner)
    go = thick + 2*lift if op == 'Vazar' else lift + depth
    return prism(outer, [add(b, N, -go) for b in outer])

def run(args, inp):
    t0 = time.time()
    ws = wall(inp)
    clear()
    if not ws:
        return
    items = [it for it in layout_all(inp, ws) if key(it[0], it[1]) not in _state['off']]
    if not items:
        ui.ui.messageBox('Nenhuma peça do padrão coube na área. Diminua a borda ou o tamanho.', 'IgorPattern')
        args.executeFailed = True
        return
    op = inp.itemById('op').selectedItem.name
    depth = inp.itemById('depth').value
    tm = adsk.fusion.TemporaryBRepManager.get()
    bad = 0
    pieces = [(ws[i], c, dedupe(o)) for i, c, o in items]
    pieces = [(w, c, o) for w, c, o in pieces if len(o) >= 3]
    body = ws[0]['body']
    op_type = adsk.fusion.FeatureOperations.JoinFeatureOperation if op == 'Relevo' else         adsk.fusion.FeatureOperations.CutFeatureOperation
    d = adsk.fusion.Design.cast(adsk.core.Application.get().activeProduct)
    tl = d.timeline if d.designType == adsk.fusion.DesignTypes.ParametricDesignType else None
    first = tl.count if tl else 0

    fuse_seconds = 0.0

    def fuse(ts):
        """All tools as ONE temporary body (pairwise tree union, cheap: the pieces barely touch). None if refused."""
        nonlocal fuse_seconds
        started = time.perf_counter()
        ts = [tm.copy(t) for t in ts]  # the originals stay intact for a retry in smaller halves
        while len(ts) > 1:
            nxt = []
            for k in range(0, len(ts) - 1, 2):
                if not tm.booleanOperation(ts[k], ts[k+1], adsk.fusion.BooleanTypes.UnionBooleanType):
                    fuse_seconds += time.perf_counter() - started
                    return None
                nxt.append(ts[k])
            ts = nxt + ts[len(ts) - len(ts) % 2:]
            adsk.doEvents()
        fuse_seconds += time.perf_counter() - started
        return ts[0]

    def go(part):
        """Apply (piece, tool) pairs as ONE fused tool + ONE combine: each combine re-checks the whole (growing)
        part, so many small combines cost O(n^2) and the undo history of each one filled memory (1030 holes:
        3 h then crash). A refused block is halved; a single refused piece is rebuilt with more clearance."""
        f = fuse([t for _, t in part]) if len(part) > 1 else part[0][1]
        if f is not None and apply(body, [f], op_type):
            return 0
        if len(part) > 1:
            return go(part[:len(part) // 2]) + go(part[len(part) // 2:])
        pc = part[0][0]
        for extra in (0.013, 0.031):
            t = make_tool(*pc, op, depth, extra)
            if t is not None and t.isSolid and apply(body, [t], op_type):
                return 0
        return 1

    bar = ui.ui.progressBar
    bar.show('IgorPattern: preparando %v de %m peças...', 0, len(pieces), False)
    tool = []
    for k, pc in enumerate(pieces):
        t = make_tool(*pc, op, depth)
        if t is None or not t.isSolid:
            bad += 1
        else:
            tool.append((pc, t))
        if k % 20 == 0:
            bar.progressValue = k
            adsk.doEvents()
    bar.show('IgorPattern: cortando %d peças de uma vez...' % len(tool), 0, 1, True)
    adsk.doEvents()
    if _bench_log: _bench_log('tools', len(tool), 'bad', bad, '%.1f s' % (time.time() - t0))
    cut_started = time.perf_counter()
    n = go(tool) if tool else 0
    if _bench_log:
        _bench_log('PROFILE fuse seconds', round(fuse_seconds, 4))
        _bench_log('PROFILE go seconds', round(time.perf_counter() - cut_started, 4))
    bad += n
    done = len(tool) - n
    del tool
    gc.collect()
    if _bench_log: _bench_log('cut done', done, 'bad', bad, '%.1f s' % (time.time() - t0))
    bar.hide()
    if not done:
        ui.ui.messageBox('Não consegui montar as peças do padrão.', 'IgorPattern')
        args.executeFailed = True
        return
    if tl and tl.count - first > 1:
        g = tl.timelineGroups.add(first, tl.count - 1)
        g.name = 'IgorPattern'
    if bad == len(items):
        ui.ui.messageBox('O Fusion recusou o corte. Tente outra Variação ou um arredondamento maior.', 'IgorPattern')
        args.executeFailed = True
        return
    msg = '%d peças aplicadas em %.1f s.' % (len(items) - bad, time.time() - t0)
    if bad:
        msg += ' %d não deram certo e foram puladas.' % bad
    print(msg)  # no dialog: a hidden one froze Fusion
