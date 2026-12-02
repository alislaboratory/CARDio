"""Build the CARDio Rev 3.0 render scene in Blender.

Board surface comes from Gerber masks (see gerber2png.py); components are
procedural models sized to their packages and placed from the JLC CPL file.
Units: 1 Blender unit = 1 mm. Board centre at the origin, top face at z=+0.8.

Used by render.py; call build(tex_dir, cpl_path) inside Blender.
"""
import csv
import math
import os

import bmesh
import bpy

TEX_DIR = None   # set by build()
CPL_PATH = None

# Board frame in Gerber coordinates (from the outline layer's centre line).
FX0, FY0, FX1, FY1 = 8.00009, 33.01509, 93.59996, 86.995
BW, BH = FX1 - FX0, FY1 - FY0
CX, CY = (FX0 + FX1) / 2, (FY0 + FY1) / 2
T = 1.6
ZT, ZB = T / 2, -T / 2
CORNER_R = 5.0

def gx(x):
    return x - CX


def gy(y):
    return y - CY


# --------------------------------------------------------------------------- scene reset
def reset():
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for coll in (bpy.data.meshes, bpy.data.materials, bpy.data.images, bpy.data.curves,
                 bpy.data.lights, bpy.data.cameras, bpy.data.worlds, bpy.data.node_groups):
        for block in list(coll):
            coll.remove(block)
    for c in list(bpy.data.collections):
        bpy.data.collections.remove(c)
    sc = bpy.context.scene
    sc.unit_settings.system = 'METRIC'
    sc.unit_settings.scale_length = 0.001
    sc.unit_settings.length_unit = 'MILLIMETERS'


def collection(name, parent=None):
    c = bpy.data.collections.new(name)
    (parent or bpy.context.scene.collection).children.link(c)
    return c


# --------------------------------------------------------------------------- materials
def new_mat(name):
    m = bpy.data.materials.new(name)
    try:
        m.use_nodes = True
    except Exception:
        pass
    return m


def principled(name, color, rough=0.5, metal=0.0, **kw):
    m = new_mat(name)
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    for k, v in kw.items():
        sock = b.inputs[k]
        if isinstance(v, (tuple, list)) and len(v) == 3:
            v = (*v, 1)
        sock.default_value = v
    m.diffuse_color = (*color, 1)
    return m


def load_tex(name):
    path = os.path.join(TEX_DIR, name + ".png")
    img = bpy.data.images.load(path, check_existing=True)
    img.colorspace_settings.name = 'Non-Color'
    return img


