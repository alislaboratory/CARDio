"""Props for the CARDio renders: a thumb, a USB-C cable, plain cards, a leather wallet,
and a rigid-body drop for a natural pile of cards.

Everything is in millimetres, like the card (see build_scene.py). Card-local coordinates
put the board centre at the origin with the top face at z=+0.8.
"""
import math

import bmesh
import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

import build_scene as bs

# CARDio features in card-local coordinates (Gerber coordinates minus the board centre)
SENSOR_XY = (bs.gx(46.99), bs.gy(46.99))           # MAX30102 centre
SENSOR_TOP = bs.ZT + bs.STANDOFF + 1.55             # top of its glass
USB_FRONT_X = bs.gx(7.7)                            # receptacle mouth
USB_Y = bs.gy(75.82)
USB_Z = bs.ZT + 0.02 + 3.26 / 2                     # receptacle centre height


def props_collection():
    c = bpy.data.collections.get("Props")
    if c is None:
        c = bpy.data.collections.new("Props")
        bpy.context.scene.collection.children.link(c)
    return c


def _mat(name, build):
    m = bpy.data.materials.get(name)
    if m is None:
        m = bpy.data.materials.new(name)
        try:
            m.use_nodes = True
        except Exception:
            pass
        build(m.node_tree)
    return m


def _bsdf(nt):
    return nt.nodes.get("Principled BSDF")


def _set(b, **kw):
    """Set scalar Principled inputs: Subsurface_Weight=1.0 -> inputs['Subsurface Weight']."""
    for k, v in kw.items():
        b.inputs[k.replace("_", " ")].default_value = v


