#!/usr/bin/env python3
"""
Solar System Simulation — Panda3D

Controls:
  Mouse Drag / WASD / Arrow keys  — orbit camera
  Scroll wheel                    — zoom in / out
  + / -                           — speed up / slow down
  0                               — reset speed to 1×
  R                               — reset camera
  ESC                             — quit
"""

import sys
import math
import random

from direct.showbase.ShowBase import ShowBase
from direct.gui.OnscreenText import OnscreenText
from direct.task import Task
from panda3d.core import (
    AmbientLight, PointLight,
    Vec3, Vec4,
    Material,
    LineSegs,
    TextNode,
)


# ── Planet Definitions ─────────────────────────────────────────────────────────
#  (name, visual_radius, RGB_colour, orbit_radius, orbit_speed, axial_tilt, extras)
PLANET_DATA = [
    ("Mercury", 0.38, (0.75, 0.70, 0.65),  10.0, 4.74,  0.0,  {}),
    ("Venus",   0.95, (0.92, 0.82, 0.55),  14.0, 3.50, 177.4, {}),
    ("Earth",   1.00, (0.25, 0.50, 0.92),  19.0, 3.00,  23.4, {"moon": True}),
    ("Mars",    0.55, (0.78, 0.38, 0.18),  26.0, 2.41,  25.2, {}),
    ("Jupiter", 2.80, (0.82, 0.72, 0.55),  40.0, 1.31,   3.1, {}),
    ("Saturn",  2.40, (0.92, 0.86, 0.62),  54.0, 0.97,  26.7, {"rings": True}),
    ("Uranus",  1.70, (0.55, 0.85, 0.92),  66.0, 0.68,  97.8, {}),
    ("Neptune", 1.65, (0.28, 0.40, 0.90),  78.0, 0.54,  28.3, {}),
]

# Self-rotation in degrees per real second at 1× simulation speed
SPIN_RATE = {
    "Mercury":   1.7,
    "Venus":    -0.4,   # retrograde
    "Earth":   100.0,
    "Mars":     97.0,
    "Jupiter": 240.0,
    "Saturn":  220.0,
    "Uranus":  -140.0,  # retrograde
    "Neptune": 150.0,
    "Moon":      3.7,
}


