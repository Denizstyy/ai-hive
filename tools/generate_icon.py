#!/usr/bin/env python3
"""Generate the AI HIVE app icon using only the Python standard library."""
import argparse
import math
import os
import struct
import zlib

SIZE = 512
SCALE = 2
N = SIZE * SCALE
pixels = bytearray(N * N * 4)

def put(x, y, color):
    if 0 <= x < N and 0 <= y < N:
        i = (y * N + x) * 4
        pixels[i:i + 4] = bytes((*color, 255))

def line(x1, y1, x2, y2, color, width):
    x1 *= SCALE; y1 *= SCALE; x2 *= SCALE; y2 *= SCALE
    w = width * SCALE / 2
    minx = max(0, int(min(x1, x2) - w - 1))
    maxx = min(N - 1, int(max(x1, x2) + w + 1))
    miny = max(0, int(min(y1, y2) - w - 1))
    maxy = min(N - 1, int(max(y1, y2) + w + 1))
    dx = x2 - x1; dy = y2 - y1
    denom = dx * dx + dy * dy or 1
    for y in range(miny, maxy + 1):
        for x in range(minx, maxx + 1):
            t = max(0, min(1, ((x - x1) * dx + (y - y1) * dy) / denom))
            if (x - (x1 + t * dx)) ** 2 + (y - (y1 + t * dy)) ** 2 <= w * w:
                put(x, y, color)

def circle(cx, cy, radius, color, width=0):
    cx *= SCALE; cy *= SCALE; radius *= SCALE
    w = width * SCALE / 2
    pad = w + 1 if width else 1
    for y in range(max(0, int(cy - radius - pad)), min(N, int(cy + radius + pad + 1))):
        for x in range(max(0, int(cx - radius - pad)), min(N, int(cx + radius + pad + 1))):
            dist = math.hypot(x - cx, y - cy)
            if (abs(dist - radius) <= w) if width else (dist <= radius):
                put(x, y, color)

def hexagon(cx, cy, radius, color, width):
    points = [
        (cx + math.cos(math.radians(-90 + i * 60)) * radius,
         cy + math.sin(math.radians(-90 + i * 60)) * radius)
        for i in range(6)
    ]
    for i in range(6):
        line(*points[i], *points[(i + 1) % 6], color, width)

# Rounded dark tile with transparent outer corners.
for y in range(N):
    for x in range(N):
        px = x / SCALE; py = y / SCALE
        qx = max(0, abs(px - 256) - 144)
        qy = max(0, abs(py - 256) - 144)
        if qx * qx + qy * qy <= 112 * 112:
            put(x, y, (9, 16, 30))

# Subtle inset panel.
for y in range(44 * SCALE, 468 * SCALE):
    for x in range(44 * SCALE, 468 * SCALE):
        px = x / SCALE; py = y / SCALE
        qx = max(0, abs(px - 256) - 118)
        qy = max(0, abs(py - 256) - 118)
        if qx * qx + qy * qy <= 88 * 88:
            put(x, y, (16, 30, 49))

nodes = []
for i in range(6):
    angle = math.radians(-90 + i * 60)
    nodes.append((256 + 145 * math.cos(angle), 256 + 145 * math.sin(angle)))
palette = [(112, 170, 255), (85, 223, 208), (165, 140, 255),
           (85, 223, 208), (112, 170, 255), (165, 140, 255)]
for i, (x, y) in enumerate(nodes):
    line(256, 256, x, y, palette[i], 11)
hexagon(256, 256, 91, (95, 183, 231), 13)
for i, (x, y) in enumerate(nodes):
    hexagon(x, y, 34, palette[i], 10)
    circle(x, y, 8, (232, 245, 255))
circle(256, 256, 31, (235, 247, 255))
circle(256, 256, 13, (85, 223, 208))

# 2x supersampling downsample.
out = bytearray(SIZE * SIZE * 4)
for y in range(SIZE):
    for x in range(SIZE):
        vals = [0, 0, 0, 0]
        for oy in range(2):
            for ox in range(2):
                j = (((y * 2 + oy) * N) + (x * 2 + ox)) * 4
                for c in range(4):
                    vals[c] += pixels[j + c]
        k = (y * SIZE + x) * 4
        for c in range(4):
            out[k + c] = vals[c] // 4

def chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data +
            struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff))

raw = b"".join(b"\x00" + bytes(out[y * SIZE * 4:(y + 1) * SIZE * 4])
               for y in range(SIZE))
png = (b"\x89PNG\r\n\x1a\n" +
       chunk(b"IHDR", struct.pack(">2I5B", SIZE, SIZE, 8, 6, 0, 0, 0)) +
       chunk(b"IDAT", zlib.compress(raw, 9)) +
       chunk(b"IEND", b""))

parser = argparse.ArgumentParser()
parser.add_argument("--output", default=os.path.join(
    os.path.dirname(__file__), "..", "assets", "icon.png"))
args = parser.parse_args()
os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
with open(args.output, "wb") as icon_file:
    icon_file.write(png)
print(args.output)