def board_face_material(side):
    """Black soldermask, HASL pads, white silkscreen, drilled holes, from Gerber masks."""
    m = new_mat("PCB_" + side)
    nt = m.node_tree
    N, L = nt.nodes, nt.links
    for n in list(N):
        N.remove(n)
    out = N.new("ShaderNodeOutputMaterial")
    out.location = (1400, 0)
    bsdf = N.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (1100, 0)
    L.new(bsdf.outputs[0], out.inputs[0])
    uv = N.new("ShaderNodeTexCoord")
    uv.location = (-1200, 0)

    def tex(name, y):
        t = N.new("ShaderNodeTexImage")
        t.image = load_tex(name)
        t.interpolation = 'Cubic'
        t.extension = 'EXTEND'
        t.location = (-1000, y)
        L.new(uv.outputs["UV"], t.inputs[0])
        return t.outputs["Color"]

    cu = tex(side + "_copper", 400)
    mask = tex(side + "_mask", 150)
    silk_raw = tex(side + "_silk", -100)
    drill = tex("drills", -350)

    def math_node(op, a, b=None, y=0, x=-700, clamp=True):
        n = N.new("ShaderNodeMath")
        n.operation = op
        n.use_clamp = clamp
        n.location = (x, y)
        for i, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                L.new(v, n.inputs[i])
        return n.outputs[0]

    inv_mask = math_node('SUBTRACT', 1.0, mask, y=0)
    silk = math_node('MULTIPLY', silk_raw, inv_mask, y=-150)          # silk is clipped at mask openings
    pad = math_node('MULTIPLY', cu, mask, y=250)                        # exposed copper -> HASL
    no_drill = math_node('SUBTRACT', 1.0, drill, y=-300)

    def mix(fac, a, b, y, x=-200):
        n = N.new("ShaderNodeMix")
        n.data_type = 'RGBA'
        n.location = (x, y)
        L.new(fac, n.inputs["Factor"])
        for sock, v in (("A", a), ("B", b)):
            if isinstance(v, tuple):
                n.inputs[sock].default_value = (*v, 1)
            else:
                L.new(v, n.inputs[sock])
        return n.outputs["Result"]

    def mixf(fac, a, b, y, x=-200):
        n = N.new("ShaderNodeMix")
        n.data_type = 'FLOAT'
        n.location = (x, y)
        L.new(fac, n.inputs["Factor"])
        for sock, v in (("A", a), ("B", b)):
            if isinstance(v, (int, float)):
                n.inputs[sock].default_value = v
            else:
                L.new(v, n.inputs[sock])
        return n.outputs["Result"]

    # Large-scale variation so the mask doesn't look like flat CG black.
    noise = N.new("ShaderNodeTexNoise")
    noise.location = (-700, -600)
    noise.inputs["Scale"].default_value = 0.08
    noise.inputs["Detail"].default_value = 3
    L.new(uv.outputs["Object"], noise.inputs["Vector"])

    mask_black = (0.010, 0.010, 0.011)
    mask_cu = (0.022, 0.022, 0.024)
    tin = (0.80, 0.80, 0.80)
    fr4 = (0.30, 0.26, 0.14)
    silk_col = (0.86, 0.86, 0.84)

    c_mask = mix(cu, mask_black, mask_cu, 500)
    c_open = mix(cu, fr4, tin, 350)
    c = mix(mask, c_mask, c_open, 200, x=0)
    c = mix(silk, c, silk_col, 50, x=200)
    c = mix(drill, c, (0.0, 0.0, 0.0), -100, x=400)
    L.new(c, bsdf.inputs["Base Color"])

    metal = math_node('MULTIPLY', pad, no_drill, y=-450, x=400)
    L.new(metal, bsdf.inputs["Metallic"])

    # roughness: mask 0.42 (+ variation), HASL 0.22, silk 0.7
    nrough = N.new("ShaderNodeMapRange")
    nrough.location = (-400, -600)
    nrough.inputs["To Min"].default_value = 0.22
    nrough.inputs["To Max"].default_value = 0.32
    L.new(noise.outputs["Fac"], nrough.inputs["Value"])
    r = mixf(pad, nrough.outputs[0], 0.2, -650, x=0)
    r = mixf(silk, r, 0.72, -700, x=200)
    r = mixf(drill, r, 1.0, -750, x=400)
    L.new(r, bsdf.inputs["Roughness"])

    # soldermask lacquer coat (not on silk or pads)
    coat = math_node('MULTIPLY', inv_mask, math_node('SUBTRACT', 1.0, silk, y=-850, x=0), y=-850, x=200)
    coat = math_node('MULTIPLY', coat, 0.22, y=-850, x=400)
    L.new(coat, bsdf.inputs["Coat Weight"])
    bsdf.inputs["Coat Roughness"].default_value = 0.18
    # lacquered mask reflects less than the default dielectric; keep pads/silk at default
    spec = mixf(inv_mask, 1.0, 0.45, -900, x=600)
    L.new(spec, bsdf.inputs["Specular IOR Level"])

    # height: copper relief under mask, silk ink on top, wavy HASL on pads
    hn = N.new("ShaderNodeTexNoise")
    hn.location = (-700, -1000)
    hn.inputs["Scale"].default_value = 3.0
    hn.inputs["Detail"].default_value = 2
    L.new(uv.outputs["Object"], hn.inputs["Vector"])
    h = math_node('MULTIPLY', cu, 0.8, y=-950, x=-400, clamp=False)
    h = math_node('ADD', h, math_node('MULTIPLY', silk, 0.6, y=-1050, x=-400, clamp=False), y=-950, x=-200, clamp=False)
    h = math_node('ADD', h, math_node('MULTIPLY', pad, math_node('MULTIPLY', hn.outputs["Fac"], 0.8, y=-1150, x=-400, clamp=False), y=-1150, x=-200, clamp=False), y=-1000, x=0, clamp=False)
    h = math_node('SUBTRACT', h, math_node('MULTIPLY', drill, 2.0, y=-1250, x=0, clamp=False), y=-1050, x=200, clamp=False)
    bump = N.new("ShaderNodeBump")
    bump.location = (800, -900)
    bump.inputs["Strength"].default_value = 1.0
    bump.inputs["Distance"].default_value = 0.03
    L.new(h, bump.inputs["Height"])
    L.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return m