class SolarSystem(ShowBase):

    # ── Init ───────────────────────────────────────────────────────────────────
    def __init__(self):
        super().__init__()
        self.setBackgroundColor(0, 0, 0.01, 1)
        self.disableMouse()

        # Simulation state
        self.sim_time   = 0.0
        self.time_speed = 1.0
        self._keys      = {}

        # Camera orbit state
        self.cam_h    = 0.0
        self.cam_p    = -28.0
        self.cam_dist = 95.0
        self._drag    = False
        self._m_last  = None

        # Scene registries
        self._pivots  = {}   # name → orbit-pivot NodePath
        self._spheres = {}   # name → sphere NodePath
        self._orb_spd = {}   # name → orbit deg / sim-sec

        self._build_scene()
        self._setup_input()
        self._setup_hud()
        self.taskMgr.add(self._tick, "tick")

    # ── Scene ──────────────────────────────────────────────────────────────────
    def _build_scene(self):
        self._setup_lights()
        self._make_starfield()
        self._make_sun()
        self._make_planets()
        self._make_asteroid_belt(orbit_r=31.5, spread=2.2, count=600)

    def _setup_lights(self):
        al = AmbientLight("ambient")
        al.setColor(Vec4(0.07, 0.07, 0.11, 1))
        self.render.setLight(self.render.attachNewNode(al))

        pl = PointLight("sun_light")
        pl.setColor(Vec4(1.8, 1.6, 1.1, 1))
        pl.setAttenuation(Vec3(1, 0, 0.00035))
        plnp = self.render.attachNewNode(pl)
        plnp.setPos(0, 0, 0)
        self.render.setLight(plnp)

    def _make_starfield(self, count=4000):
        rng = random.Random(0)
        ls  = LineSegs()
        for _ in range(count):
            th = rng.uniform(0, math.tau)
            ph = math.acos(rng.uniform(-1.0, 1.0))
            r  = 700.0
            x  = r * math.sin(ph) * math.cos(th)
            y  = r * math.sin(ph) * math.sin(th)
            z  = r * math.cos(ph)
            b  = rng.uniform(0.4, 1.0)
            ls.setColor(b, b, rng.uniform(0.85, 1.0), 1)
            ls.moveTo(x, y, z)
            ls.drawTo(x + 0.5, y + 0.5, z + 0.5)
        self.render.attachNewNode(ls.create())

    def _make_sun(self):
        sun = self._make_sphere("Sun", 5.0, (1.0, 0.88, 0.15),
                                self.render, emissive=True)
        self._spheres["Sun"] = sun

        # Corona glow rings
        for radius, alpha in [(5.4, 0.10), (5.9, 0.06), (6.6, 0.03)]:
            self._draw_circle(self.render, radius, (1.0, 0.75, 0.2, alpha),
                              thick=2, segs=120)

    def _make_planets(self):
        for name, radius, color, orb_r, spd, tilt, extras in PLANET_DATA:
            # Faint orbit guide ring
            self._draw_circle(self.render, orb_r, (0.20, 0.20, 0.30, 1))

            # Pivot: parented to render, rotates at origin to carry the planet
            pivot = self.render.attachNewNode(f"{name}_pivot")
            self._pivots[name]  = pivot
            self._orb_spd[name] = spd

            # Planet sphere offset from the pivot along X
            sp = self._make_sphere(name, radius, color, pivot)
            sp.setX(orb_r)
            sp.setR(tilt)                        # axial tilt as visual roll
            self._spheres[name] = sp
            self._attach_label(sp, name, scale=0.55 / radius)

            if extras.get("moon"):
                self._make_moon(pivot, orb_r)
            if extras.get("rings"):
                self._make_saturn_rings(sp, inner_r=3.1, outer_r=5.9)

    def _make_moon(self, earth_pivot, earth_orbit_r):
        """
        The moon pivot is a child of the *earth orbit pivot* (not the sphere),
        so Earth's self-spin does not drag the Moon along.
        """
        mp = earth_pivot.attachNewNode("Moon_pivot")
        mp.setX(earth_orbit_r)        # place it at Earth's orbital distance

        self._pivots["Moon"]  = mp
        self._orb_spd["Moon"] = 13.2

        moon = self._make_sphere("Moon", 0.27, (0.79, 0.79, 0.76), mp)
        moon.setX(2.6)
        self._spheres["Moon"] = moon
        self._attach_label(moon, "Moon", scale=0.55 / 0.27)

    def _make_saturn_rings(self, parent, inner_r, outer_r, bands=10, segs=260):
        for b in range(bands):
            t = b / max(bands - 1, 1)
            r = inner_r + t * (outer_r - inner_r)
            a = 0.85 - t * 0.40
            color = (0.88, 0.80, 0.58, a) if b % 2 == 0 else \
                    (0.65, 0.55, 0.38, a * 0.7)
            self._draw_circle(parent, r, color, thick=1.5, segs=segs)

    def _make_asteroid_belt(self, orbit_r, spread, count):
        rng = random.Random(7)
        ls  = LineSegs()
        ls.setColor(0.48, 0.42, 0.33, 1)
        ls.setThickness(1.5)
        for _ in range(count):
            r = orbit_r + rng.uniform(-spread, spread)
            a = rng.uniform(0, math.tau)
            z = rng.uniform(-0.4, 0.4)
            x, y = r * math.cos(a), r * math.sin(a)
            ls.moveTo(x, y, z)
            ls.drawTo(x + 0.10, y + 0.10, z)
        self.render.attachNewNode(ls.create())

    # ── Geometry helpers ───────────────────────────────────────────────────────
    def _make_sphere(self, name, radius, color, parent, emissive=False):
        s = self.loader.loadModel("models/misc/sphere")
        s.setName(name)
        s.reparentTo(parent)
        s.setScale(radius)
        mat = Material()
        c = Vec4(*color, 1)
        mat.setDiffuse(c)
        mat.setAmbient(Vec4(color[0] * 0.3, color[1] * 0.3, color[2] * 0.3, 1))
        mat.setSpecular(Vec4(0.20, 0.20, 0.20, 1))
        mat.setShininess(15)
        if emissive:
            mat.setEmission(c)
        s.setMaterial(mat)
        return s

    def _draw_circle(self, parent, radius, color, thick=1, segs=180):
        ls = LineSegs()
        ls.setColor(*color)
        ls.setThickness(thick)
        for i in range(segs + 1):
            a = (i / segs) * math.tau
            x, y = radius * math.cos(a), radius * math.sin(a)
            if i == 0:
                ls.moveTo(x, y, 0)
            else:
                ls.drawTo(x, y, 0)
        parent.attachNewNode(ls.create())

    def _attach_label(self, parent_np, text, scale=0.6):
        """Billboard text label that always faces the camera."""
        tn = TextNode(f"{text}_label")
        tn.setText(text)
        tn.setAlign(TextNode.ACenter)
        tn.setTextColor(1, 1, 1, 0.9)
        lnp = parent_np.attachNewNode(tn)
        lnp.setScale(scale)
        lnp.setPos(0, 0, 1.55)
        lnp.setBillboardPointEye()

    # ── Input ──────────────────────────────────────────────────────────────────
    def _setup_input(self):
        nav_keys = ("arrow_left", "arrow_right", "arrow_up", "arrow_down",
                    "a", "d", "w", "s")
        for k in nav_keys:
            self.accept(k,         lambda k=k: self._keys.__setitem__(k, True))
            self.accept(f"{k}-up", lambda k=k: self._keys.__setitem__(k, False))

        self.accept("wheel_up",   lambda: self._do_zoom(-7))
        self.accept("wheel_down", lambda: self._do_zoom(+7))
        self.accept("=",   lambda: self._adj_speed(+0.5))
        self.accept("+",   lambda: self._adj_speed(+0.5))
        self.accept("-",   lambda: self._adj_speed(-0.5))
        self.accept("0",   lambda: setattr(self, "time_speed", 1.0))
        self.accept("r",   self._reset_camera)
        self.accept("escape", sys.exit)
        self.accept("mouse1",    self._drag_start)
        self.accept("mouse1-up", self._drag_stop)

    def _drag_start(self):
        self._drag = True
        if self.mouseWatcherNode.hasMouse():
            self._m_last = (self.mouseWatcherNode.getMouseX(),
                            self.mouseWatcherNode.getMouseY())

    def _drag_stop(self):
        self._drag   = False
        self._m_last = None

    def _do_zoom(self, delta):
        self.cam_dist = max(12, min(250, self.cam_dist + delta))

    def _adj_speed(self, delta):
        self.time_speed = max(0.0, min(20.0, self.time_speed + delta))

    def _reset_camera(self):
        self.cam_h, self.cam_p, self.cam_dist = 0.0, -28.0, 95.0

    # ── Camera orbit ───────────────────────────────────────────────────────────
    def _update_camera(self):
        # Mouse drag
        if self._drag and self.mouseWatcherNode.hasMouse():
            mx = self.mouseWatcherNode.getMouseX()
            my = self.mouseWatcherNode.getMouseY()
            if self._m_last:
                dx = mx - self._m_last[0]
                dy = my - self._m_last[1]
                self.cam_h -= dx * 65
                self.cam_p  = max(-88, min(-1, self.cam_p + dy * 42))
            self._m_last = (mx, my)

        # Keyboard
        spd = 1.3
        if self._keys.get("arrow_left")  or self._keys.get("a"): self.cam_h -= spd
        if self._keys.get("arrow_right") or self._keys.get("d"): self.cam_h += spd
        if self._keys.get("arrow_up")    or self._keys.get("w"):
            self.cam_p = max(-88, self.cam_p - 0.9)
        if self._keys.get("arrow_down")  or self._keys.get("s"):
            self.cam_p = min(-1,  self.cam_p + 0.9)

        hr = math.radians(self.cam_h)
        pr = math.radians(self.cam_p)
        d  = self.cam_dist
        self.camera.setPos(
             d * math.cos(pr) * math.sin(hr),
            -d * math.cos(pr) * math.cos(hr),
            -d * math.sin(pr)
        )
        self.camera.lookAt(0, 0, 0)

    # ── HUD ────────────────────────────────────────────────────────────────────
    def _setup_hud(self):
        OnscreenText(
            text="Solar System",
            pos=(-1.33, 0.93), scale=0.068,
            fg=(1.0, 0.92, 0.3, 1), align=TextNode.ALeft
        )
        self._spd_label = OnscreenText(
            text="Speed: 1.0×", mayChange=True,
            pos=(-1.33, 0.83), scale=0.054,
            fg=(0.75, 0.95, 1.0, 1), align=TextNode.ALeft
        )
        OnscreenText(
            text=(
                "Drag / WASD / ↑↓←→   orbit\n"
                "Scroll wheel          zoom\n"
                "+ / –                 speed\n"
                "0                     reset speed\n"
                "R                     reset camera\n"
                "ESC                   quit"
            ),
            pos=(-1.33, -0.65), scale=0.046,
            fg=(0.65, 0.80, 1.0, 1), align=TextNode.ALeft
        )

    # ── Main Loop ──────────────────────────────────────────────────────────────
    def _tick(self, task):
        dt = globalClock.getDt()
        self.sim_time += dt * self.time_speed

        # ── Orbit pivots (absolute heading = deterministic, no drift) ──────────
        for name, spd in self._orb_spd.items():
            self._pivots[name].setH(self.sim_time * spd * 10.0)

        # ── Self-rotation ──────────────────────────────────────────────────────
        for name, rate in SPIN_RATE.items():
            if name in self._spheres:
                s = self._spheres[name]
                s.setH(s.getH() + dt * rate * self.time_speed)

        # ── Sun spin ───────────────────────────────────────────────────────────
        sun = self._spheres.get("Sun")
        if sun:
            sun.setH(sun.getH() + dt * 7 * self.time_speed)

        self._update_camera()
        self._spd_label.setText(f"Speed: {self.time_speed:.1f}×")
        return Task.cont


if __name__ == "__main__":
    SolarSystem().run()