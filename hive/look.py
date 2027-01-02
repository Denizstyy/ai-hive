"""Colours and the small images (rounded shapes, hexagons) that Tk cannot draw itself.

Images are made here as PNG with soft edges, so no image library is needed.
"""
import base64
import math
import struct
import tkinter as tk
import zlib

BG, PANEL, FIELD, RAISED, LINE = "#14162b", "#1d2040", "#171933", "#2b2f59", "#363b6b"
TEXT, MUTED, GREY = "#f2f0fa", "#a9acd0", "#7a7ea6"
HONEY, HONEY_LIGHT, INK = "#ffc653", "#ffd98a", "#201a08"
BLUE, GREEN, ORANGE, RED = "#8fb2ff", "#67dfa9", "#ffa666", "#ff95a0"
SELECT = "#474d8c"


def rgb(colour):
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def mix(first, second, share):
    """`share` of the second colour over the first."""
    return "#" + "".join(f"{round(a + (b - a) * share):02x}" for a, b in zip(rgb(first), rgb(second)))


def _png(width, height, pixel, stretch=0):
    """`stretch` repeats the middle column and row that many times."""
    rows = []
    for y in range(height):
        row = [pixel(x + .5, y + .5) for x in range(width)]
        row[width // 2] *= stretch + 1
        rows.append((b"\0" + b"".join(row)) * (stretch + 1 if y == height // 2 else 1))
    width, height, rows = width + stretch, height + stretch, b"".join(rows)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b""))


def _box(width, height, radius):
    def distance(x, y):
        dx, dy = abs(x - width / 2) - width / 2 + radius, abs(y - height / 2) - height / 2 + radius
        return math.hypot(max(dx, 0), max(dy, 0)) + min(max(dx, dy), 0) - radius
    return distance


def _hexagon(width, height, radius):
    """Standing on a corner, like a cell of a honeycomb."""
    size = width / 2 - radius
    kx, ky, kz = -math.sqrt(3) / 2, .5, 1 / math.sqrt(3)

    def distance(x, y):
        px, py = abs(y - height / 2), abs(x - width / 2)
        reach = 2 * min(kx * px + ky * py, 0)
        px, py = px - reach * kx, py - reach * ky
        px, py = px - max(-kz * size, min(kz * size, px)), py - size
        return math.copysign(math.hypot(px, py), py) - radius
    return distance


def _check(size):
    points = [(.27, .52), (.44, .69), (.74, .34)]

    def distance(x, y):
        best = size
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            ax, ay, bx, by = ax * size, ay * size, bx * size, by * size
            along = max(0, min(1, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / ((bx - ax) ** 2 + (by - ay) ** 2)))
            best = min(best, math.hypot(x - ax - along * (bx - ax), y - ay - along * (by - ay)))
        return best - size * .07
    return distance


class Images:
    """Makes each image once and keeps it alive."""

    def __init__(self, root, px):
        self.root, self.px, self.made = root, px, {}

    def _shape(self, key, width, height, distance, fill, edge, line, mark=None, stretch=0):
        if key not in self.made:
            inner, outer = bytes(rgb(fill)), bytes(rgb(edge or fill))
            ink = bytes(rgb(INK))

            def pixel(x, y):
                far = distance(x, y)
                alpha = max(0, min(1, .5 - far))
                if not alpha:
                    return b"\0\0\0\0"
                share = max(0, min(1, far + line + .5)) if edge else 0
                colour = bytes(round(a + (b - a) * share) for a, b in zip(inner, outer))
                if mark:
                    share = max(0, min(1, .5 - mark(x, y)))
                    colour = bytes(round(a + (b - a) * share) for a, b in zip(colour, ink))
                return colour + bytes([round(alpha * 255)])
            self.made[key] = tk.PhotoImage(master=self.root, format="png",
                                           data=base64.b64encode(_png(width, height, pixel, stretch)))
        return self.made[key]

    def box(self, fill, edge=None, radius=8, stretch=60):
        # Tk fills a widget by repeating the middle part. A small middle makes that very slow.
        radius = self.px(radius)
        size = 2 * radius + 4
        return self._shape(("box", fill, edge, radius), size, size, _box(size, size, radius), fill, edge, self.px(1),
                           stretch=stretch)

    def tick(self, chosen):
        size = self.px(18)      # the rest of the width is the gap before the text
        return self._shape(("tick", chosen), size + self.px(8), size, _box(size, size, self.px(5)), HONEY if chosen else FIELD,
                           HONEY if chosen else GREY, self.px(1.5), _check(size) if chosen else None)

    def hexagon(self, width, fill, edge=None, line=1.5):
        width = self.px(width)
        height = math.ceil(width * 1.1547)
        return self._shape(("hex", width, fill, edge, line), width, height,
                           _hexagon(width, height, width * .1), fill, edge, self.px(line))