def led_window_material():
    """Clear-ish epoxy window whose emission comes from per-object properties."""
    m = new_mat("LED_window")
    nt = m.node_tree
    N, L = nt.nodes, nt.links
    b = N.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (0.75, 0.74, 0.66, 1)
    b.inputs["Roughness"].default_value = 0.1
    b.inputs["Transmission Weight"].default_value = 0.85
    b.inputs["IOR"].default_value = 1.5
    a_col = N.new("ShaderNodeAttribute")
    a_col.attribute_type = 'OBJECT'
    a_col.attribute_name = "led_color"
    a_col.location = (-500, -300)
    a_str = N.new("ShaderNodeAttribute")
    a_str.attribute_type = 'OBJECT'
    a_str.attribute_name = "led_strength"
    a_str.location = (-500, -500)
    L.new(a_col.outputs["Color"], b.inputs["Emission Color"])
    L.new(a_str.outputs["Fac"], b.inputs["Emission Strength"])
    return m


def laser_mark_material(name="LaserMark", col=(0.20, 0.20, 0.20)):
    return principled(name, col, rough=0.85)


# --------------------------------------------------------------------------- geometry helpers
def link(ob, coll):
    coll.objects.link(ob)
    return ob


def mesh_object(name, verts, faces, mat, coll, parent=None, smooth=False):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.validate()
    me.update()
    if mat is not None:
        me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    link(ob, coll)
    if parent is not None:
        ob.parent = parent
    if smooth:
        for p in me.polygons:
            p.use_smooth = True
    return ob


def bevel(ob, width, segments=2, angle=40):
    mod = ob.modifiers.new("Bevel", 'BEVEL')
    mod.width = width
    mod.segments = segments
    mod.limit_method = 'ANGLE'
    mod.angle_limit = math.radians(angle)
    mod.harden_normals = False
    return ob


