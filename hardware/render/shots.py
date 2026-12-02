"""Studio, cameras and per-shot setup for the CARDio renders.

Used by render.py; call render(shot, out_path, quality) after build_scene.build().
"""
import math
import os

import bpy
from mathutils import Euler, Matrix, Vector

QUALITY = "final"  # set by render()
# Blender's bundled studio HDRI, used only for reflections.
HDRI = os.path.join(bpy.utils.system_resource('DATAFILES'), "studiolights", "world", "studio.exr")

POWER = 1e6  # millimetre scene: W at 1 m -> same irradiance at 1 mm

# Firmware colours (firmware/src/color.h)
NERVE_TEAL = (0.00, 0.55, 0.80)

# chain order from base of the cord to the top of the brain (for the heartbeat wave)
TREE_DEPTH = {  # graph distance from LED4 (base) along the tree
    "LED4": 0, "LED2": 1, "LED12": 2, "LED1": 2, "LED6": 3, "LED3": 4,
    "LED10": 5, "LED8": 5, "LED5": 5, "LED9": 6, "LED7": 6,
}


def hr_colour(bpm):
    """Same ramp as colourForBpm() in the firmware: blue -> teal -> green -> amber -> red."""
    stops = [(50, (0.10, 0.22, 1.00)), (65, (0.00, 0.70, 0.75)), (80, (0.05, 0.95, 0.30)),
             (100, (1.00, 0.55, 0.00)), (130, (1.00, 0.02, 0.06))]
    if bpm <= stops[0][0]:
        return stops[0][1]
    for (b0, c0), (b1, c1) in zip(stops, stops[1:]):
        if bpm <= b1:
            t = (bpm - b0) / (b1 - b0)
            return tuple(a + (b - a) * t for a, b in zip(c0, c1))
    return stops[-1][1]


def coll(name):
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(c)
    return c


def clear_collection(name):
    c = bpy.data.collections.get(name)
    if c:
        for ob in list(c.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
    return coll(name)


# --------------------------------------------------------------------------- render settings
def setup_render(res, quality):
    sc = bpy.context.scene
    sc.render.engine = 'CYCLES'
    cy = sc.cycles
    cy.device = 'GPU'
    prefs = bpy.context.preferences.addons['cycles'].preferences
    prefs.compute_device_type = 'METAL'
    prefs.refresh_devices()
    for d in prefs.devices:
        d.use = d.type == 'METAL'
    final = quality == 'final'
    cy.samples = 768 if final else 96
    cy.use_adaptive_sampling = True
    cy.adaptive_threshold = 0.006 if final else 0.03
    cy.use_denoising = True
    cy.denoiser = 'OPENIMAGEDENOISE'
    cy.max_bounces = 16
    cy.transmission_bounces = 12
    cy.glossy_bounces = 8
    cy.sample_clamp_indirect = 8.0
    cy.blur_glossy = 0.5
    sc.render.resolution_x, sc.render.resolution_y = res
    sc.render.resolution_percentage = 100 if final else 40
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_depth = '8'
    try:
        sc.view_settings.view_transform = 'Khronos PBR Neutral'
        sc.view_settings.look = 'None'
    except TypeError:
        sc.view_settings.view_transform = 'AgX'
        sc.view_settings.look = 'AgX - Medium High Contrast'
    sc.view_settings.exposure = 0.0


def setup_compositor(bloom=0.0):
    sc = bpy.context.scene
    nt = bpy.data.node_groups.get("CARDio_Comp")
    if nt is None:
        nt = bpy.data.node_groups.new("CARDio_Comp", "CompositorNodeTree")
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    if not nt.interface.items_tree:
        nt.interface.new_socket("Image", in_out='OUTPUT', socket_type='NodeSocketColor')
    rl = nt.nodes.new("CompositorNodeRLayers")
    out = nt.nodes.new("NodeGroupOutput")
    if bloom > 0:
        g = nt.nodes.new("CompositorNodeGlare")
        g.inputs["Type"].default_value = 'Bloom'
        g.inputs["Quality"].default_value = 'High'
        g.inputs["Threshold"].default_value = 2.0
        g.inputs["Strength"].default_value = bloom
        g.inputs["Size"].default_value = 0.6
        nt.links.new(rl.outputs["Image"], g.inputs["Image"])
        nt.links.new(g.outputs["Image"], out.inputs[0])
    else:
        nt.links.new(rl.outputs["Image"], out.inputs[0])
    sc.compositing_node_group = nt
    sc.render.use_compositing = True


# --------------------------------------------------------------------------- world, floor, lights
def setup_world(strength=0.25, bg=(0.004, 0.004, 0.005), rot_z=0.0):
    w = bpy.data.worlds.get("Studio") or bpy.data.worlds.new("Studio")
    bpy.context.scene.world = w
    try:
        w.use_nodes = True
    except Exception:
        pass
    nt = w.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputWorld")
    env = nt.nodes.new("ShaderNodeTexEnvironment")
    env.image = bpy.data.images.load(HDRI, check_existing=True)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Rotation"].default_value = (0, 0, rot_z)
    nt.links.new(tc.outputs["Generated"], mp.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], env.inputs["Vector"])
    hdr = nt.nodes.new("ShaderNodeBackground")
    hdr.inputs["Strength"].default_value = strength
    nt.links.new(env.outputs["Color"], hdr.inputs["Color"])
    cam_bg = nt.nodes.new("ShaderNodeBackground")
    cam_bg.inputs["Color"].default_value = (*bg, 1)
    cam_bg.inputs["Strength"].default_value = 1.0
    lp = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(hdr.outputs[0], mix.inputs[1])
    nt.links.new(cam_bg.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])


