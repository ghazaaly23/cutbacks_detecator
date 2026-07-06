# -*- coding: utf-8 -*-
"""
Turn detection results into a styled in-memory point layer.

Kept separate from the task because layer creation, rendering and labelling
must happen on the **main thread** (after the background task finishes).
"""

from qgis.PyQt.QtCore import QVariant

from qgis.core import (
    QgsCategorizedSymbolRenderer,
    QgsFeature,
    QgsField,
    QgsGeometry,
    QgsMarkerSymbol,
    QgsPalLayerSettings,
    QgsPointXY,
    QgsRendererCategory,
    QgsSingleSymbolRenderer,
    QgsTextBufferSettings,
    QgsTextFormat,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)

from . import core

# Severity -> fill colour (yellow = mild, dark red = critical).
SEVERITY_COLORS = {
    core.SEVERITY_LOW: "#f1c40f",
    core.SEVERITY_MEDIUM: "#e67e22",
    core.SEVERITY_HIGH: "#e74c3c",
    core.SEVERITY_CRITICAL: "#7e0b0b",
}

# Field schema for the output layer. Order matters: ``setAttributes`` below
# relies on it.
_FIELDS = [
    ("gap_id", QVariant.Int),
    ("source_id", QVariant.String),
    ("part_index", QVariant.Int),
    ("vertex_index", QVariant.Int),
    ("gap_distance", QVariant.Double),
    ("gap_unit", QVariant.String),
    ("severity", QVariant.String),
    ("azimuth", QVariant.Double),
    ("prev_x", QVariant.Double),
    ("prev_y", QVariant.Double),
    ("next_x", QVariant.Double),
    ("next_y", QVariant.Double),
]


def build_point_layer(gaps, crs, unit_label, layer_name="Gap Points"):
    """Create a memory point layer from the collected gaps.

    Each point sits at the midpoint of the offending segment. The source
    feature identifier is stored as text so that any id-field type (integer,
    string, etc.) round-trips safely.
    """
    layer = QgsVectorLayer("Point", layer_name, "memory")
    layer.setCrs(crs)

    provider = layer.dataProvider()
    provider.addAttributes([QgsField(name, qtype) for name, qtype in _FIELDS])
    layer.updateFields()

    fields = layer.fields()
    features = []
    for index, gap in enumerate(gaps, start=1):
        feature = QgsFeature(fields)
        feature.setGeometry(
            QgsGeometry.fromPointXY(QgsPointXY(gap["mid_x"], gap["mid_y"]))
        )
        feature.setAttributes([
            index,
            "" if gap["source_id"] is None else str(gap["source_id"]),
            int(gap["part_index"]),
            int(gap["vertex_index"]),
            float(gap["gap_distance"]),
            unit_label,
            gap["severity"],
            float(gap["azimuth"]),
            float(gap["prev_x"]),
            float(gap["prev_y"]),
            float(gap["next_x"]),
            float(gap["next_y"]),
        ])
        features.append(feature)

    provider.addFeatures(features)
    layer.updateExtents()
    return layer


def _marker(color, size):
    return QgsMarkerSymbol.createSimple({
        "name": "circle",
        "color": color,
        "outline_color": "#000000",
        "outline_width": "0.2",
        "size": str(size),
    })


def apply_styling(layer, color_by_severity=True, single_color="#e74c3c",
                  point_size=3.0, label=True):
    """Apply a categorised (or single-symbol) renderer and optional labels."""
    if color_by_severity:
        categories = []
        for severity in core.SEVERITY_ORDER:
            symbol = _marker(SEVERITY_COLORS[severity], point_size)
            categories.append(QgsRendererCategory(severity, symbol, severity))
        layer.setRenderer(QgsCategorizedSymbolRenderer("severity", categories))
    else:
        symbol = _marker(single_color, point_size)
        layer.setRenderer(QgsSingleSymbolRenderer(symbol))

    if label:
        settings = QgsPalLayerSettings()
        settings.fieldName = "format_number(\"gap_distance\", 2) || ' ' || \"gap_unit\""
        settings.isExpression = True

        text_format = QgsTextFormat()
        text_format.setSize(8)
        buffer_settings = QgsTextBufferSettings()
        buffer_settings.setEnabled(True)
        buffer_settings.setSize(0.8)
        text_format.setBuffer(buffer_settings)
        settings.setFormat(text_format)

        layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
        layer.setLabelsEnabled(True)

    layer.triggerRepaint()
    return layer


# Field schema for the kink (sharp-angle) output layer.
_KINK_FIELDS = [
    ("kink_id", QVariant.Int),
    ("source_id", QVariant.String),
    ("part_index", QVariant.Int),
    ("vertex_index", QVariant.Int),
    ("angle", QVariant.Double),
    ("deflection", QVariant.Double),
    ("severity", QVariant.String),
    ("prev_x", QVariant.Double),
    ("prev_y", QVariant.Double),
    ("next_x", QVariant.Double),
    ("next_y", QVariant.Double),
]


def build_kink_point_layer(kinks, crs, layer_name="Kink Points"):
    """Create a memory point layer from detected sharp-angle vertices.

    Each point sits on the offending vertex itself; ``angle`` is the interior
    angle in degrees (smaller = sharper) and ``deflection`` is ``180 - angle``.
    """
    layer = QgsVectorLayer("Point", layer_name, "memory")
    layer.setCrs(crs)

    provider = layer.dataProvider()
    provider.addAttributes(
        [QgsField(name, qtype) for name, qtype in _KINK_FIELDS])
    layer.updateFields()

    fields = layer.fields()
    features = []
    for index, kink in enumerate(kinks, start=1):
        feature = QgsFeature(fields)
        feature.setGeometry(
            QgsGeometry.fromPointXY(QgsPointXY(kink["x"], kink["y"]))
        )
        feature.setAttributes([
            index,
            "" if kink["source_id"] is None else str(kink["source_id"]),
            int(kink["part_index"]),
            int(kink["vertex_index"]),
            float(kink["angle"]),
            float(kink["deflection"]),
            kink["severity"],
            float(kink["prev_x"]),
            float(kink["prev_y"]),
            float(kink["next_x"]),
            float(kink["next_y"]),
        ])
        features.append(feature)

    provider.addFeatures(features)
    layer.updateExtents()
    return layer


def apply_kink_styling(layer, color_by_severity=True, single_color="#e74c3c",
                       point_size=3.0, label=True):
    """Apply a categorised (or single) renderer and optional angle labels."""
    if color_by_severity:
        categories = []
        for severity in core.SEVERITY_ORDER:
            symbol = _marker(SEVERITY_COLORS[severity], point_size)
            categories.append(QgsRendererCategory(severity, symbol, severity))
        layer.setRenderer(QgsCategorizedSymbolRenderer("severity", categories))
    else:
        symbol = _marker(single_color, point_size)
        layer.setRenderer(QgsSingleSymbolRenderer(symbol))

    if label:
        settings = QgsPalLayerSettings()
        settings.fieldName = "format_number(\"deflection\", 1) || ' \u00b0'"
        settings.isExpression = True

        text_format = QgsTextFormat()
        text_format.setSize(8)
        buffer_settings = QgsTextBufferSettings()
        buffer_settings.setEnabled(True)
        buffer_settings.setSize(0.8)
        text_format.setBuffer(buffer_settings)
        settings.setFormat(text_format)

        layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
        layer.setLabelsEnabled(True)

    layer.triggerRepaint()
    return layer
