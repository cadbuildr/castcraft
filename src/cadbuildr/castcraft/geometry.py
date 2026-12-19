"""Frame math for placing sketches.

Foundation frames carry a local (position, quaternion) and chain through
``top_frame``; SolidCraft wants a sketch plane as world ``{origin, x_dir,
y_dir}``. Quaternions are in foundation's order: (w, x, y, z).
"""

from __future__ import annotations

import math

Vec3 = tuple[float, float, float]
Quat = tuple[float, float, float, float]

_EPS = 1e-12


def clean(n: float) -> float:
    """Snap float noise (2.2e-16 from a 90 degree quaternion) to clean values."""
    if abs(n) < _EPS:
        return 0.0
    r = round(n, 9)
    return 0.0 if r == 0 else r


def clean_vec(v: Vec3) -> list[float]:
    return [clean(v[0]), clean(v[1]), clean(v[2])]


def quat_multiply(a: Quat, b: Quat) -> Quat:
    """Hamilton product a * b."""
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
    )


def rotate(q: Quat, v: Vec3) -> Vec3:
    """Rotate v by the unit quaternion q."""
    w, x, y, z = q
    vx, vy, vz = v
    tx = 2 * (y * vz - z * vy)
    ty = 2 * (z * vx - x * vz)
    tz = 2 * (x * vy - y * vx)
    return (
        vx + w * tx + (y * tz - z * ty),
        vy + w * ty + (z * tx - x * tz),
        vz + w * tz + (x * ty - y * tx),
    )


def add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def compose(parent: tuple[Vec3, Quat], local: tuple[Vec3, Quat]) -> tuple[Vec3, Quat]:
    """A child's local pose composed onto its parent's world pose."""
    return (
        add(parent[0], rotate(parent[1], local[0])),
        quat_multiply(parent[1], local[1]),
    )


def cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def normalize(v: Vec3) -> Vec3:
    n = math.sqrt(dot(v, v))
    if n < _EPS:
        raise ValueError("zero-length direction")
    return (v[0] / n, v[1] / n, v[2] / n)
