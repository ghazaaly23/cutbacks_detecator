# Cutbacks Detector — QGIS Plugin

Inspect line **and polygon** vertices for two kinds of defect that ordinary
topology checks don't surface:

- **Long segments (gaps)** — a segment between two consecutive vertices that is
  longer than a distance threshold: the jumps/breaks that hide at full extent.
- **Sharp angles (kinks)** — a vertex where the line changes direction, from a
  gentle bend in a should-be-straight line to a spiky hairpin: the breaks that
  often sit *between two short segments*, so a distance check can't catch them.

For **polygon** features both checks run along every ring — the outer boundary
and any inner holes — including the corner that closes each ring. Results come
back as a styled point layer (a point at each offending segment's midpoint, or
on the kink vertex itself), plus optional CSV and GeoJSON reports.

---

## Features

- Two modes: **gaps** (oversized segments) and **kinks** (sharp-angle vertices).
- Works on any line **or polygon** layer (single- or multi-part; polygon rings,
  outer and inner, are all checked; curved geometries are segmentised
  automatically).
- **CRS-aware measurement** via `QgsDistanceArea` (ellipsoidal metres for both
  projected and geographic CRSs), or raw **map units** for local grids.
- Gap threshold in metres, km, cm, mm, feet, yards, miles, nautical miles,
  degrees, or the layer's own map units.
- Kink threshold in **degrees of turn**: a vertex is flagged when the line
  changes direction by at least that much (larger = sharper). Try 3–5° to catch
  gentle kinks in a should-be-straight line; raise it to keep only sharp ones.
- Severity classes, colour-coded on the canvas and labelled — gaps by how many
  times they exceed the threshold (`Low` 1–2×, `Medium` 2–5×, `High` 5–10×,
  `Critical` >10×); kinks by how far the line turns (`Medium` ≥20°, `High` ≥45°,
  `Critical` ≥90°, `Low` below 20°).
- Background `QgsTask` execution: progress bar, responsive UI, working **Cancel**.
- **Fix cutbacks** — after a kinks run, one click straightens the flagged
  vertices (removes them) on the source layer, through an **undoable** edit
  session (Ctrl+Z to undo, Ctrl+S to save).
- Restrict to **selected features**, choose an **id field**, and cap the result
  count for noisy data.
- CSV report and GeoJSON output for downstream processing.

---

## Installation

### Option A — Install from ZIP

1. In QGIS: **Plugins ▸ Manage and Install Plugins ▸ Install from ZIP**.
2. Select `cutbacks_detector.zip`.
3. Enable **Cutbacks Detector** if it isn't already.

### Option B — Manual copy

Copy the `cutbacks_detector` folder into your QGIS plugins directory:

