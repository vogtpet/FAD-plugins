# -*- coding: utf-8 -*-
"""
/***************************************************************************
 FAD ArcGIS toolbox
 Foreground Area Density (FAD)

 Native implementation of the binary FAD method from pyGuidos 2.6.5.
 No GDAL, pyGuidos or extra runtime is required.

 This program is free software: you can redistribute it and/or modify it
 under the terms of the GNU General Public License, version 3 or later
 (GPL-3.0-or-later).
***************************************************************************/
"""

import os
import sys
import tempfile
import threading
from time import strftime

try:
    from urllib.request import urlopen
except ImportError:
    from urllib2 import urlopen

import numpy as np
import arcpy

sys.path.insert(0, os.path.dirname(__file__))

# ArcGIS keeps Python modules in sys.modules for the whole session. When a
# new plugin version is installed in the same session, the old sibling
# modules would otherwise stay cached (this caused a stale write_report()
# signature error). Load the modules from the current plugin folder.
for _module in ("fad_core", "fad_stats", "fad_tags"):
    sys.modules.pop(_module, None)

from fad_core import compute_fad, compute_statistics
from fad_change_core import (change_statistics, compute_change, parse_fos_tag,
                             read_palette as read_change_palette,
                             write_csv as write_change_csv,
                             write_histogram as write_change_histogram,
                             write_report as write_change_report)
from fad_stats import read_palette, write_csv, write_histogram, write_report
from fad_tags import read_tiff_tag, write_tiff_tags

PLUGIN_VERSION = "1.1.2"
UPDATE_URL = ("https://raw.githubusercontent.com/vogtpet/FAD-plugins/"
              "main/arcgis/VERSION")
RELEASE_URL = "https://github.com/vogtpet/FAD-plugins/releases/tag/arcgis-v"
GTB_LINK = "https://forest.jrc.ec.europa.eu/en/activities/lpa/gtb/"


def version_tuple(value):
    try:
        return tuple(int(part) for part in str(value).strip().split("."))
    except (TypeError, ValueError):
        return ()


def _fetch_latest_version(result):
    try:
        response = urlopen(UPDATE_URL, timeout=2)
        data = response.read()
        if not isinstance(data, str):
            data = data.decode("utf-8", "ignore")
        result["version"] = data.strip()
    except Exception:
        pass


def check_for_update(messages):
    """Check in a daemon thread; never hold up the tool for more than 1 s."""
    result = {}
    worker = threading.Thread(target=_fetch_latest_version, args=(result,))
    worker.daemon = True
    worker.start()
    worker.join(1.0)
    latest = result.get("version")
    if latest and version_tuple(latest) > version_tuple(PLUGIN_VERSION):
        messages.AddWarningMessage(
            "A newer FAD ArcGIS plugin (%s) is available: %s%s"
            % (latest, RELEASE_URL, latest))


def write_clr(path, palette):
    handle = open(path, "w")
    try:
        for value in range(256):
            color = palette.get(value, (255, 255, 255, 255))
            handle.write("%d %d %d %d\n"
                         % (value, color[0], color[1], color[2]))
    finally:
        handle.close()


class Toolbox(object):
    def __init__(self):
        self.label = "FAD Tools"
        self.alias = "FAD"
        self.tools = [FAD, FADChange]


