# -*- coding: utf-8 -*-
"""Cutbacks Detector QGIS plugin package."""


def classFactory(iface):  # noqa: N802 (QGIS-mandated name)
    """Load CutbacksDetectorPlugin (called by QGIS at startup)."""
    from .cutbacks_detector import CutbacksDetectorPlugin
    return CutbacksDetectorPlugin(iface)
