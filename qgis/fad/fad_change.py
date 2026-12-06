# -*- coding: utf-8 -*-
"""Native FAD Change computation for two FAD status rasters."""

import os
import re

import numpy as np
from osgeo import gdal

from .fad_io import color_table

PALETTE_FILE = os.path.join(
    os.path.dirname(__file__), "frag_change_colormap.txt")
TAG_RE = re.compile(r"GTB_FOS\s*,\s*<([^>]+)>")


def read_palette(path=PALETTE_FILE):
    palette = {}
    with open(path, "r") as handle:
        for line in handle:
            parts = line.split()
            if len(parts) >= 4:
                palette[int(parts[0])] = (
                    int(parts[1]), int(parts[2]), int(parts[3]), 255)
    return palette


def parse_fos_tag(tag, path=None):
    tag = tag or ""
    match = TAG_RE.search(tag)
    if match:
        parts = [part.strip() for part in match.group(1).split(",")]
        if len(parts) < 6:
            return None
        return {
            "format": "pyguidos",
            "tiftype": parts[0],
            "for_thres": parts[1],
            "connect": parts[2],
            "method": parts[3],
            "pxlsize": parts[4],
            "wsize": parts[5],
        }
    if tag.strip().startswith("GTB_FOS"):
        window = None
        if path:
            stem = os.path.splitext(os.path.basename(path))[0]
            found = re.search(r"fad[^/]*_(\d+)$", stem, re.IGNORECASE)
            if found:
                window = found.group(1)
        return {"format": "gtb", "wsize": window}
    return None


def read_change_input(path):
    dataset = gdal.Open(path, gdal.GA_ReadOnly)
    if dataset is None:
        raise ValueError("The image could not be opened:\n" + path)
    band = dataset.GetRasterBand(1)
    if dataset.RasterCount != 1 or gdal.GetDataTypeName(band.DataType) != "Byte":
        raise ValueError(
            "FAD Change requires single-band 8-bit FAD status rasters.")
    data = band.ReadAsArray()
    if data is None:
        raise ValueError("The pixel values could not be read.")
    tag = dataset.GetMetadataItem("TIFFTAG_IMAGEDESCRIPTION") or ""
    params = parse_fos_tag(tag, path)
    if params is None:
        raise ValueError(
            "The input is not a FAD status output. Both inputs must be "
            "produced by the FAD status tool (GTB_FOS tag).")
    transform = dataset.GetGeoTransform()
    has_transform = (transform is not None
                     and tuple(transform) != (0.0, 1.0, 0.0, 0.0, 0.0, 1.0))
    return {
        "path": path,
        "data": data,
        "tag": tag,
        "params": params,
        "projection": dataset.GetProjection(),
        "geotransform": transform if has_transform else None,
        "gcps": dataset.GetGCPs(),
        "gcp_projection": dataset.GetGCPProjection(),
        "width": dataset.RasterXSize,
        "height": dataset.RasterYSize,
    }


def _same_transform(a, b):
    if a is None or b is None:
        return a is None and b is None
    return np.allclose(a, b, rtol=0.0, atol=0.0)


def validate_change_pair(a, b):
    if (a["params"].get("format") == "pyguidos"
            and b["params"].get("format") == "pyguidos"):
        for key in ("tiftype", "connect", "method", "for_thres", "pxlsize",
                    "wsize"):
            if a["params"].get(key) != b["params"].get(key):
                raise ValueError(
                    "The two FAD status rasters have different parameters "
                    "(%s: %s vs %s). They must be produced with the same "
                    "window and settings." % (key, a["params"].get(key),
                                              b["params"].get(key)))
    else:
        wa = a["params"].get("wsize")
        wb = b["params"].get("wsize")
        if wa and wb and wa != wb:
            raise ValueError(
                "The two FAD status rasters use different window sizes "
                "(%s vs %s)." % (wa, wb))
    if (a["width"], a["height"]) != (b["width"], b["height"]):
        raise ValueError("The two rasters have different dimensions.")
    if a["projection"] != b["projection"]:
        raise ValueError("The two rasters have different coordinate systems.")
    if not _same_transform(a["geotransform"], b["geotransform"]):
        raise ValueError("The two rasters have different extents.")


