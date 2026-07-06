# -*- coding: utf-8 -*-
"""
Background processing for the Cutbacks Detector plugin.

``CutbacksDetectionTask`` is a :class:`QgsTask` that iterates a thread-safe feature
source, measures each segment with a CRS-aware ``QgsDistanceArea`` (or planar
map units), and delegates the actual flagging to :mod:`core`. Running inside a
task keeps the QGIS UI responsive and gives the user a working Cancel button
and progress bar even on very large layers.
"""

import math

from qgis.core import (
    Qgis,
    QgsDistanceArea,
    QgsFeatureRequest,
    QgsGeometry,
    QgsMessageLog,
    QgsPointXY,
    QgsTask,
    QgsWkbTypes,
)

from . import core

LOG_TAG = "Cutbacks Detector"


class CutbacksDetectionParams(object):
    """Plain configuration container passed from the dialog to the task.

    :param threshold: positive number in ``target_unit`` (or map units when
        ``unit_mode == 'map_units'``).
    :param unit_mode: ``'measured'`` (use ``QgsDistanceArea``) or
        ``'map_units'`` (raw planar coordinate distance).
    :param target_unit: a ``QgsUnitTypes.DistanceUnit`` value; only used when
        ``unit_mode == 'measured'``.
    :param source_crs: the source layer CRS (``QgsCoordinateReferenceSystem``).
    :param id_field: name of an attribute used as the source identifier, or
        ``None`` to fall back to the feature id.
    :param selected_ids: list of feature ids to restrict processing to, or
        ``None`` to process every feature.
    :param max_results: hard cap on the number of gaps collected (safety
        valve for pathological data); ``None`` means unlimited.
    :param mode: ``'gaps'`` to flag oversized segments (uses ``threshold`` /
        units), or ``'kinks'`` to flag direction-change vertices (uses
        ``min_deflection``).
    :param min_deflection: turn-angle threshold in degrees for ``'kinks'`` mode;
        vertices that turn by at least this much are flagged (larger = sharper).
    """

    __slots__ = (
        "threshold", "unit_mode", "target_unit", "source_crs",
        "id_field", "selected_ids", "max_results", "mode", "min_deflection",
    )

    def __init__(self, threshold, unit_mode, target_unit, source_crs,
                 id_field=None, selected_ids=None, max_results=None,
                 mode="gaps", min_deflection=5.0):
        self.threshold = threshold
        self.unit_mode = unit_mode
        self.target_unit = target_unit
        self.source_crs = source_crs
        self.id_field = id_field
        self.selected_ids = selected_ids
        self.max_results = max_results
        self.mode = mode
        self.min_deflection = min_deflection


class CutbacksDetectionTask(QgsTask):
    """Detect oversized segments in a line layer on a background thread."""

    def __init__(self, description, feature_source, total_count, params,
                 transform_context, ellipsoid):
        super().__init__(description, QgsTask.CanCancel)
        self._feature_source = feature_source
        self._total = total_count if (total_count and total_count > 0) else 0
        self._params = params
        self._transform_context = transform_context
        self._ellipsoid = ellipsoid

        # Outputs (read on the main thread after completion).
        self.gaps = []
        self.stats = {}
        self.processed = 0
        self.exception = None
        self.truncated = False

    # -- QgsTask interface -------------------------------------------------

    def run(self):
        """Entry point executed on the worker thread."""
        try:
            return self._run()
        except Exception as exc:  # noqa: BLE001 - reported to the user
            self.exception = exc
            QgsMessageLog.logMessage(
                "Gap detection failed: {0}".format(exc), LOG_TAG, Qgis.Critical
            )
            return False

    # -- Measurement helpers ----------------------------------------------

    def _build_distance_area(self):
        """Configure a ``QgsDistanceArea`` for ellipsoidal measurement."""
        dist_area = QgsDistanceArea()
        dist_area.setSourceCrs(self._params.source_crs, self._transform_context)
        ellipsoid = self._ellipsoid
        if not ellipsoid or ellipsoid == "NONE":
            ellipsoid = self._params.source_crs.ellipsoidAcronym() or "WGS84"
        dist_area.setEllipsoid(ellipsoid)
        return dist_area

    def _make_measure(self):
        """Return a ``measure(x1, y1, x2, y2) -> float`` callable."""
        if self._params.unit_mode == "map_units":
            def measure(x1, y1, x2, y2):
                return math.hypot(x2 - x1, y2 - y1)
            return measure

        dist_area = self._build_distance_area()
        target_unit = self._params.target_unit

        def measure(x1, y1, x2, y2):
            raw = dist_area.measureLine(QgsPointXY(x1, y1), QgsPointXY(x2, y2))
            # ``measureLine`` returns metres when an ellipsoid is in use, or
            # map units otherwise; ``convertLengthMeasurement`` normalises it
            # from ``dist_area.lengthUnits()`` to the requested unit.
            return dist_area.convertLengthMeasurement(raw, target_unit)

        return measure

    # -- Geometry extraction ----------------------------------------------

    @staticmethod
    def _extract_parts(geom):
        """Flatten a line or polygon geometry into ``[(x, y), ...]`` parts.

        For line layers each (multi)line part becomes one part. For polygon
        layers every ring -- exterior and interior -- becomes its own part, so
        oversized segments are detected along the whole boundary, including the
        closing segment back to the first vertex.
        """
        if geom is None or geom.isNull() or geom.isEmpty():
            return []

        abstract = geom.constGet()
        if abstract is not None and QgsWkbTypes.isCurvedType(abstract.wkbType()):
            # Densify circular strings / curved polygons into straight segments.
            geom = QgsGeometry(abstract.segmentize())

        rings = []
        if (QgsWkbTypes.geometryType(geom.wkbType())
                == QgsWkbTypes.PolygonGeometry):
            if geom.isMultipart():
                for polygon in geom.asMultiPolygon():
                    rings.extend(polygon)
            else:
                rings.extend(geom.asPolygon())
        else:  # LineGeometry
            if geom.isMultipart():
                rings.extend(geom.asMultiPolyline())
            else:
                single = geom.asPolyline()
                if single:
                    rings.append(single)

        parts = []
        for ring in rings:
            if len(ring) >= 2:
                parts.append([(pt.x(), pt.y()) for pt in ring])
        return parts

    # -- Core loop ---------------------------------------------------------

    def _run(self):
        params = self._params
        kink_mode = (params.mode == "kinks")
        measure = None if kink_mode else self._make_measure()
        threshold = params.threshold
        min_deflection = params.min_deflection
        id_field = params.id_field
        max_results = params.max_results
        noun = "kink" if kink_mode else "gap"

        request = QgsFeatureRequest()
        if params.selected_ids is not None:
            request.setFilterFids(params.selected_ids)

        collected = []
        processed = 0

        for feature in self._feature_source.getFeatures(request):
            if self.isCanceled():
                return False

            processed += 1
            self.processed = processed

            if id_field:
                try:
                    source_id = feature[id_field]
                except (KeyError, IndexError):
                    source_id = feature.id()
            else:
                source_id = feature.id()

            parts = self._extract_parts(feature.geometry())
            if parts:
                if kink_mode:
                    found = core.detect_kinks_in_parts(
                        parts, min_deflection, source_id=source_id
                    )
                else:
                    found = core.detect_gaps_in_parts(
                        parts, threshold, measure, source_id=source_id
                    )
                if found:
                    fid = feature.id()
                    for item in found:
                        item["fid"] = fid
                    collected.extend(found)

            if self._total:
                self.setProgress(min(99.0, processed * 100.0 / self._total))

            if max_results and len(collected) >= max_results:
                self.truncated = True
                QgsMessageLog.logMessage(
                    "Reached the {0}-{1} safety cap; stopping early.".format(
                        max_results, noun
                    ),
                    LOG_TAG,
                    Qgis.Warning,
                )
                break

        if self.isCanceled():
            return False

        if kink_mode:
            # Sharpest first (largest deflection / turn angle).
            collected.sort(key=lambda k: k["deflection"], reverse=True)
            self.stats = core.summarize_kinks(collected)
        else:
            collected.sort(key=lambda gap: gap["gap_distance"], reverse=True)
            self.stats = core.summarize(collected)
        self.gaps = collected
        self.setProgress(100.0)
        return True