class FAD(object):
    def __init__(self):
        self.label = "FAD"
        self.VERSION = PLUGIN_VERSION
        self.description = ("Foreground Area Density fragmentation analysis - "
                            "plugin version " + PLUGIN_VERSION)
        self.canRunInBackground = False
        self.plugin_dir = os.path.dirname(__file__)
        self.install_info = arcpy.GetInstallInfo()

    def getParameterInfo(self):
        inputRaster = arcpy.Parameter(
            displayName=("Input raster layer (drag from Contents or browse) - "
                         "0 = missing/nodata, 1 = background, 2 = foreground, "
                         "3/4 optional"),
            name="InputImage",
            datatype="GPRasterLayer",
            parameterType="Required",
            direction="Input")

        window = arcpy.Parameter(
            displayName="Window size (odd, pixels)",
            name="WindowSize",
            datatype="GPLong",
            parameterType="Required",
            direction="Input")
        window.value = 27

        savePath = arcpy.Parameter(
            displayName="Output folder",
            name="SavePath",
            datatype="DEFolder",
            parameterType="Required",
            direction="Input")

        addToMap = arcpy.Parameter(
            displayName="Add result to map",
            name="AddToMap",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input")
        addToMap.value = True

        return [inputRaster, window, savePath, addToMap]

    def isLicensed(self):
        return True

    def updateParameters(self, parameters):
        return

    def updateMessages(self, parameters):
        return

    def execute(self, parameters, messages):
        messages.AddMessage("FAD ArcGIS plugin %s (pyGuidos 2.6.5 reference)"
                            % PLUGIN_VERSION)
        check_for_update(messages)

        input_value = parameters[0].value
        if not input_value:
            messages.AddErrorMessage("Please select an input image.")
            sys.exit(0)
        try:
            input_desc = arcpy.Describe(input_value)
            filepath = input_desc.catalogPath or parameters[0].valueAsText
        except Exception:
            input_desc = None
            filepath = parameters[0].valueAsText
        if not filepath:
            messages.AddErrorMessage("Please select an input image.")
            sys.exit(0)

        try:
            window = int(parameters[1].value)
        except Exception:
            messages.AddErrorMessage("Please enter an odd window size >= 3.")
            sys.exit(0)
        if window < 3 or window % 2 == 0:
            messages.AddErrorMessage(
                "The window size must be an odd number >= 3.")
            sys.exit(0)

        add_value = parameters[3].value
        add_to_map = (add_value is True or
                      str(add_value).strip().lower() in ("true", "1"))

        savepath = parameters[2].valueAsText
        if not savepath or not os.path.isdir(savepath):
            messages.AddErrorMessage("Please select a valid output folder.")
            sys.exit(0)

        dataset = arcpy.Raster(filepath)
        if dataset.bandCount != 1:
            messages.AddErrorMessage(
                "The image is not a single-band image.")
            sys.exit(0)
        if dataset.pixelType != "U8":
            messages.AddErrorMessage(
                "The image is not an 8-bit (Byte) image.")
            sys.exit(0)

        array = arcpy.RasterToNumPyArray(filepath)
        if hasattr(array, "mask"):
            array = array.filled(0)
        array = np.asarray(array)
        if array.dtype != np.uint8:
            array = array.astype(np.uint8)
        maximum = int(array.max())
        if maximum > 4:
            messages.AddErrorMessage(
                "The image contains value %d; FAD accepts only 0, 1, 2, "
                "3 and 4." % maximum)
            sys.exit(0)

        messages.AddMessage("Computing FAD (window %d) ..." % window)
        result = compute_fad(array, window)
        stats = compute_statistics(result)
        palette = read_palette()

        stem = os.path.splitext(os.path.basename(filepath))[0]
        out_name = "%s_frag_fad_%d.tif" % (stem, window)
        target = os.path.join(savepath, out_name)

        desc = input_desc if input_desc is not None else arcpy.Describe(filepath)
        extent = desc.extent
        cell_x = desc.meanCellWidth
        cell_y = desc.meanCellHeight
        spatial_ref = desc.spatialReference

        if os.path.isfile(target):
            messages.AddWarningMessage("Overwriting: " + target)
            try:
                os.remove(target)
            except Exception as exc:
                messages.AddErrorMessage(
                    "The existing file could not be replaced: " + str(exc))
                sys.exit(0)

        tmp_raster = arcpy.NumPyArrayToRaster(
            result, arcpy.Point(extent.XMin, extent.YMin), cell_x, cell_y)
        old_srs = arcpy.env.outputCoordinateSystem
        old_pyramid = arcpy.env.pyramid
        old_stats = getattr(arcpy.env, "rasterStatistics", None)
        try:
            if spatial_ref and spatial_ref.name != "Unknown":
                arcpy.env.outputCoordinateSystem = spatial_ref
            # Avoid building pyramids/statistics during the write; they are
            # not needed by FAD/GWB and dominate the time on large rasters.
            arcpy.env.pyramid = "NONE"
            if old_stats is not None:
                try:
                    arcpy.env.rasterStatistics = "NONE"
                except Exception:
                    pass
            arcpy.CopyRaster_management(tmp_raster, target)
        finally:
            arcpy.env.outputCoordinateSystem = old_srs
            arcpy.env.pyramid = old_pyramid
            if old_stats is not None:
                try:
                    arcpy.env.rasterStatistics = old_stats
                except Exception:
                    pass
            try:
                arcpy.Delete_management(tmp_raster)
            except Exception:
                pass
        # Colour table
        clr = os.path.join(tempfile.mkdtemp(prefix="fad_clr_"), "fad.clr")
        try:
            write_clr(clr, palette)
            arcpy.AddColormap_management(target, "", clr)
        except Exception as exc:
            messages.AddWarningMessage(
                "The FAD palette could not be applied: " + str(exc))

        # Projection (CopyRaster usually assigns it; make sure)
        try:
            if spatial_ref and spatial_ref.name != "Unknown":
                arcpy.DefineProjection_management(target, spatial_ref)
        except Exception as exc:
            messages.AddWarningMessage(
                "The coordinate system could not be written: " + str(exc))

        # GTB metadata tags without GDAL
        pixel_size = abs(cell_x) if cell_x else 1.0
        tag = ("GTB_FOS, <Binary,-1,4,FAD_5,%s,%d>, %s"
               % (pixel_size, window, GTB_LINK))
        try:
            write_tiff_tags(target, {
                270: tag,
                305: "FAD-plugins " + PLUGIN_VERSION,
                306: strftime("%Y:%m:%d %H:%M:%S"),
            })
        except Exception as exc:
            messages.AddWarningMessage(
                "The GTB metadata could not be written: " + str(exc))

        # Statistics files
        stat_stem = os.path.splitext(target)[0]
        try:
            write_report(stat_stem + ".txt", stats, filepath, target, window,
                         PLUGIN_VERSION)
            write_csv(stat_stem + ".csv", stats)
            write_histogram(stat_stem + ".png", stats, palette)
        except Exception as exc:
            messages.AddWarningMessage(
                "The statistics files could not be written: " + str(exc))

        if add_to_map:
            try:
                layer = arcpy.MakeRasterLayer_management(
                    target, os.path.splitext(out_name)[0]).getOutput(0)
                if self.install_info['ProductName'] == 'Desktop':
                    document = arcpy.mapping.MapDocument("CURRENT")
                    dataframe = arcpy.mapping.ListDataFrames(document)[0]
                    arcpy.mapping.AddLayer(dataframe, layer, "TOP")
                else:
                    project = arcpy.mp.ArcGISProject("current")
                    project.listMaps()[0].addLayer(layer, "TOP")
            except Exception as exc:
                messages.AddWarningMessage(
                    "The result was written but could not be added to the map: "
                    + str(exc))

        messages.AddMessage(
            "FAD finished: %s (FAD_av %.6f, AVcon %.6f)"
            % (target, stats["fad_av"], stats["avcon"]))


class FADChange(object):
    """FAD Change: compare two FAD status rasters (Time A / Time B)."""

    def __init__(self):
        self.label = "FAD Change"
        self.VERSION = PLUGIN_VERSION
        self.description = ("Fragmentation change between two FAD status "
                            "rasters - plugin version " + PLUGIN_VERSION)
        self.canRunInBackground = False
        self.plugin_dir = os.path.dirname(__file__)
        self.install_info = arcpy.GetInstallInfo()

    def getParameterInfo(self):
        inputA = arcpy.Parameter(
            displayName="FAD status A (T1) - drag from Contents or browse",
            name="InputA", datatype="GPRasterLayer",
            parameterType="Required", direction="Input")
        inputB = arcpy.Parameter(
            displayName="FAD status B (T2) - drag from Contents or browse",
            name="InputB", datatype="GPRasterLayer",
            parameterType="Required", direction="Input")
        savePath = arcpy.Parameter(
            displayName="Output folder", name="SavePath",
            datatype="DEFolder", parameterType="Required", direction="Input")
        addToMap = arcpy.Parameter(
            displayName="Add result to map", name="AddToMap",
            datatype="GPBoolean", parameterType="Optional", direction="Input")
        addToMap.value = True
        return [inputA, inputB, savePath, addToMap]

    def isLicensed(self):
        return True

    def updateParameters(self, parameters):
        return

    def updateMessages(self, parameters):
        return

    def _resolve(self, value):
        desc = arcpy.Describe(value)
        return desc.catalogPath or str(value), desc

    def execute(self, parameters, messages):
        messages.AddMessage("FAD Change ArcGIS plugin %s (pyGuidos 2.6.5 "
                            "reference)" % PLUGIN_VERSION)
        check_for_update(messages)

        if not parameters[0].value or not parameters[1].value:
            messages.AddErrorMessage("Please select both FAD status rasters.")
            sys.exit(0)
        try:
            path_a, desc_a = self._resolve(parameters[0].value)
            path_b, desc_b = self._resolve(parameters[1].value)
        except Exception as exc:
            messages.AddErrorMessage("The input layers could not be resolved: "
                                     + str(exc))
            sys.exit(0)

        tag_a = read_tiff_tag(path_a)
        tag_b = read_tiff_tag(path_b)
        params_a = parse_fos_tag(tag_a or "", path_a)
        params_b = parse_fos_tag(tag_b or "", path_b)
        if params_a is None or params_b is None:
            messages.AddErrorMessage(
                "Both inputs must be FAD status rasters with a GTB_FOS tag. "
                "Run the FAD status tool for both dates first.")
            sys.exit(0)
        if (params_a.get("format") == "pyguidos"
                and params_b.get("format") == "pyguidos"):
            for key in ("tiftype", "for_thres", "connect", "method",
                        "pxlsize", "wsize"):
                if params_a.get(key) != params_b.get(key):
                    messages.AddErrorMessage(
                        "The two FAD status rasters have different parameters "
                        "(%s: %s vs %s)." % (key, params_a.get(key),
                                             params_b.get(key)))
                    sys.exit(0)
        else:
            wa = params_a.get("wsize")
            wb = params_b.get("wsize")
            if wa and wb and wa != wb:
                messages.AddErrorMessage(
                    "The two FAD status rasters use different window sizes "
                    "(%s vs %s)." % (wa, wb))
                sys.exit(0)

        raster_a = arcpy.Raster(path_a)
        raster_b = arcpy.Raster(path_b)
        if (raster_a.width, raster_a.height) != (raster_b.width,
                                                 raster_b.height):
            messages.AddErrorMessage("The two rasters have different "
                                     "dimensions.")
            sys.exit(0)
        if desc_a.spatialReference.name != desc_b.spatialReference.name:
            messages.AddErrorMessage("The two rasters have different "
                                     "coordinate systems.")
            sys.exit(0)
        ea = desc_a.extent
        eb = desc_b.extent
        tolerance = 1e-9 * max(1.0, abs(ea.XMin), abs(ea.YMin),
                               abs(ea.XMax), abs(ea.YMax))
        if (abs(ea.XMin - eb.XMin) > tolerance or
                abs(ea.YMin - eb.YMin) > tolerance or
                abs(ea.XMax - eb.XMax) > tolerance or
                abs(ea.YMax - eb.YMax) > tolerance):
            messages.AddErrorMessage("The two rasters have different extents.")
            sys.exit(0)

        add_value = parameters[3].value
        add_to_map = (add_value is True or
                      str(add_value).strip().lower() in ("true", "1"))
        savepath = parameters[2].valueAsText
        if not savepath or not os.path.isdir(savepath):
            messages.AddErrorMessage("Please select a valid output folder.")
            sys.exit(0)

        messages.AddMessage("Reading FAD status rasters and computing "
                            "change ...")
        array_a = arcpy.RasterToNumPyArray(path_a)
        array_b = arcpy.RasterToNumPyArray(path_b)
        if hasattr(array_a, "mask"):
            array_a = array_a.filled(0)
        if hasattr(array_b, "mask"):
            array_b = array_b.filled(0)
        array_a = np.asarray(array_a, dtype=np.uint8)
        array_b = np.asarray(array_b, dtype=np.uint8)
        result = compute_change(array_a, array_b)
        stats = change_statistics(array_a, array_b, result)
        palette = read_change_palette()

        target = os.path.join(savepath, "FOS_change.tif")
        if os.path.isfile(target):
            messages.AddWarningMessage("Overwriting: " + target)
            try:
                os.remove(target)
            except Exception as exc:
                messages.AddErrorMessage(
                    "The existing file could not be replaced: " + str(exc))
                sys.exit(0)

        tmp = arcpy.NumPyArrayToRaster(
            result, arcpy.Point(ea.XMin, ea.YMin),
            desc_a.meanCellWidth, desc_a.meanCellHeight)
        old_srs = arcpy.env.outputCoordinateSystem
        old_pyramid = arcpy.env.pyramid
        try:
            if desc_a.spatialReference and desc_a.spatialReference.name != "Unknown":
                arcpy.env.outputCoordinateSystem = desc_a.spatialReference
            arcpy.env.pyramid = "NONE"
            arcpy.CopyRaster_management(tmp, target)
        finally:
            arcpy.env.outputCoordinateSystem = old_srs
            arcpy.env.pyramid = old_pyramid
            try:
                arcpy.Delete_management(tmp)
            except Exception:
                pass

        clr = os.path.join(tempfile.mkdtemp(prefix="fadchg_clr_"), "change.clr")
        try:
            write_clr(clr, palette)
            arcpy.AddColormap_management(target, "", clr)
        except Exception as exc:
            messages.AddWarningMessage("The change palette could not be "
                                       "applied: " + str(exc))
        try:
            if desc_a.spatialReference and desc_a.spatialReference.name != "Unknown":
                arcpy.DefineProjection_management(target,
                                                  desc_a.spatialReference)
        except Exception as exc:
            messages.AddWarningMessage("The coordinate system could not be "
                                       "written: " + str(exc))

        new_tag = (tag_a or "").replace("GTB_FOS", "GTB_FOSCHANGE", 1)
        try:
            write_tiff_tags(target, {
                270: new_tag,
                305: "FAD-plugins " + PLUGIN_VERSION,
                306: strftime("%Y:%m:%d %H:%M:%S")})
        except Exception as exc:
            messages.AddWarningMessage("The GTB metadata could not be written: "
                                       + str(exc))

        stem = os.path.splitext(target)[0]
        try:
            write_change_report(stem + ".txt", stats, path_a, path_b, target)
            write_change_csv(stem + ".csv", stats)
            write_change_histogram(stem + ".png", stats, palette)
        except Exception as exc:
            messages.AddWarningMessage("The statistics files could not be "
                                       "written: " + str(exc))

        if add_to_map:
            try:
                layer = arcpy.MakeRasterLayer_management(
                    target, "FOS_change").getOutput(0)
                if self.install_info['ProductName'] == 'Desktop':
                    document = arcpy.mapping.MapDocument("CURRENT")
                    dataframe = arcpy.mapping.ListDataFrames(document)[0]
                    arcpy.mapping.AddLayer(dataframe, layer, "TOP")
                else:
                    project = arcpy.mp.ArcGISProject("current")
                    project.listMaps()[0].addLayer(layer, "TOP")
            except Exception as exc:
                messages.AddWarningMessage(
                    "The change result was written but could not be added "
                    "to the map: " + str(exc))

        messages.AddMessage(
            "FAD change finished: %s (FAD_av A %.6f, B %.6f; AVcon A %.6f, "
            "B %.6f)" % (target, stats["fad_a"], stats["fad_b"],
                         stats["avcon_a"], stats["avcon_b"]))

