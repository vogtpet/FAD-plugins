# -*- coding: utf-8 -*-
"""FAD Change computation and statistics (ArcGIS-compatible)."""

import os
import re
import struct
import sys
import zlib

import numpy as np

TAG_RE = re.compile(r"GTB_FOS\s*,\s*<([^>]+)>")
PALETTE_FILE = os.path.join(os.path.dirname(__file__),
                            "frag_change_colormap.txt")


def read_palette(path=PALETTE_FILE):
    palette = {}
    handle = open(path, "r")
    try:
        for line in handle:
            parts = line.split()
            if len(parts) >= 4:
                palette[int(parts[0])] = (
                    int(parts[1]), int(parts[2]), int(parts[3]), 255)
    finally:
        handle.close()
    return palette


def parse_fos_tag(tag, path=None):
    tag = tag or ""
    match = TAG_RE.search(tag)
    if match:
        parts = [p.strip() for p in match.group(1).split(",")]
        if len(parts) < 6:
            return None
        return {"format": "pyguidos", "tiftype": parts[0],
                "for_thres": parts[1], "connect": parts[2],
                "method": parts[3], "pxlsize": parts[4],
                "wsize": parts[5]}
    if tag.strip().startswith("GTB_FOS"):
        window = None
        if path:
            stem = os.path.splitext(os.path.basename(path))[0]
            found = re.search(r"fad[^/]*_(\d+)$", stem, re.IGNORECASE)
            if found:
                window = found.group(1)
        return {"format": "gtb", "wsize": window}
    return None


def compute_change(a, b):
    a = np.asarray(a, dtype=np.uint8)
    b = np.asarray(b, dtype=np.uint8)
    out = np.full(a.shape, 102, dtype=np.uint8)
    out[(a == 101) & (b <= 100)] = 250
    out[(a <= 101) & (b == 101)] = 251
    both = (a <= 100) & (b <= 100)
    out[both] = (100 + a[both].astype(np.int16)
                 - b[both].astype(np.int16)).astype(np.uint8)
    out[(a == 102) | (b == 102)] = 254
    out[np.isin(a, (105, 106)) | np.isin(b, (105, 106))] = 253
    out[(a == 101) & (b == 101)] = 252
    return out


def _aggregate(matrix, groups):
    result = np.zeros((len(groups), len(groups)), dtype=matrix.dtype)
    for i, rows in enumerate(groups):
        for j, cols in enumerate(groups):
            result[i, j] = matrix[np.ix_(rows, cols)].sum()
    return result