def straighten_geometry(geom, remove_map):
    """Rebuild a geometry with flagged kink (cutback) vertices removed.

    Removing each flagged vertex makes the line run straight from its previous
    to its next vertex. Part/vertex numbering matches what detection reported
    (see :func:`core.detect_kinks_in_parts`): for polygons the rings are walked
    outer-then-inner, polygon by polygon, exactly as ``_extract_parts`` does.

    :param geom: the feature's :class:`QgsGeometry`.
    :param remove_map: ``{part_index: set(vertex_index, ...)}``.
    :returns: ``(new_geom, removed_count)``. ``new_geom`` is ``None`` (and the
        caller should change nothing) if the geometry is empty, the type is not
        line/polygon, or no vertex could be removed without collapsing a part.
    """
    if geom is None or geom.isNull() or geom.isEmpty() or not remove_map:
        return None, 0

    abstract = geom.constGet()
    if abstract is not None and QgsWkbTypes.isCurvedType(abstract.wkbType()):
        geom = QgsGeometry(abstract.segmentize())

    gtype = QgsWkbTypes.geometryType(geom.wkbType())
    removed = [0]

    def fix_part(points, part_index):
        indices = remove_map.get(part_index)
        if not indices:
            return [QgsPointXY(p.x(), p.y()) for p in points]
        pts = [(p.x(), p.y()) for p in points]
        kept = core.straighten_part(pts, indices)
        if kept is None:                      # would collapse -> leave as-is
            return [QgsPointXY(p.x(), p.y()) for p in points]
        removed[0] += len(pts) - len(kept)
        return [QgsPointXY(x, y) for x, y in kept]

    if gtype == QgsWkbTypes.LineGeometry:
        if geom.isMultipart():
            new_parts = []
            for i, line in enumerate(geom.asMultiPolyline()):
                fixed = fix_part(line, i)
                if len(fixed) >= 2:
                    new_parts.append(fixed)
            if not new_parts:
                return None, 0
            new_geom = QgsGeometry.fromMultiPolylineXY(new_parts)
        else:
            fixed = fix_part(geom.asPolyline(), 0)
            if len(fixed) < 2:
                return None, 0
            new_geom = QgsGeometry.fromPolylineXY(fixed)

    elif gtype == QgsWkbTypes.PolygonGeometry:
        polys = geom.asMultiPolygon() if geom.isMultipart() else [geom.asPolygon()]
        flat = 0
        new_polys = []
        for poly in polys:
            new_rings = []
            for ring in poly:
                fixed = fix_part(ring, flat)
                flat += 1
                if len(fixed) >= 4:
                    new_rings.append(fixed)
            if new_rings:
                new_polys.append(new_rings)
        if not new_polys:
            return None, 0
        if geom.isMultipart():
            new_geom = QgsGeometry.fromMultiPolygonXY(new_polys)
        else:
            new_geom = QgsGeometry.fromPolygonXY(new_polys[0])
    else:
        return None, 0

    if removed[0] == 0 or new_geom is None or new_geom.isNull() \
            or new_geom.isEmpty():
        return None, 0
    return new_geom, removed[0]
