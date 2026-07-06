# -*- coding: utf-8 -*-
"""
Export helpers for the Cutbacks Detector plugin.

CSV is written directly (full control over columns and ordering); GeoJSON is
written through :class:`QgsVectorFileWriter` so that geometry, CRS and
encoding are handled correctly across QGIS versions.
"""

import csv

from qgis.core import QgsProject, QgsVectorFileWriter

CSV_HEADER = [
    "gap_id", "source_id", "part_index", "vertex_index",
    "gap_distance", "gap_unit", "severity", "azimuth",
    "mid_x", "mid_y", "prev_x", "prev_y", "next_x", "next_y",
]


def write_csv(gaps, path, unit_label):
    """Write the detailed gap report to ``path`` as UTF-8 CSV.

    :returns: the path written.
    :raises OSError: if the file cannot be opened for writing.
    """
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_HEADER)
        for index, gap in enumerate(gaps, start=1):
            writer.writerow([
                index,
                "" if gap["source_id"] is None else gap["source_id"],
                gap["part_index"],
                gap["vertex_index"],
                "{0:.6f}".format(gap["gap_distance"]),
                unit_label,
                gap["severity"],
                "{0:.4f}".format(gap["azimuth"]),
                "{0:.6f}".format(gap["mid_x"]),
                "{0:.6f}".format(gap["mid_y"]),
                "{0:.6f}".format(gap["prev_x"]),
                "{0:.6f}".format(gap["prev_y"]),
                "{0:.6f}".format(gap["next_x"]),
                "{0:.6f}".format(gap["next_y"]),
            ])
    return path


KINK_CSV_HEADER = [
    "kink_id", "source_id", "part_index", "vertex_index",
    "angle_deg", "deflection_deg", "severity",
    "x", "y", "prev_x", "prev_y", "next_x", "next_y",
]


def write_kink_csv(kinks, path):
    """Write the detailed kink (sharp-angle) report to ``path`` as UTF-8 CSV.

    :returns: the path written.
    :raises OSError: if the file cannot be opened for writing.
    """
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(KINK_CSV_HEADER)
        for index, kink in enumerate(kinks, start=1):
            writer.writerow([
                index,
                "" if kink["source_id"] is None else kink["source_id"],
                kink["part_index"],
                kink["vertex_index"],
                "{0:.4f}".format(kink["angle"]),
                "{0:.4f}".format(kink["deflection"]),
                kink["severity"],
                "{0:.6f}".format(kink["x"]),
                "{0:.6f}".format(kink["y"]),
                "{0:.6f}".format(kink["prev_x"]),
                "{0:.6f}".format(kink["prev_y"]),
                "{0:.6f}".format(kink["next_x"]),
                "{0:.6f}".format(kink["next_y"]),
            ])
    return path


def write_geojson(layer, path):
    """Write ``layer`` to ``path`` as GeoJSON.

    :returns: ``(error_code, message)`` where ``error_code`` equals
        ``QgsVectorFileWriter.NoError`` on success.
    """
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GeoJSON"
    options.fileEncoding = "UTF-8"
    transform_context = QgsProject.instance().transformContext()

    # ``writeAsVectorFormatV3`` is the modern API (QGIS >= 3.20); fall back to
    # V2 on 3.16-3.18. Both return a tuple whose first two elements are the
    # error code and message.
    if hasattr(QgsVectorFileWriter, "writeAsVectorFormatV3"):
        result = QgsVectorFileWriter.writeAsVectorFormatV3(
            layer, path, transform_context, options
        )
    else:  # pragma: no cover - exercised only on older QGIS
        result = QgsVectorFileWriter.writeAsVectorFormatV2(
            layer, path, transform_context, options
        )

    error_code = result[0]
    message = result[1] if len(result) > 1 else ""
    return error_code, message