def _link_bump(nt, height_socket, strength, distance, b):
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = strength
    bump.inputs["Distance"].default_value = distance
    nt.links.new(height_socket, bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
    return bump


# --------------------------------------------------------------------------- materials
def skin_material():
    def build(nt):
        N, L = nt.nodes, nt.links
        b = _bsdf(nt)
        _set(b, Roughness=0.42, Subsurface_Weight=1.0, Subsurface_Scale=1.6, Coat_Weight=0.12,
             Coat_Roughness=0.35, Specular_IOR_Level=0.45)
        b.inputs["Subsurface Radius"].default_value = (1.0, 0.36, 0.22)
        tc = N.new("ShaderNodeTexCoord")
        # warmer, redder tip (thumb-local x runs from the tip toward the hand)
        sep = N.new("ShaderNodeSeparateXYZ")
        L.new(tc.outputs["Object"], sep.inputs[0])
        mr = N.new("ShaderNodeMapRange")
        mr.inputs["From Min"].default_value = 2.0
        mr.inputs["From Max"].default_value = 30.0
        L.new(sep.outputs["X"], mr.inputs["Value"])
        mix = N.new("ShaderNodeMix")
        mix.data_type = 'RGBA'
        mix.inputs["A"].default_value = (0.66, 0.30, 0.22, 1)
        mix.inputs["B"].default_value = (0.66, 0.38, 0.26, 1)
        L.new(mr.outputs[0], mix.inputs["Factor"])
        nz = N.new("ShaderNodeTexNoise")
        nz.inputs["Scale"].default_value = 0.25
        nz.inputs["Detail"].default_value = 3
        L.new(tc.outputs["Object"], nz.inputs["Vector"])
        var = N.new("ShaderNodeMix")
        var.data_type = 'RGBA'
        var.blend_type = 'MULTIPLY'
        var.inputs["Factor"].default_value = 0.25
        L.new(mix.outputs["Result"], var.inputs["A"])
        L.new(nz.outputs["Color"], var.inputs["B"])
        L.new(var.outputs["Result"], b.inputs["Base Color"])
        # pores + fine creases
        pores = N.new("ShaderNodeTexNoise")
        pores.inputs["Scale"].default_value = 6.0
        pores.inputs["Detail"].default_value = 8
        pores.inputs["Roughness"].default_value = 0.7
        L.new(tc.outputs["Object"], pores.inputs["Vector"])
        vor = N.new("ShaderNodeTexVoronoi")
        vor.feature = 'DISTANCE_TO_EDGE'
        vor.inputs["Scale"].default_value = 1.4
        L.new(tc.outputs["Object"], vor.inputs["Vector"])
        h = N.new("ShaderNodeMath")
        h.operation = 'MULTIPLY_ADD'
        L.new(vor.outputs["Distance"], h.inputs[0])
        h.inputs[1].default_value = 0.6
        L.new(pores.outputs["Fac"], h.inputs[2])
        _link_bump(nt, h.outputs[0], 0.25, 0.04, b)
    return _mat("Skin", build)


def nail_material():
    def build(nt):
        N, L = nt.nodes, nt.links
        b = _bsdf(nt)
        _set(b, Roughness=0.3, Subsurface_Weight=0.6, Subsurface_Scale=0.8, Coat_Weight=0.35, Coat_Roughness=0.2)
        b.inputs["Subsurface Radius"].default_value = (1.0, 0.4, 0.3)
        tc = N.new("ShaderNodeTexCoord")
        sep = N.new("ShaderNodeSeparateXYZ")
        L.new(tc.outputs["Object"], sep.inputs[0])
        ramp = N.new("ShaderNodeValToRGB")  # free edge -> pink bed -> pale lunula
        el = ramp.color_ramp.elements
        el[0].position, el[0].color = 0.0, (0.80, 0.74, 0.66, 1)
        el[1].position, el[1].color = 1.0, (0.70, 0.52, 0.46, 1)
        e = el.new(0.10)
        e.color = (0.78, 0.70, 0.62, 1)
        e = el.new(0.18)
        e.color = (0.66, 0.34, 0.30, 1)
        e = el.new(0.80)
        e.color = (0.68, 0.38, 0.33, 1)
        mr = N.new("ShaderNodeMapRange")
        mr.inputs["From Min"].default_value = 0.0
        mr.inputs["From Max"].default_value = 13.0
        L.new(sep.outputs["X"], mr.inputs["Value"])
        L.new(mr.outputs[0], ramp.inputs["Fac"])
        L.new(ramp.outputs["Color"], b.inputs["Base Color"])
        ridges = N.new("ShaderNodeTexWave")
        ridges.wave_type = 'BANDS'
        ridges.bands_direction = 'Y'
        ridges.inputs["Scale"].default_value = 0.9
        ridges.inputs["Distortion"].default_value = 2.0
        L.new(tc.outputs["Object"], ridges.inputs["Vector"])
        _link_bump(nt, ridges.outputs["Fac"], 0.05, 0.02, b)
    return _mat("Nail", build)


def silicone_material(name="CableSilicone", color=(0.62, 0.62, 0.63)):
    def build(nt):
        b = _bsdf(nt)
        _set(b, Roughness=0.55, Specular_IOR_Level=0.4)
        b.inputs["Base Color"].default_value = (*color, 1)
        tc = nt.nodes.new("ShaderNodeTexCoord")
        nz = nt.nodes.new("ShaderNodeTexNoise")
        nz.inputs["Scale"].default_value = 3.0
        nz.inputs["Detail"].default_value = 6
        nt.links.new(tc.outputs["Object"], nz.inputs["Vector"])
        _link_bump(nt, nz.outputs["Fac"], 0.08, 0.02, b)
    return _mat(name, build)


def metal_material(name="PlugMetal", color=(0.85, 0.85, 0.86), rough=0.25):
    def build(nt):
        _set(_bsdf(nt), Metallic=1.0, Roughness=rough)
        _bsdf(nt).inputs["Base Color"].default_value = (*color, 1)
    return _mat(name, build)


def leather_material(name, color, grain_scale=1.3):
    def build(nt):
        N, L = nt.nodes, nt.links
        b = _bsdf(nt)
        _set(b, Roughness=0.5, Sheen_Weight=0.25, Sheen_Roughness=0.4, Specular_IOR_Level=0.45)
        tc = N.new("ShaderNodeTexCoord")
        # colour: broad mottling plus burnished darker areas
        nz = N.new("ShaderNodeTexNoise")
        nz.inputs["Scale"].default_value = 0.05
        nz.inputs["Detail"].default_value = 6
        L.new(tc.outputs["Object"], nz.inputs["Vector"])
        mr = N.new("ShaderNodeMapRange")
        mr.inputs["To Min"].default_value = 0.72
        mr.inputs["To Max"].default_value = 1.18
        L.new(nz.outputs["Fac"], mr.inputs["Value"])
        mul = N.new("ShaderNodeMix")
        mul.data_type = 'RGBA'
        mul.blend_type = 'MULTIPLY'
        mul.inputs["Factor"].default_value = 1.0
        mul.inputs["A"].default_value = (*color, 1)
        L.new(mr.outputs[0], mul.inputs["B"])
        L.new(mul.outputs["Result"], b.inputs["Base Color"])
        rr = N.new("ShaderNodeMapRange")
        rr.inputs["To Min"].default_value = 0.38
        rr.inputs["To Max"].default_value = 0.62
        L.new(nz.outputs["Fac"], rr.inputs["Value"])
        L.new(rr.outputs[0], b.inputs["Roughness"])
        # pebbled grain
        vor = N.new("ShaderNodeTexVoronoi")
        vor.feature = 'SMOOTH_F1'
        vor.inputs["Scale"].default_value = grain_scale
        vor.inputs["Randomness"].default_value = 1.0
        L.new(tc.outputs["Object"], vor.inputs["Vector"])
        fine = N.new("ShaderNodeTexNoise")
        fine.inputs["Scale"].default_value = 8.0
        fine.inputs["Detail"].default_value = 4
        L.new(tc.outputs["Object"], fine.inputs["Vector"])
        h = N.new("ShaderNodeMath")
        h.operation = 'MULTIPLY_ADD'
        L.new(vor.outputs["Distance"], h.inputs[0])
        h.inputs[1].default_value = 1.0
        L.new(fine.outputs["Fac"], h.inputs[2])
        _link_bump(nt, h.outputs[0], 0.35, 0.05, b)
    return _mat(name, build)


def edge_paint_material():
    def build(nt):
        _set(_bsdf(nt), Roughness=0.32, Coat_Weight=0.4, Coat_Roughness=0.25)
        _bsdf(nt).inputs["Base Color"].default_value = (0.035, 0.016, 0.009, 1)
    return _mat("LeatherEdge", build)


def thread_material():
    def build(nt):
        _set(_bsdf(nt), Roughness=0.75, Sheen_Weight=0.5)
        _bsdf(nt).inputs["Base Color"].default_value = (0.72, 0.62, 0.45, 1)
    return _mat("Thread", build)


def card_plastic_material(name, color, metallic=0.0, rough=0.3):
    def build(nt):
        _set(_bsdf(nt), Roughness=rough, Metallic=metallic, Coat_Weight=0.6, Coat_Roughness=0.1)
        _bsdf(nt).inputs["Base Color"].default_value = (*color, 1)
    return _mat(name, build)


# --------------------------------------------------------------------------- generic mesh helpers
def _object(name, me, mat_list, coll, parent=None, smooth=True):
    for m in mat_list:
        me.materials.append(m)
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    if parent is not None:
        ob.parent = parent
    if smooth:
        for p in me.polygons:
            p.use_smooth = True
    return ob


def rounded_rect(x0, y0, x1, y1, r, seg=8):
    r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
    pts = []
    for cx, cy, a0 in ((x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180), (x1 - r, y0 + r, 270)):
        for i in range(seg + 1):
            a = math.radians(a0 + 90 * i / seg)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def slab(name, outline, z0, t, mats, coll, parent=None, bevel=0.0):
    """Extrude a closed 2D outline from z0 to z0+t. mats[0] top/bottom, mats[1] (optional) sides."""
    bm = bmesh.new()
    vb = [bm.verts.new((x, y, z0)) for x, y in outline]
    vt = [bm.verts.new((x, y, z0 + t)) for x, y in outline]
    bm.faces.new(vt)
    bm.faces.new(vb[::-1])
    n = len(outline)
    for i in range(n):
        j = (i + 1) % n
        f = bm.faces.new((vb[i], vb[j], vt[j], vt[i]))
        f.material_index = 1 if len(mats) > 1 else 0
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = _object(name, me, mats, coll, parent, smooth=False)
    if bevel > 0:
        mod = ob.modifiers.new("Bevel", 'BEVEL')
        mod.width = bevel
        mod.segments = 3
        mod.limit_method = 'ANGLE'
        mod.angle_limit = math.radians(50)
    return ob


def loft(name, rings, mats, coll, parent=None, cap_start=True, cap_end=False):
    """rings: list of lists of 3D points with equal counts; quads between consecutive rings."""
    bm = bmesh.new()
    vrings = [[bm.verts.new(p) for p in ring] for ring in rings]
    n = len(rings[0])
    for a, b in zip(vrings, vrings[1:]):
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new((a[i], a[j], b[j], b[i]))
    if cap_start:
        bm.faces.new(vrings[0][::-1])
    if cap_end:
        bm.faces.new(vrings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return _object(name, me, mats, coll, parent)


# --------------------------------------------------------------------------- thumb
THUMB_PROFILE = [  # x from the tip: (width, thickness)
    (4.0, 15.5, 11.0), (7.0, 18.0, 13.0), (10.0, 19.5, 14.0), (14.0, 20.5, 14.6), (18.0, 21.0, 15.0),
    (22.0, 21.0, 15.4), (26.0, 20.6, 15.6), (30.0, 21.2, 16.8), (34.0, 21.6, 16.8), (40.0, 22.0, 16.6),
    (48.0, 23.2, 17.6), (58.0, 25.2, 19.2), (70.0, 28.5, 22.0), (85.0, 33.0, 26.0), (100.0, 40.0, 30.0),
    (118.0, 48.0, 34.0), (140.0, 56.0, 38.0),
]
PAD_X = 10.0  # pad centre, from the tip


def _interp(x):
    t = THUMB_PROFILE
    if x <= t[0][0]:
        return t[0][1], t[0][2]
    for (x0, w0, h0), (x1, w1, h1) in zip(t, t[1:]):
        if x <= x1:
            k = (x - x0) / (x1 - x0)
            return w0 + (w1 - w0) * k, h0 + (h1 - h0) * k
    return t[-1][1], t[-1][2]


def _thumb_bottom(x, rise_deg):
    if x <= 19:
        return 0.0
    L = 8.0
    d = x - 19
    return math.tan(math.radians(rise_deg)) * (d - L * (1 - math.exp(-d / L)))


def _thumb_ring(x, n, rise_deg):
    W, H = _interp(max(x, 4.0))
    B = _thumb_bottom(x, rise_deg)
    s = 1.0
    if x < 4.0:  # rounded tip: shrink the section toward its centre
        s = math.sqrt(max(0.0, 1 - ((4.0 - x) / 4.0) ** 2))
    flat = 0.32 if x < 22 else 0.6
    zc_full = B + H * 0.45
    pts = []
    for i in range(n):
        t = -math.pi / 2 + 2 * math.pi * i / n
        c, sn = math.cos(t), math.sin(t)
        y = W / 2 * math.copysign(abs(c) ** 0.8, c)
        if sn >= 0:
            z = zc_full + H * 0.55 * abs(sn) ** 0.9
        else:
            z = zc_full - H * 0.45 * abs(sn) ** flat
        # shrink around the section centre at the tip
        zmid = B + H * 0.5
        pts.append((x, y * s, zmid + (z - zmid) * s))
    return pts


def build_thumb(coll, parent, heading_deg=52.0, rise_deg=24.0):
    """Thumb resting on the MAX30102, coming in from the far side of `heading`.

    heading_deg: direction the thumb tip points, in card-local degrees (0 = +x).
    Returns the thumb object (thumb-local: tip at origin, +x toward the hand, pad at z=0).
    """
    n = 32
    xs = [0.12, 0.45, 1.0, 1.7, 2.5, 3.3, 4.0, 5.5, 7.0, 9.0, 11.5, 14.0, 17.0, 20.0, 23.0, 26.0, 29.0,
          32.0, 36.0, 41.0, 48.0, 56.0, 66.0, 78.0, 92.0, 108.0, 125.0, 140.0]
    rings = [_thumb_ring(x, n, rise_deg) for x in xs]

    # flesh bulges down around the sensor: sag the underside away from the sensor footprint
    theta = math.radians(heading_deg) + math.pi          # thumb-local +x -> card direction
    rot = Matrix.Rotation(theta, 2)
    sag_max = SENSOR_TOP - bs.ZT - 0.12
    out = []
    for ring in rings:
        new = []
        for (x, y, z) in ring:
            if z < 3.5 and x < 26:
                v = rot @ Vector((x - PAD_X, y))          # relative to sensor centre, card axes
                dx = max(abs(v.x) - 1.65, 0.0)
                dy = max(abs(v.y) - 2.8, 0.0)
                d = math.hypot(dx, dy)
                sag = sag_max * (1 - math.exp(-(d / 2.2) ** 2)) * max(0.0, 1 - z / 3.5)
                z -= sag
            new.append((x, y, z))
        out.append(new)

    skin = skin_material()
    th = loft("Thumb", out, [skin], coll, parent, cap_start=True, cap_end=True)
    sub = th.modifiers.new("Subsurf", 'SUBSURF')
    sub.levels = 2
    sub.render_levels = 2
    # place: pad centre over the sensor glass
    th.rotation_euler = (0, 0, theta)
    p = Vector((PAD_X, 0, 0))
    p.rotate(th.rotation_euler)
    th.location = Vector((SENSOR_XY[0], SENSOR_XY[1], SENSOR_TOP + 0.02)) - p
    bpy.context.view_layer.update()
    build_nail(th, coll)
    return th


def build_nail(thumb, coll):
    dg = bpy.context.evaluated_depsgraph_get()
    tree = BVHTree.FromObject(thumb, dg)
    nx, ny = 22, 14

    def half_width(x):
        if x < 3.4:
            return 6.3 * math.sqrt(max(0.0, (x - 0.9) / 2.5))
        if x < 10.0:
            return 6.3
        return 6.3 * math.sqrt(max(0.0, 1 - ((x - 10.0) / 3.2) ** 2))

    grid = []
    for i in range(nx + 1):
        x = 0.95 + (13.15 - 0.95) * i / nx
        row = []
        hw = max(half_width(x), 0.05)
        for j in range(ny + 1):
            v = -1 + 2 * j / ny
            y = v * hw
            hit = tree.ray_cast(Vector((x, y, 60.0)), Vector((0, 0, -1)))
            if hit[0] is None:
                row.append(None)
                continue
            loc, nrm = hit[0], hit[1]
            off = 0.10 + 0.30 * (1 - v * v) * min(1.0, (13.15 - x) / 1.5)
            row.append(loc + nrm * off)
        grid.append(row)
    bm = bmesh.new()
    verts = [[bm.verts.new(p) if p is not None else None for p in row] for row in grid]
    for i in range(nx):
        for j in range(ny):
            q = (verts[i][j], verts[i + 1][j], verts[i + 1][j + 1], verts[i][j + 1])
            if all(q):
                bm.faces.new(q)
    me = bpy.data.meshes.new("Nail")
    bm.to_mesh(me)
    bm.free()
    nail = _object("Nail", me, [nail_material()], coll, thumb)
    sol = nail.modifiers.new("Solidify", 'SOLIDIFY')
    sol.thickness = 0.28
    sol.offset = -1.0
    sub = nail.modifiers.new("Subsurf", 'SUBSURF')
    sub.levels = 1
    sub.render_levels = 2
    return nail


def sensor_glow(card, power_w=0.0035, coll=None):
    """The MAX30102's red LED shining into the thumb from below."""
    c = coll or props_collection()
    ld = bpy.data.lights.new("SensorRed", 'POINT')
    ld.energy = power_w * 1e6
    ld.color = (1.0, 0.04, 0.02)
    ld.shadow_soft_size = 0.05
    lo = bpy.data.objects.new("SensorRed", ld)
    c.objects.link(lo)
    lo.parent = card
    # just above the glass over the LED end of the sensor, under the pad (inside the glass it is absorbed)
    lo.location = (SENSOR_XY[0], SENSOR_XY[1] - 1.45, SENSOR_TOP + 0.012)
    return lo


# --------------------------------------------------------------------------- USB-C cable
def _rrect_ring(x, w, h, r, n_corner=6, cy=0.0, cz=0.0):
    r = min(r, w / 2, h / 2)
    pts = []
    for ccy, ccz, a0 in ((w / 2 - r, h / 2 - r, 0), (-w / 2 + r, h / 2 - r, 90),
                         (-w / 2 + r, -h / 2 + r, 180), (w / 2 - r, -h / 2 + r, 270)):
        for i in range(n_corner + 1):
            a = math.radians(a0 + 90 * i / n_corner)
            pts.append((x, cy + ccy + r * math.cos(a), cz + ccz + r * math.sin(a)))
    return pts


def build_usb_cable(card, floor_z=0.0, route=None, coll=None):
    """USB-C plug in CARDio's receptacle, cable lying on the table along `route`.

    The plug follows the card; the cable is built in world space. floor_z is the table height
    (world). route: world XY points for the cable after it reaches the table; by default it
    leaves straight out of the plug and curls off toward the camera side.
    """
    c = coll or props_collection()
    sil = silicone_material()
    metal = metal_material()
    x0 = USB_FRONT_X - 0.25
    stations = [  # (distance back from the plug face, width, height, corner radius)
        (0.0, 11.0, 5.2, 2.4), (0.5, 11.9, 6.1, 2.9), (1.2, 12.2, 6.4, 3.1), (17.5, 12.2, 6.4, 3.1),
        (19.0, 11.6, 6.1, 3.0), (20.5, 8.6, 5.6, 2.8), (23.0, 6.0, 5.0, 2.5), (26.5, 4.6, 4.6, 2.3),
        (30.0, 4.0, 4.0, 2.0),
    ]
    rings = [_rrect_ring(x0 - dx, w, h, r, cy=USB_Y, cz=USB_Z) for dx, w, h, r in stations]
    body = loft("USB_Plug", rings, [sil], c, card, cap_start=True, cap_end=False)
    sub = body.modifiers.new("Subsurf", 'SUBSURF')
    sub.levels = 1
    sub.render_levels = 2
    # metal plug shell disappearing into the receptacle
    tongue = [_rrect_ring(x, 8.3, 2.5, 1.25, cy=USB_Y, cz=USB_Z) for x in (x0 + 0.05, USB_FRONT_X + 5.5)]
    loft("USB_PlugMetal", tongue, [metal], c, card, cap_start=True, cap_end=True)

    bpy.context.view_layer.update()
    M = card.matrix_world
    start = M @ Vector((x0 - 29.0, USB_Y, USB_Z))
    out_dir = (M.to_3x3() @ Vector((-1, 0, 0)))
    flat = Vector((out_dir.x, out_dir.y, 0)).normalized()
    side = Vector((-flat.y, flat.x, 0))
    cz = floor_z + 2.0
    drop = max(0.0, start.z - cz)
    touch = start + flat * (14 + drop * 1.6)
    touch.z = cz
    if route is None:
        route = [touch + flat * 30 - side * 6, touch + flat * 62 - side * 30, touch + flat * 85 - side * 85,
                 touch + flat * 95 - side * 220]
    else:
        route = [Vector((x, y, cz)) for x, y in route]
    mid = start + out_dir * 8
    pts = [start, mid, touch] + [Vector((p.x, p.y, cz)) for p in route]
    cu = bpy.data.curves.new("USB_Cable", 'CURVE')
    cu.dimensions = '3D'
    cu.bevel_depth = 2.0
    cu.bevel_resolution = 6
    cu.resolution_u = 24
    cu.use_fill_caps = True
    sp = cu.splines.new('BEZIER')
    sp.bezier_points.add(len(pts) - 1)
    for bp, p in zip(sp.bezier_points, pts):
        bp.co = p
        bp.handle_left_type = bp.handle_right_type = 'AUTO'
    b0 = sp.bezier_points[0]  # leave the strain relief in line with the plug
    b0.handle_left_type = b0.handle_right_type = 'FREE'
    b0.handle_right = start + out_dir * 5
    b0.handle_left = start - out_dir * 5
    cu.materials.append(sil)
    ob = bpy.data.objects.new("USB_Cable", cu)
    c.objects.link(ob)
    return body, ob


# --------------------------------------------------------------------------- plain cards & wallet
CARD_W, CARD_H, CARD_T, CARD_R = 85.6, 53.98, 0.76, 3.18


def plain_card(name, mat, coll, parent, x, y, z):
    ob = slab(name, rounded_rect(-CARD_W / 2, -CARD_H / 2, CARD_W / 2, CARD_H / 2, CARD_R), 0.0, CARD_T,
              [mat], coll, parent, bevel=0.12)
    ob.location = (x, y, z)
    return ob


def stitch_line(name, pts, mat, coll, parent, pitch=3.4, z_lift=0.0, closed=False):
    """Saddle stitches along a polyline (half-local coordinates), as one mesh."""
    path = list(pts) + ([pts[0]] if closed else [])
    bm = bmesh.new()
    for a, b in zip(path, path[1:]):
        a, b = Vector((a[0], a[1], 0.0)), Vector((b[0], b[1], 0.0))
        seg = b - a
        ln = seg.length
        if ln < 1e-6:
            continue
        d = seg / ln
        k = int(ln // pitch)
        for i in range(k):
            c = a + d * (pitch * (i + 0.5))
            ang = math.atan2(d.y, d.x) + math.radians(12)
            res = bmesh.ops.create_cube(bm, size=1.0)
            vs = res["verts"]
            bmesh.ops.scale(bm, vec=(pitch * 0.62, 0.5, 0.32), verts=vs)
            bmesh.ops.rotate(bm, cent=(0, 0, 0), matrix=Matrix.Rotation(ang, 3, 'Z'), verts=vs)
            bmesh.ops.translate(bm, vec=(c.x, c.y, c.z + z_lift), verts=vs)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = _object(name, me, [mat], coll, parent, smooth=False)
    mod = ob.modifiers.new("Bevel", 'BEVEL')
    mod.width = 0.12
    mod.segments = 2
    return ob


def build_wallet_half(name, side, coll, cards, leather, lining, edge, thread):
    """One half of an open bifold. side=+1 (right) or -1 (left). Built in half-local coordinates
    (x from the fold outward, mirrored for the left half), lying on its own empty.

    cards: list of (pocket index, kind, data) where kind is 'plain' (material) or 'cardio' (root).
    Returns the half's empty.
    """
    L, H = 108.0, 90.0
    tilt = math.radians(2.0)
    root = bpy.data.objects.new(name, None)
    coll.objects.link(root)
    root.location = (side * 2.6, 0, L * math.sin(tilt))
    root.rotation_euler = (0, side * tilt, 0)
    if side < 0:
        root.scale = (-1, 1, 1)  # mirror; meshes are double-sided in Cycles so this is safe

    def rr(x0, y0, x1, y1, r=6.0):
        return rounded_rect(x0, y0, x1, y1, r)

    hb, ht = -H / 2, H / 2
    z = 0.0
    slab(name + "_shell", rr(0, hb, L, ht), z, 1.3, [leather, edge], coll, root, bevel=0.35)
    z += 1.3
    slab(name + "_lining", rr(0, hb, L, ht), z, 0.8, [lining, edge], coll, root, bevel=0.25)
    z += 0.8
    stitch_line(name + "_stitch_outer", rr(2.2, hb + 2.2, L - 2.2, ht - 2.2, 4.0), thread, coll, root,
                closed=True, z_lift=z)

    tops = [34.0, 23.0, 12.0]  # slot openings, staggered like a real bifold
    gaps = []
    for k, top in enumerate(tops):
        card = next((cd for cd in cards if cd[0] == k), None)
        gap = 0.9
        if card is not None:
            gap = 4.4 if card[1] == "cardio" else 1.0
        gaps.append(gap)
        # the card sits on z, the pocket front sits gap above
        if card is not None:
            if card[1] == "plain":
                plain_card("%s_card%d" % (name, k), card[2], coll, root, 54.0, top + 8.0 - CARD_H / 2, z + 0.05)
            else:
                croot = card[2]
                croot.parent = root
                croot.matrix_parent_inverse = Matrix.Identity(4)
                lift = card[3] if len(card) > 3 else 35.0
                # resting on its two back LEDs (0.87 mm), so the board floats just above the lining
                croot.location = (54.0, top + lift - CARD_H / 2, z + 0.9 - bs.ZB)
                croot.rotation_euler = (0, 0, 0)
        # U-shaped spacer (sides + bottom) and the pocket front
        w = 4.0
        for part, (x0, y0, x1, y1) in {"l": (0, hb, w, top), "r": (L - w, hb, L, top), "b": (w, hb, L - w, hb + w)}.items():
            slab("%s_spacer%d%s" % (name, k, part), [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], z, gap,
                 [lining, edge], coll, root)
        z += gap
        front = rr(0, hb, L, top, 6.0)
        slab("%s_pocket%d" % (name, k), front, z, 0.9, [leather, edge], coll, root, bevel=0.3)
        z += 0.9
        stitch_line("%s_stitch%d" % (name, k), [(2.2, top - 1.5), (2.2, hb + 2.2), (L - 2.2, hb + 2.2), (L - 2.2, top - 1.5)],
                    thread, coll, root, z_lift=z)
    return root, z


def build_wallet(cardio_root, coll=None, cardio_lift=35.0, yaw_deg=0.0):
    """Open cognac bifold lying on the table, CARDio pulled half out of the top right pocket."""
    c = coll or props_collection()
    wallet = bpy.data.objects.new("Wallet", None)
    c.objects.link(wallet)
    wallet.rotation_euler = (0, 0, math.radians(yaw_deg))
    leather = leather_material("Leather", (0.30, 0.13, 0.045))
    lining = leather_material("LeatherLining", (0.22, 0.095, 0.035), grain_scale=2.2)
    edge = edge_paint_material()
    thread = thread_material()
    navy = card_plastic_material("CardNavy", (0.012, 0.025, 0.08))
    ivory = card_plastic_material("CardIvory", (0.72, 0.70, 0.64))
    graphite = card_plastic_material("CardGraphite", (0.06, 0.06, 0.065), metallic=0.6, rough=0.35)
    sage = card_plastic_material("CardSage", (0.18, 0.26, 0.20))
    right, zr = build_wallet_half("WalletR", +1, c, [(0, "cardio", cardio_root, cardio_lift), (1, "plain", ivory),
                                                     (2, "plain", navy)], leather, lining, edge, thread)
    left, zl = build_wallet_half("WalletL", -1, c, [(0, "plain", graphite), (1, "plain", sage), (2, "plain", ivory)],
                                 leather, lining, edge, thread)
    # spine
    me = bpy.data.meshes.new("WalletSpine")
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=32, radius1=2.8, radius2=2.8, depth=90.0)
    bmesh.ops.rotate(bm, cent=(0, 0, 0), matrix=Matrix.Rotation(math.pi / 2, 3, 'X'), verts=bm.verts)
    bm.to_mesh(me)
    bm.free()
    sp = _object("WalletSpine", me, [leather], c)
    sp.location = (0, 0, 108 * math.sin(math.radians(2.0)) - 1.4)
    for ob in (right, left, sp):
        ob.parent = wallet
    bpy.context.view_layer.update()
    return wallet


# --------------------------------------------------------------------------- pile of cards (rigid bodies)
def card_collider(root, coll):
    """Box-per-part collision proxy in card-local coordinates (root must be at identity)."""
    inv = root.matrix_world.inverted()
    bm = bmesh.new()

    def add_box(lo, hi):
        res = bmesh.ops.create_cube(bm, size=1.0)
        vs = res["verts"]
        size = hi - lo
        bmesh.ops.scale(bm, vec=size, verts=vs)
        bmesh.ops.translate(bm, vec=(lo + hi) / 2, verts=vs)

    add_box(Vector((-bs.BW / 2, -bs.BH / 2, bs.ZB)), Vector((bs.BW / 2, bs.BH / 2, bs.ZT)))
    for comp in root.children:
        if comp.type != 'EMPTY':
            continue
        pts = []
        for ch in comp.children_recursive:
            if ch.type == 'MESH':
                for v in ch.bound_box:
                    pts.append(inv @ ch.matrix_world @ Vector(v))
        if not pts:
            continue
        lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
        hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
        if comp.location.z > 0:
            lo.z = max(lo.z, bs.ZT)
        else:
            hi.z = min(hi.z, bs.ZB)
        if (hi - lo).length < 0.05 or hi.z - lo.z < 0.02:
            continue
        add_box(lo, hi)
    me = bpy.data.meshes.new(root.name + "_collider")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(root.name + "_collider", me)
    coll.objects.link(ob)
    return ob


def _rb_add(ob, kind):
    with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob],
                                   selected_editable_objects=[ob]):
        bpy.ops.rigidbody.object_add(type=kind)