def floor_material(color, rough):
    m = bpy.data.materials.get("Floor") or bpy.data.materials.new("Floor")
    try:
        m.use_nodes = True
    except Exception:
        pass
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    b = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(b.outputs[0], out.inputs[0])
    tc = nt.nodes.new("ShaderNodeTexCoord")
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 0.6
    nz.inputs["Detail"].default_value = 8
    nz.inputs["Roughness"].default_value = 0.65
    nt.links.new(tc.outputs["Object"], nz.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeMapRange")
    ramp.inputs["To Min"].default_value = 0.92
    ramp.inputs["To Max"].default_value = 1.08
    nt.links.new(nz.outputs["Fac"], ramp.inputs["Value"])
    mul = nt.nodes.new("ShaderNodeMix")
    mul.data_type = 'RGBA'
    mul.blend_type = 'MULTIPLY'
    mul.inputs["Factor"].default_value = 1.0
    mul.inputs["A"].default_value = (*color, 1)
    nt.links.new(ramp.outputs[0], mul.inputs["B"])
    nt.links.new(mul.outputs["Result"], b.inputs["Base Color"])
    rr = nt.nodes.new("ShaderNodeMapRange")
    rr.inputs["To Min"].default_value = rough - 0.08
    rr.inputs["To Max"].default_value = rough + 0.08
    nt.links.new(nz.outputs["Fac"], rr.inputs["Value"])
    nt.links.new(rr.outputs[0], b.inputs["Roughness"])
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.04
    bump.inputs["Distance"].default_value = 0.05
    fine = nt.nodes.new("ShaderNodeTexNoise")
    fine.inputs["Scale"].default_value = 9.0
    fine.inputs["Detail"].default_value = 6
    nt.links.new(tc.outputs["Object"], fine.inputs["Vector"])
    nt.links.new(fine.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
    return m


def setup_floor(color=(0.030, 0.031, 0.034), rough=0.55, z=0.0):
    c = clear_collection("Studio_Floor")
    me = bpy.data.meshes.get("Floor") or bpy.data.meshes.new("Floor")
    me.clear_geometry()
    s = 3000
    me.from_pydata([(-s, -s, 0), (s, -s, 0), (s, s, 0), (-s, s, 0)], [], [(0, 1, 2, 3)])
    me.materials.clear()
    me.materials.append(floor_material(color, rough))
    ob = bpy.data.objects.new("Floor", me)
    ob.location.z = z
    c.objects.link(ob)
    return ob


def area_light(c, name, loc, target, power_w, size, color=(1, 1, 1), size_y=None, spread=180):
    ld = bpy.data.lights.new(name, 'AREA')
    ld.energy = power_w * POWER
    ld.color = color
    ld.shape = 'RECTANGLE'
    ld.size = size
    ld.size_y = size_y or size
    ld.spread = math.radians(spread)
    ob = bpy.data.objects.new(name, ld)
    c.objects.link(ob)
    ob.location = loc
    look_at(ob, target)
    return ob


def look_at(ob, target, roll=0.0):
    d = Vector(target) - Vector(ob.location)
    q = d.to_track_quat('-Z', 'Y')
    ob.rotation_euler = q.to_euler()
    if roll:
        ob.rotation_euler.rotate(Euler((0, 0, roll)))


# --------------------------------------------------------------------------- cards, pose & LEDs
def base_name(name):
    """'LED3_window.002' -> 'LED3_window' (linked copies of the card get numeric suffixes)."""
    return name.split(".")[0]


def card_root(root=None):
    return root or bpy.data.objects["CARD_ROOT"]


def card_objects(root=None):
    root = card_root(root)
    return root, [o for o in root.children_recursive if o.type in ('MESH', 'FONT')]


def pose_card(loc=(0, 0, 0), rot=(0, 0, 0), drop=True, lift=0.0, root=None):
    root, obs = card_objects(root)
    root.location = loc
    root.rotation_euler = rot
    bpy.context.view_layer.update()
    if drop:
        zmin = min((o.matrix_world @ Vector(v)).z for o in obs for v in o.bound_box)
        root.location.z += -zmin + lift
        bpy.context.view_layer.update()
    return root


def duplicate_card(name):
    """Linked copy of the whole card (shares meshes and materials, own transforms and LED state)."""
    src = bpy.data.objects["CARD_ROOT"]
    parent = coll("Card_Copies")
    c = bpy.data.collections.new(name)
    parent.children.link(c)
    mapping = {}
    for o in [src] + list(src.children_recursive):
        n = o.copy()
        c.objects.link(n)
        mapping[o] = n
    for o, n in mapping.items():
        if o.parent in mapping:
            n.parent = mapping[o.parent]
            n.matrix_parent_inverse = o.matrix_parent_inverse.copy()
    root = mapping[src]
    root.name = name
    return root


def reset_props():
    """Remove everything a previous shot added: props, card copies, glow lights; show the main card."""
    for cname in ("Props", "LED_Lights", "Sensor_Light"):
        clear_collection(cname)
    copies = bpy.data.collections.get("Card_Copies")
    if copies:
        for c in list(copies.children):
            for ob in list(c.objects):
                bpy.data.objects.remove(ob, do_unlink=True)
            bpy.data.collections.remove(c)
    root, obs = card_objects()
    root.parent = None
    root.matrix_parent_inverse = Matrix.Identity(4)
    root.scale = (1, 1, 1)
    for o in [root] + obs:
        o.hide_render = False
    for block in (bpy.data.meshes, bpy.data.curves, bpy.data.lights):
        for d in list(block):
            if d.users == 0:
                block.remove(d)


def led_bodies():
    """Collection of every LED part on every card, excluded from the glow lights (light linking)."""
    lb = bpy.data.collections.get("LED_Bodies")
    if lb is None:
        lb = bpy.data.collections.new("LED_Bodies")  # not linked to the scene: linking-only
    for ob in list(lb.objects):
        lb.objects.unlink(ob)
    for root in bpy.data.objects:
        n = base_name(root.name)
        if root.type == 'EMPTY' and (n.startswith("LED") or n == "PWR"):
            for ch in root.children:
                lb.objects.link(ch)
    for co in lb.collection_objects:
        co.light_linking.link_state = 'EXCLUDE'
    return lb


def set_leds(colours, strength=30.0, light_w=0.012, root=None, clear=True):
    """colours: {ref: (r,g,b,intensity)} for one card; adds a small point light above each lit LED.

    clear=True switches every LED on every card off first; pass clear=False to light another card.
    """
    root = card_root(root)
    c = clear_collection("LED_Lights") if clear else coll("LED_Lights")
    lb = led_bodies()
    pool = bpy.data.objects if clear else root.children_recursive
    for ob in pool:
        if base_name(ob.name).endswith("_window"):
            ob["led_color"] = (0.0, 0.0, 0.0)
            ob["led_strength"] = 0.0
    windows = {base_name(o.name)[:-len("_window")]: o for o in root.children_recursive
               if base_name(o.name).endswith("_window")}
    for ref, (r, g, b, k) in colours.items():
        win = windows.get(ref)
        if win is None or k <= 0:
            continue
        win["led_color"] = (r, g, b)
        win["led_strength"] = strength * k
        # point light just above the window, following the card pose
        ld = bpy.data.lights.new(ref + "_glow", 'POINT')
        ld.energy = light_w * k * POWER
        ld.color = (r, g, b)
        ld.shadow_soft_size = 0.55
        lo = bpy.data.objects.new(ref + "_glow", ld)
        c.objects.link(lo)
        lo.parent = win.parent
        lo.location = (0, 0, 1.25)
        lo.light_linking.receiver_collection = lb
        lo.light_linking.blocker_collection = lb
    for ob in bpy.data.objects:  # mark window data dirty so the attribute updates
        if base_name(ob.name).endswith("_window"):
            ob.update_tag()


def heartbeat_wave(bpm=72, front=0.75, width=2.2, floor=0.18, extra=None):
    """A heartbeat travelling up the tree: LEDs at the wavefront are brightest."""
    col = hr_colour(bpm)
    out = {}
    for ref, d in TREE_DEPTH.items():
        k = math.exp(-((d - front * 6) / width) ** 2)
        out[ref] = (*col, max(floor, k))
    out["PWR"] = (0.1, 1.0, 0.15, 0.25)
    if extra:
        out.update(extra)
    return out


# --------------------------------------------------------------------------- camera
def camera(name, loc, target, lens=85, ortho=None, fstop=None, focus=None, shift=(0, 0), sensor=36):
    c = coll("Cameras")
    cd = bpy.data.cameras.get(name) or bpy.data.cameras.new(name)
    ob = bpy.data.objects.get(name)
    if ob is None:
        ob = bpy.data.objects.new(name, cd)
        c.objects.link(ob)
    cd.sensor_width = sensor
    cd.clip_start = 1
    cd.clip_end = 20000
    if ortho:
        cd.type = 'ORTHO'
        cd.ortho_scale = ortho
    else:
        cd.type = 'PERSP'
        cd.lens = lens
    cd.shift_x, cd.shift_y = shift
    ob.location = loc
    look_at(ob, target)
    cd.dof.use_dof = fstop is not None
    if fstop is not None:
        cd.dof.aperture_fstop = fstop / 1000.0  # aperture is computed in metres; scene is in mm
        cd.dof.aperture_blades = 7
        cd.dof.focus_distance = (Vector(focus or target) - Vector(loc)).length
    bpy.context.scene.camera = ob
    return ob


def studio_lights(key=(-190, -190, 225), key_w=0.8, key_size=200, rim=(40, 260, 110), rim_w=1.0,
                  fill=(260, -60, 170), fill_w=0.2, warm=(1.0, 0.95, 0.88), cool=(0.85, 0.92, 1.0), target=(0, 0, 0)):
    c = clear_collection("Studio_Lights")
    area_light(c, "Key", key, target, key_w, key_size, warm)
    area_light(c, "Rim", rim, target, rim_w, 420, cool, size_y=60)
    area_light(c, "Fill", fill, target, fill_w, 260, cool)
    return c


# --------------------------------------------------------------------------- shots
def shot_top():
    """Straight-down product shot of the front, LEDs mid-heartbeat."""
    setup_render((2400, 1600), QUALITY)
    setup_world(0.06, rot_z=0.6)
    setup_floor((0.032, 0.033, 0.036), 0.6)
    pose_card((0, 0, 0), (0, 0, 0))
    studio_lights()
    set_leds(heartbeat_wave(76, front=0.55), strength=22, light_w=0.002)
    camera("Cam_Top", (0, 0, 600), (0, 0, 0), ortho=97.0)
    setup_compositor(0.12)


def shot_back():
    """Straight-down product shot of the back (name, URL and logo)."""
    setup_render((2400, 1600), QUALITY)
    setup_world(0.06, rot_z=0.6)
    setup_floor((0.032, 0.033, 0.036), 0.6)
    pose_card((0, 0, 0), (0, math.pi, 0))   # flipped left-right, like turning the card over
    studio_lights()
    set_leds({"LED13": (*NERVE_TEAL, 1.0), "LED14": (*NERVE_TEAL, 1.0)}, strength=22, light_w=0.002)
    camera("Cam_Back", (0, 0, 600), (0, 0, 0), ortho=97.0)
    setup_compositor(0.12)


def shot_hero():
    """Three-quarter view, card flat on a dark surface, heartbeat running up the tree."""
    setup_render((2400, 1350), QUALITY)
    setup_world(0.04, rot_z=2.2)
    setup_floor((0.026, 0.027, 0.030), 0.5)
    pose_card((0, 0, 0), (0, 0, math.radians(-8)))
    studio_lights(key=(-230, -120, 190), key_w=0.9, rim=(110, 280, 70), rim_w=0.5, fill=(240, -90, 120), fill_w=0.18)
    set_leds(heartbeat_wave(78, front=0.6), strength=22, light_w=0.002)
    camera("Cam_Hero", (-62, -205, 118), (2, 4, 0), lens=72, fstop=40, focus=(10, 4, 1))
    setup_compositor(0.15)


def shot_macro():
    """Low close-up across the LED tree and heart."""
    setup_render((2400, 1350), QUALITY)
    setup_world(0.04, rot_z=2.2)
    setup_floor((0.026, 0.027, 0.030), 0.5)
    pose_card((0, 0, 0), (0, 0, 0))
    studio_lights(key=(-170, -170, 150), key_w=0.8, rim=(60, 260, 60), rim_w=1.2, fill=(220, -60, 100), fill_w=0.15)
    set_leds(heartbeat_wave(76, front=0.7), strength=22, light_w=0.0014)
    camera("Cam_Macro", (0, -52, 32), (19, 5, 1), lens=100, fstop=55, focus=(17.4, 1.6, 1.6))
    setup_compositor(0.2)


def shot_angle_back():
    """The back, tilted up off the surface, bullet LEDs glowing."""
    setup_render((2400, 1350), QUALITY)
    setup_world(0.04, rot_z=1.2)
    setup_floor((0.026, 0.027, 0.030), 0.5)
    pose_card((0, 0, 0), (math.radians(-14), math.pi, math.radians(6)), lift=6.0)
    studio_lights(key=(-220, -150, 200), key_w=0.9, rim=(80, 280, 90), rim_w=1.2, fill=(240, -90, 120), fill_w=0.18)
    set_leds({"LED13": (*NERVE_TEAL, 1.0), "LED14": (*NERVE_TEAL, 1.0)}, strength=22, light_w=0.002)
    camera("Cam_AngleBack", (60, -210, 110), (-2, 0, 6), lens=75, fstop=40, focus=(-8, 8, 10))
    setup_compositor(0.15)


def shot_thumb():
    """A thumb on the sensor while the card is plugged in: heartbeat on the tree, red glow in the thumb."""
    import props
    setup_render((2400, 1350), QUALITY)
    setup_world(0.05, rot_z=2.2)
    setup_floor((0.026, 0.027, 0.030), 0.5)
    root = pose_card((0, 0, 0), (0, 0, 0))
    props.build_usb_cable(root, floor_z=0.0)
    props.build_thumb(props.props_collection(), root, heading_deg=52.0)
    props.sensor_glow(root)
    studio_lights(key=(-160, -230, 210), key_w=1.0, rim=(120, 270, 80), rim_w=0.8, fill=(250, -70, 110), fill_w=0.25)
    set_leds(heartbeat_wave(72, front=0.55), strength=22, light_w=0.002)
    camera("Cam_Thumb", (112, -170, 118), (6, -4, 4), lens=68, fstop=32, focus=(-4, -12, 8))
    setup_compositor(0.15)


PILE_POSES = [  # (position, rotation) each card is lowered onto the pile at (z is worked out);
    # the last one is the lit, plugged-in card
    ((0.0, 0.0, 6.0), (0.02, 0.0, 0.18)),
    ((7.0, 5.0, 18.0), (math.pi + 0.03, 0.0, -0.36)),
    ((-6.0, 3.0, 30.0), (0.04, -0.02, 0.55)),
    ((4.0, -4.0, 42.0), (math.pi - 0.02, 0.03, -0.1)),
    ((2.0, 1.0, 54.0), (0.03, 0.02, 0.26)),
]


def shot_pile():
    """A loose pile of cards dropped on the table (rigid-body simulation); the top one is plugged in."""
    import props
    setup_render((2400, 1350), QUALITY)
    setup_world(0.05, rot_z=2.2)
    setup_floor((0.026, 0.027, 0.030), 0.5)
    roots = [duplicate_card("CARD_%d" % i) for i in range(len(PILE_POSES) - 1)] + [card_root()]
    props.drop_pile(roots, PILE_POSES)
    top = roots[-1]
    props.build_usb_cable(top, floor_z=0.0)
    # rim kept low: the top cards tilt a few degrees and would otherwise mirror it
    studio_lights(key=(-230, -170, 210), key_w=1.0, rim=(-150, 290, 60), rim_w=0.7, fill=(250, -60, 120), fill_w=0.22)
    set_leds(heartbeat_wave(58, front=0.5), strength=22, light_w=0.002, root=top)
    centre = sum((r.matrix_world.translation for r in roots), Vector()) / len(roots)
    camera("Cam_Pile", (centre.x - 125, centre.y - 215, 115), (centre.x + 2, centre.y + 2, 4), lens=62, fstop=32,
           focus=tuple(top.matrix_world @ Vector((18, 4, 1))))
    setup_compositor(0.15)


def shot_wallet():
    """In a cognac bifold, pulled half out of the top pocket. Unplugged, so the LEDs are dark."""
    import props
    setup_render((2400, 1350), QUALITY)
    setup_world(0.06, rot_z=0.8)
    setup_floor((0.026, 0.027, 0.030), 0.5)
    root = card_root()
    props.build_wallet(root, cardio_lift=35.0, yaw_deg=-10.0)
    studio_lights(key=(-190, -170, 250), key_w=1.1, rim=(90, 270, 110), rim_w=0.9, fill=(260, -80, 130), fill_w=0.25)
    set_leds({}, strength=0.0, light_w=0.0)
    bpy.context.view_layer.update()
    c = root.matrix_world @ Vector((0, 4, 0))   # the part of the card out of the pocket
    camera("Cam_Wallet", (c.x - 55, c.y - 175, c.z + 240), (c.x - 12, c.y - 12, c.z - 2), lens=58, fstop=24,
           focus=tuple(c))
    setup_compositor(0.0)


SHOTS = {
    "top": shot_top,
    "back": shot_back,
    "hero": shot_hero,
    "macro": shot_macro,
    "angle_back": shot_angle_back,
    "thumb": shot_thumb,
    "pile": shot_pile,
    "wallet": shot_wallet,
}


def render(shot, out_path, quality="final"):
    """Set up one shot and render it to out_path (PNG or JPEG by extension)."""
    global QUALITY
    QUALITY = quality
    reset_props()
    SHOTS[shot]()
    sc = bpy.context.scene
    if out_path.lower().endswith((".jpg", ".jpeg")):
        sc.render.image_settings.file_format = 'JPEG'
        sc.render.image_settings.quality = 92
    sc.render.filepath = out_path
    bpy.ops.render.render(write_still=True)
    return out_path
