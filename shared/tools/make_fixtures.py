"""Create the FAD fixture input and pyGuidos-generated expected outputs."""

import json
import os
import shutil
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SHARED = os.path.dirname(HERE)
FIXTURES = os.path.join(SHARED, "fixtures")
EXPECTED = os.path.join(FIXTURES, "expected")
EXPECTED_CHANGE = os.path.join(FIXTURES, "expected_change")
WINDOWS = (3, 9, 25)


def build_input():
    data = np.ones((96, 96), dtype=np.uint8)

    yy, xx = np.mgrid[0:96, 0:96]
    blobs = [
        (30, 30, 15),
        (70, 64, 11),
        (50, 78, 7),
        (16, 70, 6),
    ]
    for cx, cy, radius in blobs:
        data[(xx - cx) ** 2 + (yy - cy) ** 2 <= radius ** 2] = 2

    # corridors between the blobs
    for x0, y0, x1, y1, width in [
        (30, 30, 70, 64, 4),
        (30, 30, 16, 70, 3),
        (70, 64, 50, 78, 3),
    ]:
        steps = 400
        for t in np.linspace(0.0, 1.0, steps):
            x = int(round(x0 + (x1 - x0) * t))
            y = int(round(y0 + (y1 - y0) * t))
            data[max(0, y - width):y + width + 1,
                 max(0, x - width):x + width + 1] = 2

    # holes inside the large blob
    data[86:96, 0:8] = 1
    data[0:6, 86:96] = 0      # missing
    data[88:96, 40:48] = 3    # special background 3
    data[40:48, 88:96] = 4    # special background 4 (missing for FAD)
    data[0:4, 40:44] = 1

    return data


def build_input_b(data_a):
    data = data_a.copy()
    # remove some forest in the north-west
    data[10:25, 10:25] = 1
    # new forest in the north-east
    data[8:26, 58:78] = 2
    # a new block in the south-east
    data[62:80, 58:76] = 2
    # a narrow loss corridor through the central blob
    data[26:34, 20:44] = 1
    return data


def jsonable(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value)
    return value


def write_stats(path, stats):
    with open(path, "w") as handle:
        json.dump(jsonable(stats), handle, indent=2, sort_keys=True)


def main():
    os.makedirs(EXPECTED, exist_ok=True)
    os.makedirs(EXPECTED_CHANGE, exist_ok=True)
    input_path = os.path.join(FIXTURES, "input_fad.tif")
    input_b_path = os.path.join(FIXTURES, "input_fad_b.tif")
    data = build_input()
    Image.fromarray(data, mode="L").save(input_path, compression="tiff_lzw")
    Image.fromarray(build_input_b(data), mode="L").save(
        input_b_path, compression="tiff_lzw")
    print("wrote", input_path, input_b_path)

    try:
        from pyguidos.fragmentation import frag
        from pyguidos.fragmentation_change import frag_change
    except Exception as exc:
        sys.exit("pyGuidos is required to generate the expected outputs: %s"
                 % exc)

    for window in WINDOWS:
        for label, source in (("a", input_path), ("b", input_b_path)):
            stats = frag(source, "FAD", window, outdir=EXPECTED,
                         statists=True, stat_files=False, verb=True)
            prefix = "input_fad" if label == "a" else "input_fad_b"
            produced = os.path.join(
                EXPECTED, "%s_frag_fad_%d.tif" % (prefix, window))
            if not os.path.isfile(produced):
                sys.exit("pyGuidos did not write " + produced)
            write_stats(os.path.join(
                EXPECTED, "stats_%s_w%d.json" % (label, window)), stats)
            print("window", window, label, "->", produced)

    status_a = os.path.join(EXPECTED, "input_fad_frag_fad_9.tif")
    status_b = os.path.join(EXPECTED, "input_fad_b_frag_fad_9.tif")
    change_stats = frag_change(status_a, status_b, outdir=EXPECTED_CHANGE,
                               statists=True, stat_files=False, verb=True)
    write_stats(os.path.join(EXPECTED_CHANGE, "stats_change_w9.json"),
                change_stats)
    print("change fixture written")
    print("done")


if __name__ == "__main__":
    main()