def _world_verts(ob):
    return [ob.matrix_world @ v.co for v in ob.data.vertices]


def drop_pile(roots, poses, frames=90, floor_z=0.0):
    """Stack cards one at a time: each starts 1 mm above the pile so far and settles under gravity
    (rigid bodies) while the cards already placed stay put. poses: [(xy, rot_euler)] per card; any z
    in the pose is ignored. Leaves each root at its settled transform and removes the physics."""
    sc = bpy.context.scene
    tmp = bpy.data.collections.new("PhysicsTmp")
    sc.collection.children.link(tmp)
    for root in roots:
        root.matrix_world = Matrix.Identity(4)
    bpy.context.view_layer.update()
    colliders = [card_collider(root, tmp) for root in roots]
    floor = bpy.data.objects.new("PhysicsFloor", bpy.data.meshes.new("PhysicsFloor"))
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(1000, 1000, 10), verts=bm.verts)
    bm.to_mesh(floor.data)
    bm.free()
    floor.location = (0, 0, floor_z - 5)
    tmp.objects.link(floor)

    if sc.rigidbody_world is None:
        with bpy.context.temp_override(scene=sc):
            bpy.ops.rigidbody.world_add()
    rbw = sc.rigidbody_world
    rbw.enabled = True
    rbw.substeps_per_frame = 60
    rbw.solver_iterations = 60
    rbw.point_cache.frame_start = 1
    rbw.point_cache.frame_end = frames
    sc.use_gravity = True
    sc.gravity = (0, 0, -9810.0)  # mm/s^2
    sc.frame_start = 1
    _rb_add(floor, 'PASSIVE')
    floor.rigid_body.collision_shape = 'BOX'
    floor.rigid_body.friction = 0.9

    placed = []
    for col, (loc, rot) in zip(colliders, poses):
        col.location = (loc[0], loc[1], 0.0)
        col.rotation_euler = rot
        bpy.context.view_layer.update()
        below = min(v.z for v in _world_verts(col))
        top = max([floor_z] + [v.z for p in placed for v in _world_verts(p)])
        col.location.z += top - below + 1.0
        _rb_add(col, 'ACTIVE')
        rb = col.rigid_body
        rb.collision_shape = 'MESH'
        rb.mesh_source = 'BASE'
        rb.mass = 0.008
        rb.friction = 0.85
        rb.restitution = 0.0
        rb.collision_margin = 0.05
        rb.linear_damping = 0.45
        rb.angular_damping = 0.85
        rbw.point_cache.frame_end = frames  # touching the world resets the cache
        for f in range(1, frames + 1):
            sc.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()
        settled = col.evaluated_get(dg).matrix_world.copy()
        sc.frame_set(1)
        col.matrix_world = settled
        rb.type = 'PASSIVE'
        placed.append(col)
        bpy.context.view_layer.update()

    final = [col.matrix_world.copy() for col in colliders]
    with bpy.context.temp_override(scene=sc):
        bpy.ops.rigidbody.world_remove()
    for ob in list(tmp.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    bpy.data.collections.remove(tmp)
    for root, m in zip(roots, final):
        root.matrix_world = m
    bpy.context.view_layer.update()
    return final
