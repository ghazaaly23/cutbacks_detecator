# -*- coding: utf-8 -*-
"""
Unit tests for ``core`` (the pure-Python detection logic).

These tests do **not** require QGIS and can be run with a plain interpreter:

    python -m unittest discover -s cutbacks_detector/test
    # or, from inside the plugin folder:
    python -m unittest test.test_core
"""

import math
import os
import sys
import unittest

# Make the plugin package importable when the test is run directly.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core  # noqa: E402  (path adjusted above)


def euclidean(x1, y1, x2, y2):
    """Planar distance helper used as the ``measure`` callable in tests."""
    return math.hypot(x2 - x1, y2 - y1)


class TestSeverity(unittest.TestCase):
    def test_bands(self):
        self.assertEqual(core.classify_severity(1.5), core.SEVERITY_LOW)
        self.assertEqual(core.classify_severity(2.0), core.SEVERITY_MEDIUM)
        self.assertEqual(core.classify_severity(4.9), core.SEVERITY_MEDIUM)
        self.assertEqual(core.classify_severity(5.0), core.SEVERITY_HIGH)
        self.assertEqual(core.classify_severity(9.9), core.SEVERITY_HIGH)
        self.assertEqual(core.classify_severity(10.0), core.SEVERITY_CRITICAL)
        self.assertEqual(core.classify_severity(50.0), core.SEVERITY_CRITICAL)


class TestAzimuth(unittest.TestCase):
    def test_cardinal_directions(self):
        self.assertAlmostEqual(core.azimuth(0, 0, 0, 1), 0.0)      # North
        self.assertAlmostEqual(core.azimuth(0, 0, 1, 0), 90.0)     # East
        self.assertAlmostEqual(core.azimuth(0, 0, 0, -1), 180.0)   # South
        self.assertAlmostEqual(core.azimuth(0, 0, -1, 0), 270.0)   # West

    def test_zero_length(self):
        self.assertEqual(core.azimuth(5, 5, 5, 5), 0.0)


class TestDetectGaps(unittest.TestCase):
    def test_clean_line_has_no_gaps(self):
        part = [(0, 0), (0.5, 0), (1.0, 0), (1.5, 0)]
        gaps = core.detect_gaps_in_parts([part], threshold=1.0,
                                         measure=euclidean, source_id=1)
        self.assertEqual(gaps, [])

    def test_single_large_segment_is_flagged(self):
        # 30-unit segment vs threshold 1 -> ratio 30 -> Critical.
        part = [(0, 0), (0.5, 0), (30.5, 0)]
        gaps = core.detect_gaps_in_parts([part], threshold=1.0,
                                         measure=euclidean, source_id=7)
        self.assertEqual(len(gaps), 1)
        gap = gaps[0]
        self.assertEqual(gap["source_id"], 7)
        self.assertEqual(gap["vertex_index"], 1)
        self.assertEqual(gap["part_index"], 0)
        self.assertAlmostEqual(gap["gap_distance"], 30.0)
        self.assertEqual(gap["severity"], core.SEVERITY_CRITICAL)
        self.assertAlmostEqual(gap["mid_x"], 15.5)
        self.assertAlmostEqual(gap["mid_y"], 0.0)
        self.assertAlmostEqual(gap["azimuth"], 90.0)  # eastward

    def test_multipart_offsets_part_index(self):
        part_a = [(0, 0), (0.2, 0)]            # no gap
        part_b = [(0, 0), (3.0, 0)]            # gap, ratio 3 -> Medium
        gaps = core.detect_gaps_in_parts([part_a, part_b], threshold=1.0,
                                         measure=euclidean)
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["part_index"], 1)
        self.assertEqual(gaps[0]["severity"], core.SEVERITY_MEDIUM)

    def test_part_offset(self):
        gaps = core.detect_gaps_in_parts([[(0, 0), (3.0, 0)]], threshold=1.0,
                                         measure=euclidean, part_offset=10)
        self.assertEqual(gaps[0]["part_index"], 10)

    def test_short_or_empty_parts_ignored(self):
        gaps = core.detect_gaps_in_parts([[], [(0, 0)]], threshold=1.0,
                                         measure=euclidean)
        self.assertEqual(gaps, [])

    def test_invalid_threshold_raises(self):
        with self.assertRaises(ValueError):
            core.detect_gaps_in_parts([[(0, 0), (5, 0)]], threshold=0,
                                      measure=euclidean)
        with self.assertRaises(ValueError):
            core.detect_gaps_in_parts([[(0, 0), (5, 0)]], threshold=None,
                                      measure=euclidean)

    def test_measure_returning_none_skips_segment(self):
        gaps = core.detect_gaps_in_parts([[(0, 0), (99, 0)]], threshold=1.0,
                                         measure=lambda *a: None)
        self.assertEqual(gaps, [])