def change_statistics(a, b, output):
    a = np.asarray(a, dtype=np.uint8)
    b = np.asarray(b, dtype=np.uint8)
    matrix = np.zeros((107, 107), dtype=np.int64)
    valid = (a <= 106) & (b <= 106)
    np.add.at(matrix, (a[valid], b[valid]), 1)

    land = _aggregate(matrix, [list(range(0, 101)), [101, 105, 106], [102]])
    classes = _aggregate(matrix, [
        [101, 105, 106], list(range(0, 10)), list(range(10, 40)),
        list(range(40, 60)), list(range(60, 90)), list(range(90, 101))])
    fg_ab = int(land[0, 0])
    ua_ab = int(land[0:2, 0:2].sum())
    totals_a = land.sum(axis=1)
    totals_b = land.sum(axis=0)
    fg_a = int(totals_a[0]); fg_b = int(totals_b[0])
    bg_a = int(matrix[101, :].sum()); bg_b = int(matrix[:, 101].sum())
    bg3_a = int(matrix[105, :].sum()); bg3_b = int(matrix[:, 105].sum())
    bg4_a = int(matrix[106, :].sum()); bg4_b = int(matrix[:, 106].sum())
    miss_a = int(totals_a[2]); miss_b = int(totals_b[2])

    class_a = [int(v) for v in classes.sum(axis=1)[1:6]]
    class_b = [int(v) for v in classes.sum(axis=0)[1:6]]
    diagonal = int(np.diag(classes)[1:6].sum())
    increase = int(classes[np.triu_indices(6, k=1)].sum())
    decrease = int(classes[np.tril_indices(6, k=-1)].sum())

    sum_a = int((np.arange(101) * matrix.sum(axis=1)[0:101]).sum())
    sum_b = int((np.arange(101) * matrix.sum(axis=0)[0:101]).sum())
    ru_a = fg_a + int(totals_a[1]); ru_b = fg_b + int(totals_b[1])
    avcon_a = sum_a / float(ru_a) if ru_a else 0.0
    fad_a = sum_a / float(fg_a) if fg_a else 0.0
    avcon_b = sum_b / float(ru_b) if ru_b else 0.0
    fad_b = sum_b / float(fg_b) if fg_b else 0.0

    freq = np.bincount(np.asarray(output, dtype=np.uint8).ravel(),
                       minlength=256)
    change = {
        "high_decrease": int(freq[0:80].sum()),
        "medium_decrease": int(freq[80:90].sum()),
        "low_decrease": int(freq[90:99].sum()),
        "insignificant": int(freq[99:102].sum()),
        "low_increase": int(freq[102:111].sum()),
        "medium_increase": int(freq[111:121].sum()),
        "high_increase": int(freq[121:201].sum()),
        "fg_gain": int(freq[250]), "fg_loss": int(freq[251]),
        "bg_stable": int(freq[252]), "special": int(freq[253]),
        "missing": int(freq[254])}
    return {
        "frequency": [int(v) for v in freq[:256]],
        "fg_ab": fg_ab, "ua_ab": ua_ab, "fg_a": fg_a, "fg_b": fg_b,
        "bg_a": bg_a, "bg_b": bg_b, "bg3_a": bg3_a, "bg3_b": bg3_b,
        "bg4_a": bg4_a, "bg4_b": bg4_b, "miss_a": miss_a, "miss_b": miss_b,
        "class_a": class_a, "class_b": class_b,
        "diagonal": diagonal, "increase": increase, "decrease": decrease,
        "fad_a": fad_a, "fad_b": fad_b, "avcon_a": avcon_a,
        "avcon_b": avcon_b, "change": change,
        "land_matrix": land.tolist(), "class_matrix": classes.tolist()}


def write_csv(path, stats):
    fg = stats["fg_ab"]
    handle = open(path, "w")
    try:
        handle.write("pixel_value,Delta_FAD,pixel_count,foreground_proportion\n")
        for value in range(201):
            count = stats["frequency"][value]
            pct = count / float(fg) * 100.0 if fg else 0.0
            handle.write("%d,%d,%d,%.6f\n"
                         % (value, 100 - value, count, pct))
    finally:
        handle.close()


def write_report(path, stats, path_a, path_b, path_out):
    lines = [
        "FAD CHANGE - Foreground Area Density change",
        "===========================================",
        "",
        "Input A         : " + os.path.basename(path_a),
        "Input B         : " + os.path.basename(path_b),
        "Output          : " + os.path.basename(path_out),
        "",
        "Input pixels                         A          B",
        "Foreground                %12d %10d" % (stats["fg_a"], stats["fg_b"]),
        "Background                %12d %10d" % (stats["bg_a"], stats["bg_b"]),
        "Missing                   %12d %10d" % (stats["miss_a"], stats["miss_b"]),
        "Special background 3      %12d %10d" % (stats["bg3_a"], stats["bg3_b"]),
        "Special background 4      %12d %10d" % (stats["bg4_a"], stats["bg4_b"]),
        "",
        "Classes                              A          B",
    ]
    labels = ("Rare", "Patchy", "Transitional", "Dominant", "Interior")
    for i, label in enumerate(labels):
        lines.append("%-22s %12d %10d"
                     % (label, stats["class_a"][i], stats["class_b"][i]))
    lines += [
        "",
        "Class matrix: unchanged %d, increase %d, decrease %d"
        % (stats["diagonal"], stats["increase"], stats["decrease"]),
        "FAD_av   A %.6f   B %.6f   change %+.6f"
        % (stats["fad_a"], stats["fad_b"], stats["fad_b"] - stats["fad_a"]),
        "AVcon    A %.6f   B %.6f   change %+.6f"
        % (stats["avcon_a"], stats["avcon_b"],
           stats["avcon_b"] - stats["avcon_a"]),
        "",
        "Change tiers (pixels)",
        "High decrease      %d" % stats["change"]["high_decrease"],
        "Medium decrease    %d" % stats["change"]["medium_decrease"],
        "Low decrease       %d" % stats["change"]["low_decrease"],
        "Insignificant      %d" % stats["change"]["insignificant"],
        "Low increase       %d" % stats["change"]["low_increase"],
        "Medium increase    %d" % stats["change"]["medium_increase"],
        "High increase      %d" % stats["change"]["high_increase"],
        "Foreground gain    %d" % stats["change"]["fg_gain"],
        "Foreground loss    %d" % stats["change"]["fg_loss"],
        "Stable background  %d" % stats["change"]["bg_stable"],
        "Missing            %d" % stats["change"]["missing"],
        "",
        "Land change matrix (rows A, columns B)",
    ]
    for row in stats["land_matrix"]:
        lines.append("  " + " ".join("%10d" % value for value in row))
    lines += ["", "Class change matrix (rows A, columns B)"]
    for row in stats["class_matrix"]:
        lines.append("  " + " ".join("%10d" % value for value in row))
    handle = open(path, "w")
    try:
        handle.write("\n".join(lines) + "\n")
    finally:
        handle.close()