def box(name, x0, y0, z0, x1, y1, z1, mat, coll, parent=None, bev=0.0, seg=2):
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
         (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    ob = mesh_object(name, v, f, mat, coll, parent)
    if bev > 0:
        bevel(ob, bev, seg)
    return ob


def cbox(name, cx, cy, z0, sx, sy, sz, mat, coll, parent=None, bev=0.0, seg=2):
    return box(name, cx - sx / 2, cy - sy / 2, z0, cx + sx / 2, cy + sy / 2, z0 + sz, mat, coll, parent, bev, seg)


def extrude_profile(name, prof, width, axis_out, mat, coll, parent=None, origin=(0, 0)):
    """prof: closed polygon in (s, z); extruded +-width/2 across, s runs along axis_out (unit 2D)."""
    ox, oy = origin
    ux, uy = axis_out
    px, py = -uy, ux
    verts = []
    for side in (-0.5, 0.5):
        for s, z in prof:
            verts.append((ox + ux * s + px * side * width, oy + uy * s + py * side * width, z))
    n = len(prof)
    faces = [tuple(range(n))[::-1], tuple(range(n, 2 * n))]
    for i in range(n):
        j = (i + 1) % n
        faces.append((i, j, n + j, n + i))
    ob = mesh_object(name, verts, faces, mat, coll, parent)
    # make normals consistent
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(ob.data)
    bm.free()
    return ob


def gullwing_profile(z_body, a, b, c, t):
    """Lead leaving the body at height z_body, bending down to a foot on the board."""
    cl = [(0.0, z_body), (a, z_body), (b, t / 2), (c, t / 2)]
    up, dn = [], []
    for i, (s, z) in enumerate(cl):
        if i == 0:
            dx, dz = cl[1][0] - s, cl[1][1] - z
        elif i == len(cl) - 1:
            dx, dz = s - cl[i - 1][0], z - cl[i - 1][1]
        else:
            dx, dz = cl[i + 1][0] - cl[i - 1][0], cl[i + 1][1] - cl[i - 1][1]
        ln = math.hypot(dx, dz)
        nx, nz = -dz / ln, dx / ln
        up.append((s + nx * t / 2, z + nz * t / 2))
        dn.append((s - nx * t / 2, z - nz * t / 2))
    return up + dn[::-1]


def text_obj(name, body, size, x, y, z, mat, coll, parent=None, rot=0.0, font=None):
    cu = bpy.data.curves.new(name, 'FONT')
    cu.body = body
    cu.size = size
    cu.align_x = 'CENTER'
    cu.align_y = 'CENTER'
    cu.extrude = 0.0
    if font is not None:
        cu.font = font
    cu.materials.append(mat)
    ob = bpy.data.objects.new(name, cu)
    link(ob, coll)
    if parent is not None:
        ob.parent = parent
    ob.location = (x, y, z)
    ob.rotation_euler = (0, 0, rot)
    return ob


def stadium(width, height, n=12):
    """Closed stadium outline in (u, v), CCW, centred at 0."""
    r = height / 2
    hw = width / 2 - r
    pts = []
    for i in range(n + 1):
        a = -math.pi / 2 + math.pi * i / n
        pts.append((hw + r * math.cos(a), r * math.sin(a)))
    for i in range(n + 1):
        a = math.pi / 2 + math.pi * i / n
        pts.append((-hw + r * math.cos(a), r * math.sin(a)))
    return pts


# --------------------------------------------------------------------------- board
def build_board(coll, mats):
    bm = bmesh.new()
    pts = []
    hw, hh, r = BW / 2, BH / 2, CORNER_R
    seg = 16
    for (cx, cy, a0) in ((hw - r, hh - r, 0), (-hw + r, hh - r, 90), (-hw + r, -hh + r, 180), (hw - r, -hh + r, 270)):
        for i in range(seg + 1):
            a = math.radians(a0 + 90 * i / seg)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    vb = [bm.verts.new((x, y, ZB)) for x, y in pts]
    vt = [bm.verts.new((x, y, ZT)) for x, y in pts]
    top = bm.faces.new(vt)
    top.material_index = 0
    bot = bm.faces.new(vb[::-1])
    bot.material_index = 1
    n = len(pts)
    for i in range(n):
        j = (i + 1) % n
        f = bm.faces.new((vb[i], vb[j], vt[j], vt[i]))
        f.material_index = 2
        f.smooth = True
    uv = bm.loops.layers.uv.new("UVMap")
    for f in (top, bot):
        for loop in f.loops:
            x, y, _ = loop.vert.co
            loop[uv].uv = ((x + hw) / BW, (y + hh) / BH)
    me = bpy.data.meshes.new("PCB")
    bm.to_mesh(me)
    bm.free()
    for m in (mats["pcb_top"], mats["pcb_bottom"], mats["fr4_edge"]):
        me.materials.append(m)
    ob = bpy.data.objects.new("PCB", me)
    link(ob, coll)
    bevel(ob, 0.06, 2, angle=60)
    return ob


# --------------------------------------------------------------------------- components
CHIPS = {
    # name: (L, W, H, kind)
    "C0402": (1.0, 0.5, 0.5, "cap"),
    "C0603": (1.6, 0.8, 0.8, "cap"),
    "C0805": (2.0, 1.25, 1.25, "cap"),
    "C1206": (3.2, 1.6, 1.3, "cap"),
    "R0402": (1.0, 0.5, 0.35, "res"),
    "R0603": (1.6, 0.8, 0.45, "res"),
    "L0201": (0.6, 0.3, 0.3, "ind"),
    "L0402": (1.0, 0.5, 0.5, "ind"),
}

RES_MARK = {"4.7kΩ": "472", "5.1kΩ": "512", "470Ω": "471"}

STANDOFF = 0.03  # solder gap under parts


def comp_root(name, x, y, rot_deg, bottom, coll):
    e = bpy.data.objects.new(name, None)
    e.empty_display_size = 1.0
    link(e, coll)
    if bottom:
        e.location = (gx(x), gy(y), ZB)
        e.rotation_euler = (math.pi, 0, math.radians(rot_deg))
    else:
        e.location = (gx(x), gy(y), ZT)
        e.rotation_euler = (0, 0, math.radians(rot_deg))
    return e


def build_chip(root, ref, pkg, value, coll, M):
    L, W, H, kind = CHIPS[pkg]
    cap = min(0.3, L * 0.22)
    z0 = STANDOFF
    bev = min(W, H) * 0.08
    if kind == "cap":
        cbox(ref + "_body", 0, 0, z0, L - 0.02, W, H, M["mlcc"], coll, root, bev)
    elif kind == "ind":
        cbox(ref + "_body", 0, 0, z0, L - 0.02, W, H, M["inductor"], coll, root, bev)
    else:
        cbox(ref + "_body", 0, 0, z0, L - 0.02, W, H - 0.04, M["ceramic"], coll, root, bev * 0.5)
        cbox(ref + "_coat", 0, 0, z0 + H - 0.06, L - 2 * cap - 0.04, W - 0.04, 0.06, M["res_coat"], coll, root, 0.015)
        mark = RES_MARK.get(value)
        if mark:
            text_obj(ref + "_mark", mark, W * 0.55, 0, 0, z0 + H + 0.002, M["silk_mark"], coll, root)
    for sgn in (-1, 1):
        cx = sgn * (L / 2 - cap / 2)
        cbox("%s_term%d" % (ref, sgn), cx, 0, z0 - 0.005, cap + 0.01, W + 0.02, H + 0.01, M["tin"], coll, root, bev)
        # solder fillet: a low wedge-ish block outside the terminal
        cbox("%s_fillet%d" % (ref, sgn), sgn * (L / 2 + 0.06), 0, 0, 0.16, W * 0.9, H * 0.35, M["solder"], coll, root, 0.05, 3)


def build_ws2812(root, ref, coll, M, mats_led_window):
    s, h = 2.0, 0.84
    floor = 0.30
    z0 = STANDOFF
    # base plate + frame walls (white plastic)
    cbox(ref + "_base", 0, 0, z0, s, s, floor, M["led_body"], coll, root, 0.04)
    wall = 0.18
    for name, (x0, y0, x1, y1) in {
        "n": (-s / 2, s / 2 - wall, s / 2, s / 2), "s": (-s / 2, -s / 2, s / 2, -s / 2 + wall),
        "e": (s / 2 - wall, -s / 2 + wall, s / 2, s / 2 - wall), "w": (-s / 2, -s / 2 + wall, -s / 2 + wall, s / 2 - wall),
    }.items():
        box(ref + "_wall_" + name, x0, y0, z0 + floor - 0.001, x1, y1, z0 + h, M["led_body"], coll, root, 0.03)
    # dies on the cavity floor
    zf = z0 + floor
    cbox(ref + "_ic", -0.25, 0.2, zf, 0.55, 0.45, 0.10, M["epoxy"], coll, root)
    for i, col in enumerate(("die_red", "die_green", "die_blue")):
        cbox("%s_die%d" % (ref, i), 0.35, -0.35 + i * 0.32, zf, 0.20, 0.20, 0.10, M[col], coll, root)
    # epoxy window filling the cavity
    win = cbox(ref + "_window", 0, 0, zf + 0.002, s - 2 * wall - 0.004, s - 2 * wall - 0.004, h - floor - 0.01,
               mats_led_window, coll, root)
    win["led_color"] = (0.0, 0.0, 0.0)
    win["led_strength"] = 0.0
    # terminals on the underside corners
    for sx in (-1, 1):
        for sy in (-1, 1):
            cbox("%s_pad%d%d" % (ref, sx, sy), sx * 0.62, sy * 0.55, 0, 0.55, 0.45, 0.04, M["solder"], coll, root, 0.01)
    return win


def build_led0603(root, ref, coll, M, mats_led_window):
    z0 = STANDOFF
    cbox(ref + "_base", 0, 0, z0, 1.6, 0.8, 0.25, M["led_body"], coll, root, 0.03)
    for sgn in (-1, 1):
        cbox("%s_term%d" % (ref, sgn), sgn * 0.65, 0, z0 - 0.005, 0.3, 0.82, 0.26, M["tin"], coll, root, 0.02)
    cbox(ref + "_die", 0, 0, z0 + 0.25, 0.25, 0.25, 0.08, M["die_green"], coll, root)
    win = cbox(ref + "_window", 0, 0, z0 + 0.25, 1.1, 0.78, 0.35, mats_led_window, coll, root, 0.12, 3)
    win["led_color"] = (0.0, 0.0, 0.0)
    win["led_strength"] = 0.0
    return win


def build_qfn(root, ref, coll, M, font):
    z0 = STANDOFF
    s, h = 5.0, 0.85
    cbox(ref + "_body", 0, 0, z0, s, s, h, M["epoxy"], coll, root, 0.05)
    # exposed lead ends along the four sides
    for k in range(8):
        off = -1.75 + k * 0.5
        for (x, y, sx, sy) in ((-s / 2, off, 0.06, 0.25), (s / 2, off, 0.06, 0.25), (off, -s / 2, 0.25, 0.06), (off, s / 2, 0.25, 0.06)):
            cbox("%s_lead%d_%d_%d" % (ref, k, int(x * 10), int(y * 10)), x, y, 0, sx, sy, 0.2, M["tin"], coll, root)
    # pin-1 dimple (top-left) and laser marking
    dot = bpy.data.meshes.new(ref + "_dot")
    bm = bmesh.new()
    bmesh.ops.create_circle(bm, cap_ends=True, radius=0.22, segments=24)
    bm.to_mesh(dot)
    bm.free()
    d = bpy.data.objects.new(ref + "_dot", dot)
    d.data.materials.append(M["laser_dark"])
    link(d, coll)
    d.parent = root
    d.location = (-1.85, 1.85, z0 + h + 0.003)
    text_obj(ref + "_m1", "ESP32-C3", 0.62, 0.2, 0.55, z0 + h + 0.003, M["laser"], coll, root, font=font)
    text_obj(ref + "_m2", "FH4", 0.62, 0.2, -0.25, z0 + h + 0.003, M["laser"], coll, root, font=font)
    text_obj(ref + "_m3", "XC2543", 0.45, 0.2, -1.0, z0 + h + 0.003, M["laser"], coll, root, font=font)


def build_sot223(root, ref, coll, M, value, font):
    """Built in the orientation used on CARDio (CPL rot 270): leads at -Y, tab at +Y."""
    z0 = 0.08
    bw, bd, bh = 6.5, 3.5, 1.6
    cbox(ref + "_body", 0, 0, z0, bw, bd, bh - z0, M["epoxy"], coll, root, 0.08)
    t = 0.25
    zb = z0 + 0.45
    for x in (-2.3, 0.0, 2.3):
        prof = gullwing_profile(zb, 0.25, 0.9, 1.75, t)
        extrude_profile("%s_lead%.1f" % (ref, x), prof, 0.7, (0, -1), M["tin"], coll, root, origin=(x, -bd / 2 + 0.05))
    prof = gullwing_profile(zb, 0.25, 0.9, 1.75, t)
    extrude_profile(ref + "_tab", prof, 3.0, (0, 1), M["tin"], coll, root, origin=(0, bd / 2 - 0.05))
    zt = bh + 0.003
    text_obj(ref + "_m1", "AMS1117", 0.85, 0, 0.45, zt, M["laser"], coll, root, font=font)
    text_obj(ref + "_m2", value, 0.75, 0, -0.65, zt, M["laser"], coll, root, font=font)


def build_sot23_6(root, ref, coll, M, font):
    z0 = 0.06
    cbox(ref + "_body", 0, 0, z0, 2.9, 1.6, 1.1 - z0, M["epoxy"], coll, root, 0.06)
    for x in (-0.95, 0.0, 0.95):
        for d in (-1, 1):
            prof = gullwing_profile(z0 + 0.35, 0.1, 0.4, 0.6, 0.13)
            extrude_profile("%s_lead%.2f_%d" % (ref, x, d), prof, 0.4, (0, d), M["tin"], coll, root, origin=(x, d * 0.78))
    text_obj(ref + "_m1", "UL6", 0.6, 0, 0, 1.1 + 0.003, M["laser"], coll, root, font=font)


def build_crystal(root, ref, coll, M, font):
    z0 = STANDOFF
    cbox(ref + "_base", 0, 0, z0, 3.2, 2.5, 0.35, M["ceramic_tan"], coll, root, 0.05)
    cbox(ref + "_lid", 0, 0, z0 + 0.35, 3.0, 2.3, 0.42, M["lid"], coll, root, 0.12, 3)
    for sx in (-1, 1):
        for sy in (-1, 1):
            cbox("%s_pad%d%d" % (ref, sx, sy), sx * 1.1, sy * 0.85, 0, 0.9, 0.7, 0.05, M["solder"], coll, root, 0.02)
    text_obj(ref + "_m1", "LK40", 0.6, 0, 0.3, z0 + 0.77 + 0.002, M["laser_dark"], coll, root, font=font)
    text_obj(ref + "_m2", "5AM", 0.6, 0, -0.4, z0 + 0.77 + 0.002, M["laser_dark"], coll, root, font=font)


def build_max30102(root, ref, coll, M):
    """OESIP-14, 3.3 (x) x 5.6 (y) x 1.55 mm, long axis along Y."""
    z0 = STANDOFF
    w, l, h = 3.3, 5.6, 1.55
    glass_t = 0.3
    cbox(ref + "_body", 0, 0, z0, w, l, h - glass_t, M["epoxy"], coll, root, 0.05)
    zt = z0 + h - glass_t
    # optics under the glass: photodiode near one end, LED dies near the other, a light barrier between
    cbox(ref + "_pd", 0, 1.2, zt, 1.3, 1.3, 0.04, M["photodiode"], coll, root)
    cbox(ref + "_ledsub", 0, -1.45, zt, 1.2, 0.9, 0.03, M["ceramic"], coll, root)
    cbox(ref + "_led_r", -0.25, -1.45, zt + 0.03, 0.25, 0.25, 0.08, M["die_red"], coll, root)
    cbox(ref + "_led_ir", 0.25, -1.45, zt + 0.03, 0.25, 0.25, 0.08, M["die_ir"], coll, root)
    cbox(ref + "_barrier", 0, -0.2, zt, w - 0.2, 0.3, glass_t - 0.01, M["epoxy"], coll, root)
    cbox(ref + "_glass", 0, 0, zt, w - 0.1, l - 0.1, glass_t, M["sensor_glass"], coll, root, 0.03)
    for i in range(7):
        y = -2.4 + i * 0.8
        for sx in (-1, 1):
            cbox("%s_pad%d_%d" % (ref, i, sx), sx * 1.2, y, 0, 0.5, 0.35, 0.04, M["solder"], coll, root)


def build_usb_c(root, ref, coll, M):
    """Top-mount USB-C receptacle; opening faces -X (the board edge). Built in board orientation."""
    # Local frame: root sits at the CPL centre (14.1, 75.82); place the shell from x=7.7 to 15.05 (Gerber).
    x_front = 7.7 - 14.1
    x_back = 15.05 - 14.1
    w, h = 8.94, 3.26
    tw = 0.25
    outer = stadium(w, h, 14)
    inner = stadium(w - 2 * tw, h - 2 * tw, 14)
    zc = h / 2 + 0.02
    bm = bmesh.new()
    o_f = [bm.verts.new((x_front, u, zc + v)) for u, v in outer]
    o_b = [bm.verts.new((x_back, u, zc + v)) for u, v in outer]
    i_f = [bm.verts.new((x_front, u, zc + v)) for u, v in inner]
    depth = x_back - 0.4
    i_b = [bm.verts.new((depth, u, zc + v)) for u, v in inner]
    n = len(outer)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((o_f[i], o_f[j], o_b[j], o_b[i]))
        bm.faces.new((o_f[j], o_f[i], i_f[i], i_f[j]))
        bm.faces.new((i_f[i], i_f[j], i_b[j], i_b[i]))
    bm.faces.new(o_b)
    bm.faces.new(i_b)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(ref + "_shell")
    bm.to_mesh(me)
    bm.free()
    me.materials.append(M["usb_shell"])
    sh = bpy.data.objects.new(ref + "_shell", me)
    link(sh, coll)
    sh.parent = root
    for p in me.polygons:
        p.use_smooth = True
    try:
        sh.modifiers.new("Smooth", 'SMOOTH_BY_ANGLE')
    except Exception:
        pass
    # tongue with contacts
    tongue = cbox(ref + "_tongue", (x_front + 0.9 + depth) / 2, 0, zc - 0.35, depth - x_front - 0.9, 6.6, 0.7,
                  M["usb_plastic"], coll, root, 0.05)
    for k in range(12):
        y = -2.75 + k * 0.5
        for zz in (zc + 0.35, zc - 0.35 - 0.012):
            cbox("%s_ct%d_%d" % (ref, k, int(zz * 100)), (x_front + 0.9 + depth) / 2 + 0.6, y, zz,
                 depth - x_front - 2.6, 0.25, 0.012, M["gold"], coll, root)
    # rear SMD legs
    for k in range(12):
        y = -3.0 + k * (6.0 / 11)
        prof = gullwing_profile(0.5, 0.1, 0.5, 1.6, 0.12)
        extrude_profile("%s_leg%d" % (ref, k), prof, 0.28, (1, 0), M["tin"], coll, root, origin=(x_back - 0.05, y))
    # through-hole shell tabs dropping into the slots
    for xs in (11.72 - 14.1, 15.92 - 14.1):
        for ys in (71.494 - 75.82, 80.144 - 75.82):
            cbox("%s_tab%.1f%.1f" % (ref, xs, ys), xs, ys, -1.6, 0.5, 0.2, 2.0, M["usb_shell"], coll, root)
    return sh


# --------------------------------------------------------------------------- scene
def build_materials():
    M = {}
    M["pcb_top"] = board_face_material("top")
    M["pcb_bottom"] = board_face_material("bottom")
    M["fr4_edge"] = principled("FR4_edge", (0.16, 0.145, 0.10), 0.65)
    M["tin"] = principled("Tin", (0.82, 0.82, 0.83), 0.22, 1.0)
    M["solder"] = principled("Solder", (0.78, 0.78, 0.80), 0.18, 1.0)
    M["mlcc"] = principled("MLCC", (0.42, 0.33, 0.22), 0.55)
    M["inductor"] = principled("Inductor", (0.28, 0.24, 0.20), 0.5)
    M["ceramic"] = principled("Ceramic", (0.85, 0.85, 0.82), 0.6)
    M["ceramic_tan"] = principled("CeramicTan", (0.62, 0.52, 0.38), 0.6)
    M["res_coat"] = principled("ResistorCoat", (0.012, 0.012, 0.012), 0.45)
    M["epoxy"] = principled("Epoxy", (0.018, 0.018, 0.019), 0.5)
    M["laser"] = laser_mark_material("Laser", (0.16, 0.16, 0.16))
    M["laser_dark"] = laser_mark_material("LaserDark", (0.05, 0.05, 0.05))
    M["silk_mark"] = principled("ResMark", (0.75, 0.75, 0.72), 0.7)
    M["led_body"] = principled("LEDBody", (0.86, 0.85, 0.80), 0.45, **{"Subsurface Weight": 0.2})
    M["die_red"] = principled("DieRed", (0.5, 0.05, 0.03), 0.3)
    M["die_green"] = principled("DieGreen", (0.1, 0.35, 0.12), 0.3)
    M["die_blue"] = principled("DieBlue", (0.05, 0.08, 0.4), 0.3)
    M["die_ir"] = principled("DieIR", (0.2, 0.08, 0.12), 0.3)
    M["photodiode"] = principled("Photodiode", (0.05, 0.07, 0.12), 0.2, 0.3)
    M["lid"] = principled("CrystalLid", (0.75, 0.75, 0.74), 0.32, 1.0)
    M["usb_shell"] = principled("USBShell", (0.86, 0.86, 0.86), 0.32, 1.0, **{"Anisotropic": 0.5})
    M["usb_plastic"] = principled("USBPlastic", (0.02, 0.02, 0.02), 0.5)
    M["gold"] = principled("Gold", (0.95, 0.72, 0.35), 0.2, 1.0)
    M["sensor_glass"] = principled("SensorGlass", (0.18, 0.16, 0.14), 0.05, **{"Transmission Weight": 1.0, "IOR": 1.5})
    return M


def build_components(coll, M, win_mat):
    font = None
    leds = {}
    with open(CPL_PATH, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        ref = r["Designator"]
        fp = r["Footprint"]
        x = float(r["Mid X"].replace("mm", ""))
        y = float(r["Mid Y"].replace("mm", ""))
        rot = float(r["Rotation"])
        bottom = r["Layer"].strip().upper() == "B"
        val = r["Comment"]
        if fp.startswith("WIFI"):
            continue  # PCB antenna is copper only
        if fp.startswith("SOT-223"):
            root = comp_root(ref, x, y, rot - 270, bottom, coll)
        elif fp.startswith("USB-C"):
            root = comp_root(ref, x, y, rot - 270, bottom, coll)
        else:
            root = comp_root(ref, x, y, rot, bottom, coll)
        if fp in CHIPS:
            build_chip(root, ref, fp, val, coll, M)
        elif fp.startswith("LED-SMD_4P"):
            leds[ref] = build_ws2812(root, ref, coll, M, win_mat)
        elif fp.startswith("LED0603"):
            leds[ref] = build_led0603(root, ref, coll, M, win_mat)
        elif fp.startswith("QFN-32"):
            build_qfn(root, ref, coll, M, font)
        elif fp.startswith("SOT-223"):
            build_sot223(root, ref, coll, M, "3.3" if "3.3" in val else "1.8", font)
        elif fp.startswith("SOT-23-6"):
            build_sot23_6(root, ref, coll, M, font)
        elif fp.startswith("CRYSTAL"):
            build_crystal(root, ref, coll, M, font)
        elif fp.startswith("OESIP-14"):
            build_max30102(root, ref, coll, M)
        elif fp.startswith("USB-C"):
            build_usb_c(root, ref, coll, M)
        else:
            print("no model for", ref, fp)
    return leds


def build_card():
    M = build_materials()
    win = led_window_material()
    card = collection("CARDio")
    rig = bpy.data.objects.new("CARD_ROOT", None)
    rig.empty_display_size = 20
    link(rig, card)
    pcb = build_board(card, M)
    pcb.parent = rig
    comps = collection("Components", card)
    leds = build_components(comps, M, win)
    for ob in comps.objects:
        if ob.parent is None:
            ob.parent = rig
    return rig, leds


def build(tex_dir, cpl_path):
    """Clear the current file and build the card. Returns the LED references found."""
    global TEX_DIR, CPL_PATH
    TEX_DIR, CPL_PATH = tex_dir, cpl_path
    reset()
    _, leds = build_card()
    return sorted(leds)
