# FAD Change specification

FAD Change compares two **FAD status rasters** produced by the status tool. The
raw binary input maps are not accepted: both inputs must be GTB `GTB_FOS`
outputs with identical fragmentation parameters and grid geometry.

## Input

* Two FAD status rasters (Time A and Time B) from this plugin or pyGuidos.
* Each must carry the tag
  `GTB_FOS, <Binary,-1,4,FAD_5,<resX>,<W>>, ...`.
* Both must have the same `tiftype`, `connect`, `method`, `wsize`,
  `for_thres`, `pxlsize`, rows, columns, CRS and geotransform.

## Output

`FOS_change.tif`, palette TIFF using `frag_change_colormap.txt`, tag
`GTB_FOSCHANGE` (from input A), value mapping:

| A (T1) | B (T2) | Value |
|---|---|---|
| 101 | 101 | 252 stable background |
| 101 | 0–100 | 250 foreground gain |
| 0–101 | 101 | 251 foreground loss |
| 0–100 | 0–100 | `100 + A - B` (0–200) |
| either 102 | | 254 missing |
| either 105/106 | | 253 special background |
| otherwise | | 102 |

Values above 100 indicate increasing fragmentation; 100 is unchanged.

## Statistics

The change matrix counts all A/B value pairs (0–106). Aggregations:

* land: `[0–100]`, `[101,105,106]`, `[102]`
* classes: `[101,105,106]`, `[0–9]`, `[10–39]`, `[40–59]`, `[60–89]`,
  `[90–100]`

Reported:
* A/B foreground, background, special 3/4 and missing counts;
* A/B rare, patchy, transitional, dominant, interior counts;
* unchanged, increase and decrease counts from the class matrix;
* `FAD_av` and `AVcon` for A and B, absolute and relative changes;
* change tiers: high/medium/low decrease (0–79, 80–89, 90–98),
  insignificant (99–101), low/medium/high increase (102–110, 111–120,
  121–200), foreground gain 250, loss 251, stable background 252,
  missing 254;
* CSV of values 0–200 with `Delta_FAD`, count and foreground proportion;
* histogram PNG of connectivity change.

The pyGuidos reference fixtures are in `shared/fixtures/expected_change/`.