def write_histogram(path, stats, palette):
    fg = stats["fg_ab"]
    proportions = [stats["frequency"][v] / float(fg) * 100.0 if fg else 0.0
                   for v in range(201)]
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        colors = [(palette.get(v, (255, 255, 255, 255))[0] / 255.0,
                   palette.get(v, (255, 255, 255, 255))[1] / 255.0,
                   palette.get(v, (255, 255, 255, 255))[2] / 255.0)
                  for v in range(201)]
        fig, axes = plt.subplots(figsize=(9, 5.2), dpi=100)
        axes.bar(range(201), proportions, color=colors, width=1.0,
                 edgecolor="none")
        axes.set_xlabel("FAD change (100 = unchanged)")
        axes.set_ylabel("Frequency [%]")
        axes.set_title("Connectivity change histogram")
        axes.set_xlim(-1, 201)
        fig.tight_layout()
        fig.savefig(path, facecolor="white")
        plt.close(fig)
        return
    except Exception:
        pass
    _write_bars_png(path, proportions, palette)


def _row_bytes(row):
    if sys.version_info[0] >= 3:
        return bytes(row)
    return "".join(chr(value) for value in row)


def _png_chunk(kind, data):
    block = struct.pack(">I", len(data)) + kind + data
    return block + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)


def _write_bars_png(path, proportions, palette, width=900, height=520):
    pixels = [bytearray([255] * (width * 3)) for _ in range(height)]
    left, right, top, bottom = 80, width - 30, 40, height - 50
    plot_height = bottom - top
    plot_width = right - left
    maximum = max(proportions) if proportions else 0.0
    if maximum <= 0:
        maximum = 1.0
    bar_width = plot_width / 201.0

    def put(x, y, rgb):
        if 0 <= x < width and 0 <= y < height:
            row = pixels[y]
            row[3 * x] = rgb[0]
            row[3 * x + 1] = rgb[1]
            row[3 * x + 2] = rgb[2]

    for x in range(left, right + 1):
        put(x, bottom, (60, 60, 60))
    for y in range(top, bottom + 1):
        put(left, y, (60, 60, 60))
    for value in range(201):
        bar_height = int(round(proportions[value] / maximum * plot_height))
        color = palette.get(value, (255, 255, 255, 255))
        x0 = int(left + value * bar_width)
        x1 = int(left + (value + 1) * bar_width) - 1
        if x1 < x0:
            x1 = x0
        for y in range(bottom - bar_height, bottom):
            for x in range(x0, x1 + 1):
                put(x, y, color)
    raw = b""
    for row in pixels:
        raw += b"\x00" + _row_bytes(row)
    png = b"\x89PNG\r\n\x1a\n"
    png += _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2,
                                           0, 0, 0))
    png += _png_chunk(b"IDAT", zlib.compress(raw, 9))
    png += _png_chunk(b"IEND", b"")
    handle = open(path, "wb")
    try:
        handle.write(png)
    finally:
        handle.close()