def compute_change(a, b):
    a = np.asarray(a, dtype=np.uint8)
    b = np.asarray(b, dtype=np.uint8)
    out = np.full(a.shape, 102, dtype=np.uint8)

    both_bg = (a == 101) & (b == 101)
    gain = (a == 101) & (b <= 100)
    loss = (a <= 101) & (b == 101)
    both_fg = (a <= 100) & (b <= 100)
    missing = (a == 102) | (b == 102)
    special = np.isin(a, (105, 106)) | np.isin(b, (105, 106))

    out[gain] = 250
    out[loss] = 251
    out[both_fg] = (100 + a[both_fg].astype(np.int16)
                    - b[both_fg].astype(np.int16)).astype(np.uint8)
    out[missing] = 254
    out[special] = 253
    # Both-background is the first pyGuidos branch and must win over the
    # foreground-loss branch, which also matches a=101,b=101.
    out[both_bg] = 252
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
    fg_a = int(totals_a[0])
    fg_b = int(totals_b[0])
    bg_a = int(matrix[101, :].sum())
    bg3_a = int(matrix[105, :].sum())
    bg4_a = int(matrix[106, :].sum())
    miss_a = int(totals_a[2])
    bg_b = int(matrix[:, 101].sum())
    bg3_b = int(matrix[:, 105].sum())
    bg4_b = int(matrix[:, 106].sum())
    miss_b = int(totals_b[2])

    class_a = classes.sum(axis=1)
    class_b = classes.sum(axis=0)
    rare_a, patchy_a, trans_a, domin_a, inter_a = [
        int(v) for v in class_a[1:6]]
    rare_b, patchy_b, trans_b, domin_b, inter_b = [
        int(v) for v in class_b[1:6]]
    diagonal = int(np.diag(classes)[1:6].sum())
    increase = int(classes[np.triu_indices(6, k=1)].sum())
    decrease = int(classes[np.tril_indices(6, k=-1)].sum())

    row_totals = matrix.sum(axis=1)
    col_totals = matrix.sum(axis=0)
    sum_a = int((np.arange(101) * row_totals[0:101]).sum())
    sum_b = int((np.arange(101) * col_totals[0:101]).sum())
    ru_a = fg_a + int(totals_a[1])
    ru_b = fg_b + int(totals_b[1])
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
        "fg_gain": int(freq[250]),
        "fg_loss": int(freq[251]),
        "bg_stable": int(freq[252]),
        "special": int(freq[253]),
        "missing": int(freq[254]),
    }

    return {
        "frequency": [int(v) for v in freq[:256]],
        "fg_ab": fg_ab,
        "ua_ab": ua_ab,
        "fg_a": fg_a, "fg_b": fg_b,
        "bg_a": bg_a, "bg_b": bg_b,
        "bg3_a": bg3_a, "bg3_b": bg3_b,
        "bg4_a": bg4_a, "bg4_b": bg4_b,
        "miss_a": miss_a, "miss_b": miss_b,
        "class_a": {"rare": rare_a, "patchy": patchy_a,
                    "transitional": trans_a, "dominant": domin_a,
                    "interior": inter_a},
        "class_b": {"rare": rare_b, "patchy": patchy_b,
                    "transitional": trans_b, "dominant": domin_b,
                    "interior": inter_b},
        "diagonal": diagonal, "increase": increase, "decrease": decrease,
        "fad_a": fad_a, "fad_b": fad_b,
        "avcon_a": avcon_a, "avcon_b": avcon_b,
        "change": change,
        "land_matrix": land.tolist(),
        "class_matrix": classes.tolist(),
    }


def write_change_output(path, data, info, palette, version):
    driver = gdal.GetDriverByName("GTiff")
    dataset = driver.Create(
        path, info["width"], info["height"], 1, gdal.GDT_Byte,
        options=["COMPRESS=LZW", "PREDICTOR=2", "TILED=YES",
                 "BLOCKXSIZE=256", "BLOCKYSIZE=256"])
    if dataset is None:
        raise RuntimeError("The change result could not be created.")
    band = dataset.GetRasterBand(1)
    band.SetColorTable(color_table(palette))
    band.SetColorInterpretation(gdal.GCI_PaletteIndex)
    band.WriteArray(data)
    if info["projection"]:
        dataset.SetProjection(info["projection"])
    if info["gcps"]:
        dataset.SetGCPs(info["gcps"], info["gcp_projection"])
    elif info["geotransform"] is not None:
        dataset.SetGeoTransform(info["geotransform"])
    tag = info["tag"].replace("GTB_FOS", "GTB_FOSCHANGE", 1)
    dataset.SetMetadataItem("TIFFTAG_IMAGEDESCRIPTION", tag)
    dataset.SetMetadataItem("TIFFTAG_SOFTWARE", "FAD-plugins " + version)
    dataset.FlushCache()
    dataset = None


def write_change_csv(path, stats):
    fg_ab = stats["fg_ab"]
    with open(path, "w", newline="") as handle:
        handle.write(
            "pixel_value,Delta_FAD,pixel_count,foreground_proportion\n")
        for value in range(201):
            count = stats["frequency"][value]
            pct = count / float(fg_ab) * 100.0 if fg_ab else 0.0
            handle.write("%d,%d,%d,%.6f\n"
                         % (value, 100 - value, count, pct))


def write_change_report(path, stats, path_a, path_b, path_out):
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
    for key in ("rare", "patchy", "transitional", "dominant", "interior"):
        lines.append("%-22s %12d %10d"
                     % (key.capitalize(), stats["class_a"][key],
                        stats["class_b"][key]))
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
    with open(path, "w") as handle:
        handle.write("\n".join(lines) + "\n")