- **Windows:**
  `C:\Users\<you>\AppData\Roaming\QGIS\QGIS3\profiles\default\python\plugins\cutbacks_detector\`
- **Linux:**
  `~/.local/share/QGIS/QGIS3/profiles/default/python/plugins/cutbacks_detector/`
- **macOS:**
  `~/Library/Application Support/QGIS/QGIS3/profiles/default/python/plugins/cutbacks_detector/`

Then restart QGIS (or use **Plugin Reloader**) and enable the plugin.

Requires **QGIS 3.16+**. No external Python packages — only the bundled QGIS API
and Qt are used.

---

## Usage

1. Click the **Cutbacks Detector** toolbar icon (or **Vector ▸ Cutbacks Detector**).
2. Pick a **line or polygon layer**. For polygons, each ring becomes a
   `part_index`, so you can tell which boundary a result sits on.
3. Choose **Detect**:
   - **Long segments (gaps)** — set the **threshold** and **unit**
     (*Auto (metres)* for real-world distance on any CRS, or *Map units (raw)*
     for the layer's own coordinate units).
   - **Sharp angles (kinks)** — set the **min turn angle** in degrees. A vertex
     is flagged when the line changes direction by at least that much. Start
     around `5°`; lower it for very gentle kinks, raise it for only sharp ones.
     Real corners (e.g. 90°) also count as turns, so on data with genuine
     corners (most polygons) expect those to be flagged too — kink mode is most
     useful on lines that are *meant* to be straight.
4. Choose outputs: canvas layer, CSV and/or GeoJSON.
5. **Run.** Watch the progress bar; cancel any time.

Output attribute tables:

- **Gaps:** `gap_id, source_id, part_index, vertex_index, gap_distance,
  gap_unit, severity, azimuth, prev_x, prev_y, next_x, next_y` (point at the
  segment midpoint).
- **Kinks:** `kink_id, source_id, part_index, vertex_index, angle, deflection,
  severity, prev_x, prev_y, next_x, next_y` (point on the kink vertex;
  `deflection` is the turn angle in degrees — the labelled value — and `angle`
  is the interior angle, `180 − deflection`).

### Try it with the sample data

**Gaps (lines) —** load `sample_data/sample_lines.geojson` (EPSG:32636), set
**Detect = Long segments**, threshold `1` metre, unit *Auto (metres)*, and run.
You should get gaps on `one_gap_30m` (1), `two_gaps` (2) and
`multipart_with_gap` (1); `clean_line`, `sharp_kink` and `gentle_kink` produce
none.

**Gaps (polygons) —** load `sample_data/sample_polygons.geojson`, same settings.
One gap on `parcel_one_gap` (outer ring) and one on `parcel_with_hole_gap` (its
inner hole, `part_index = 1`); `clean_parcel` produces none.

**Kinks —** with `sample_lines.geojson` loaded, switch **Detect = Sharp angles**,
min turn angle `5°`, and run. Two vertices are flagged: `sharp_kink` (a ~174°
hairpin, `Critical`) and `gentle_kink` (a ~10° bend, `Low`). Neither has a gap
at the 1 m threshold — their segments are all under a metre — which is exactly
the case kink mode exists for. The `gentle_kink` is the subtle "slight bend on a
straight line" case; lower the angle toward `3°` to catch even softer ones.

### Fixing cutbacks

After a **Sharp angles (kinks)** run finds something, the **Fix cutbacks…**
button lights up. Pressing it opens a small picker where you **choose which
severities to straighten** — each shown with its count (e.g. `Critical (3)`,
`Low (8)`) — so you can fix only some classes and leave the rest. It then
removes the chosen vertices so those lines run straight again.

- You pick severities per fix: tick only `Low`, or `High` + `Critical`, etc.
  Untick a class to leave those cutbacks alone.
- Edits are applied to the **source layer** through an **undoable edit session**.
  Nothing is saved automatically: review the result, then **Ctrl+S** to keep it
  or **Ctrl+Z** to undo. (The layer is left in edit mode.)
- It removes exactly the chosen vertices in one predictable pass. To fix other
  severities afterwards, **Run** again (the geometry has changed, so indices are
  recomputed) and **Fix** the rest.
- A very tight zig‑zag (several sharp vertices in a row) can leave a new angle
  after a vertex is removed; just Run and Fix again to take the next pass.
- **Shared boundaries:** removing a vertex from one feature only can leave a
  sliver against its neighbour. On cadastral data, check adjacent features after
  fixing (or fix both sides).

Try it: run kinks on `sample_lines.geojson` at `5°`, press **Fix cutbacks**,
tick `Low` only, confirm — `gentle_kink` is straightened while the `Critical`
`sharp_kink` is left untouched.

---

## Project layout

```
cutbacks_detector/
├── __init__.py            # classFactory
├── cutbacks_detector.py        # plugin class, orchestration
├── cutbacks_detector_dialog.py # UI (built in code)
├── processor.py           # QgsTask + CRS-aware measurement
├── core.py                # pure-Python detection math (no QGIS deps)
├── result_builder.py      # output layer + styling/labels
├── exporter.py            # CSV / GeoJSON writers
├── metadata.txt
├── icon.svg
├── sample_data/
│   ├── sample_lines.geojson
│   └── sample_polygons.geojson
└── test/test_core.py      # unit tests for core.py
```

`core.py` has no QGIS imports, so the detection logic is unit-tested with a
plain interpreter:

```bash
cd cutbacks_detector
python -m unittest test.test_core
```

---

## Notes

- `gap_distance` is reported in the unit you selected. With *Auto (metres)* /
  any metric or imperial unit the measurement is **ellipsoidal**; with *Map
  units (raw)* it is **planar** in the layer's coordinate units.
- The gap point is placed at the **midpoint** of the offending segment; the
  original segment endpoints are kept in the `prev_*` / `next_*` attributes.
- GeoJSON is written through `QgsVectorFileWriter`, so it carries the layer CRS
  and round-trips cleanly back into QGIS.
- Before publishing to the QGIS Plugin Repository, update the `email`,
  `repository`, `tracker` and `homepage` fields in `metadata.txt`.

## License

GPL-2.0-or-later (see `LICENSE`).