class TestInteriorAngle(unittest.TestCase):
    def test_known_angles(self):
        self.assertAlmostEqual(core.interior_angle(0, 0, 1, 0, 2, 0), 180.0)
        self.assertAlmostEqual(core.interior_angle(0, 0, 1, 0, 1, 1), 90.0)

    def test_zero_length_arm_returns_none(self):
        self.assertIsNone(core.interior_angle(1, 1, 1, 1, 2, 2))


class TestDetectKinks(unittest.TestCase):
    def test_straight_line_has_no_kinks(self):
        part = [(0, 0), (1, 0), (2, 0), (3, 0)]
        self.assertEqual(
            core.detect_kinks_in_parts([part], min_deflection=5), [])

    def test_sharp_spike_is_flagged(self):
        # Vertex 2 is a near-doubling-back spike: ~1 deg interior angle, so a
        # ~179 deg turn. The two base corners also turn ~90 deg, so with a
        # 45 deg threshold all three are flagged and the tip is the sharpest.
        part = [(0, 0), (5, 0), (5.05, 5), (5.1, 0), (10, 0)]
        kinks = core.detect_kinks_in_parts([part], min_deflection=45,
                                           source_id="L1")
        self.assertEqual(len(kinks), 3)
        sharpest = max(kinks, key=lambda k: k["deflection"])
        self.assertEqual(sharpest["source_id"], "L1")
        self.assertEqual(sharpest["vertex_index"], 2)
        self.assertGreater(sharpest["deflection"], 170.0)
        self.assertAlmostEqual(sharpest["deflection"], 180.0 - sharpest["angle"])
        self.assertEqual(sharpest["severity"], core.SEVERITY_CRITICAL)
        self.assertAlmostEqual(sharpest["x"], 5.05)
        self.assertAlmostEqual(sharpest["y"], 5.0)

    def test_gentle_kink_caught_only_below_its_turn(self):
        # A line that runs east then bends up by ~10 deg at vertex 1.
        part = [(0, 0), (10, 0), (20, 1.7632698)]
        # ~10 deg turn -> flagged when the threshold is <= 10, ignored above.
        caught = core.detect_kinks_in_parts([part], min_deflection=5)
        self.assertEqual(len(caught), 1)
        self.assertAlmostEqual(caught[0]["deflection"], 10.0, places=1)
        self.assertEqual(caught[0]["severity"], core.SEVERITY_LOW)
        self.assertEqual(
            core.detect_kinks_in_parts([part], min_deflection=20), [])

    def test_normal_corner_threshold_behaviour(self):
        part = [(0, 0), (1, 0), (1, 1)]   # single 90 deg corner -> 90 deg turn
        caught = core.detect_kinks_in_parts([part], min_deflection=45)
        self.assertEqual(len(caught), 1)
        self.assertAlmostEqual(caught[0]["deflection"], 90.0)
        self.assertEqual(caught[0]["severity"], core.SEVERITY_CRITICAL)
        self.assertEqual(
            core.detect_kinks_in_parts([part], min_deflection=120), [])

    def test_closed_ring_evaluates_junction_corner(self):
        # All four square corners are 90 deg turns; a 45 deg threshold flags
        # every one, including the start/end junction -> proves ring wraparound.
        ring = [(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]
        kinks = core.detect_kinks_in_parts([ring], min_deflection=45)
        self.assertEqual(len(kinks), 4)
        self.assertEqual({k["vertex_index"] for k in kinks}, {0, 1, 2, 3})

    def test_invalid_min_deflection_raises(self):
        for bad in (0, -5, 180, 200, None):
            with self.assertRaises(ValueError):
                core.detect_kinks_in_parts(
                    [[(0, 0), (1, 0), (2, 1)]], bad)


class TestSummarizeKinks(unittest.TestCase):
    def test_empty(self):
        stats = core.summarize_kinks([])
        self.assertEqual(stats["count"], 0)
        self.assertEqual(sum(stats["by_severity"].values()), 0)

    def test_aggregate(self):
        kinks = [
            {"deflection": 170.0, "severity": core.SEVERITY_CRITICAL},
            {"deflection": 50.0, "severity": core.SEVERITY_HIGH},
            {"deflection": 20.0, "severity": core.SEVERITY_MEDIUM},
        ]
        stats = core.summarize_kinks(kinks)
        self.assertEqual(stats["count"], 3)
        self.assertAlmostEqual(stats["min"], 20.0)
        self.assertAlmostEqual(stats["max"], 170.0)   # sharpest turn
        self.assertAlmostEqual(stats["mean"], 80.0)
        self.assertEqual(stats["by_severity"][core.SEVERITY_CRITICAL], 1)


class TestStraightenPart(unittest.TestCase):
    def test_no_indices_returns_copy(self):
        part = [(0, 0), (1, 0), (2, 0)]
        out = core.straighten_part(part, set())
        self.assertEqual(out, part)
        self.assertIsNot(out, part)

    def test_removes_open_line_vertex(self):
        # Vertex 1 is a kink; removing it leaves a straight 2-point line.
        part = [(0, 0), (1, 0.5), (2, 0)]
        self.assertEqual(core.straighten_part(part, {1}), [(0, 0), (2, 0)])

    def test_removes_ring_vertex_and_recloses(self):
        # Closed square + a kink vertex (index 4); removing it keeps a valid,
        # still-closed ring of the four corners.
        ring = [(0, 0), (1, 0), (1.4, 0.5), (1, 1), (0, 1), (0, 0)]
        out = core.straighten_part(ring, {2})
        self.assertEqual(out[0], out[-1])           # still closed
        self.assertNotIn((1.4, 0.5), out)           # kink gone
        self.assertEqual(len(out), 5)               # 4 corners + closing

    def test_collapse_guards(self):
        # Dropping to < 2 line points or < 3 ring points returns None.
        self.assertIsNone(core.straighten_part([(0, 0), (1, 0)], {0}))
        ring = [(0, 0), (1, 0), (1, 1), (0, 0)]     # 3 distinct
        self.assertIsNone(core.straighten_part(ring, {0}))


class TestPolygonRings(unittest.TestCase):
    """Polygon rings reach ``core`` as closed parts (first vertex == last).

    These tests lock in two things the polygon path depends on: a normal
    densified ring raises no false positives, and the segment that closes the
    ring back to its first vertex is walked like any other segment.
    """

    def test_clean_closed_ring_has_no_gaps(self):
        ring = [(0, 0), (0.5, 0), (0.5, 0.5), (0, 0.5), (0, 0)]
        gaps = core.detect_gaps_in_parts([ring], threshold=1.0,
                                         measure=euclidean, source_id=1)
        self.assertEqual(gaps, [])

    def test_closing_segment_is_flagged(self):
        # Densified "C": every forward edge is 0.5; only the closing edge back
        # to the first vertex (1.5 -> 0) is oversized, so exactly one gap and
        # it must sit on that final segment.
        ring = [
            (0, 0), (0, 0.5), (0, 1.0), (0, 1.5), (0, 2.0),
            (0.5, 2.0), (1.0, 2.0), (1.5, 2.0),
            (1.5, 1.5), (1.5, 1.0), (1.5, 0.5), (1.5, 0.0),
            (0, 0),
        ]
        gaps = core.detect_gaps_in_parts([ring], threshold=1.0,
                                         measure=euclidean, source_id=42)
        self.assertEqual(len(gaps), 1)
        gap = gaps[0]
        self.assertEqual(gap["vertex_index"], 11)        # last distinct vertex
        self.assertAlmostEqual(gap["gap_distance"], 1.5)
        self.assertAlmostEqual(gap["mid_x"], 0.75)
        self.assertAlmostEqual(gap["mid_y"], 0.0)


class TestSummarize(unittest.TestCase):
    def test_empty(self):
        stats = core.summarize([])
        self.assertEqual(stats["count"], 0)
        self.assertEqual(stats["max"], 0.0)
        self.assertEqual(sum(stats["by_severity"].values()), 0)

    def test_aggregate(self):
        gaps = [
            {"gap_distance": 2.0, "severity": core.SEVERITY_MEDIUM},
            {"gap_distance": 4.0, "severity": core.SEVERITY_MEDIUM},
            {"gap_distance": 12.0, "severity": core.SEVERITY_CRITICAL},
        ]
        stats = core.summarize(gaps)
        self.assertEqual(stats["count"], 3)
        self.assertAlmostEqual(stats["min"], 2.0)
        self.assertAlmostEqual(stats["max"], 12.0)
        self.assertAlmostEqual(stats["mean"], 6.0)
        self.assertEqual(stats["by_severity"][core.SEVERITY_MEDIUM], 2)
        self.assertEqual(stats["by_severity"][core.SEVERITY_CRITICAL], 1)


if __name__ == "__main__":
    unittest.main()
