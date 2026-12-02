# -*- coding: utf-8 -*-
"""\
CAD -> Detail Item Family Workbench

Version 0.3.0
Target: Revit 2024 + pyRevit / IronPython 2.7

Workflow:
1. Pick one imported ImportInstance in the active Revit project.
2. Create a new Detail Item family from a user-selected .rft template.
3. First attempt a native Revit view-to-view copy of the selected CAD import.
   This preserves the imported CAD reference if Revit permits the copy.
4. If native copying fails (for example, because the import is a member of a
   Detail Group), extract exposed 2D curves and write a temporary DXF. Import
   that DXF into the family as a view-specific tracing reference.
5. Build a centred, dimensioned reference-plane frame in the family.
6. Save the RFA and leave the family document open for manual tracing.

Parametric frame note:
- The frame dimensions drive reference planes and family parameters.
- The imported CAD reference itself is NOT parametric and will not resize.
- Native curves traced over the reference must be constrained/locked to the
  reference-plane framework for those curves to flex with the parameters.
- Arbitrary spline networks cannot be made reliably parametric by bounding-box
  parameters alone; complex splines may need additional constraints or redraw.

The source project is never modified. The CAD reference inside the generated
family is intentionally retained for manual tracing; the user removes it after
creating native Detail Item linework.

Fallback limitations:
- The DXF fallback converts exposed lines, arcs, polylines and tessellated
  curves. It does not reconstruct true hatch regions, text, proxy objects,
  solids or meshes.
- CAD layer colours, lineweights and simple dash/dot patterns are transferred
  approximately through DXF layer definitions.
"""

__title__ = "CAD to Detail Item Workbench"
__author__ = "Studio Kennon"

import os
import re
import math
import tempfile
import traceback
from collections import defaultdict

import clr
from System.Collections.Generic import List
from pyrevit import revit, forms, script

from Autodesk.Revit.DB import (
    FilteredElementCollector,
    ImportInstance,
    GeometryInstance,
    Options,
    View,
    XYZ,
    Line,
    Arc,
    Curve,
    PolyLine,
    ElementId,
    Transaction,
    TransactionStatus,
    SaveAsOptions,
    BuiltInCategory,
    ElementTransformUtils,
    Transform,
    CopyPasteOptions,
    DWGImportOptions,
    ImportUnit,
    ImportPlacement,
    ImportColorMode,
    LinePatternElement,
    LinePatternSegmentType,
    GraphicsStyleType,
    ReferenceArray
)
from Autodesk.Revit.UI.Selection import ISelectionFilter, ObjectType


# -----------------------------------------------------------------------------
# Configuration
# -----------------------------------------------------------------------------

VERSION = "0.3.0"
MIN_SEGMENT_LENGTH = 0.00001       # feet
MAX_SEGMENTS = 30000
MAX_GEOMETRY_OBJECTS = 60000
FEET_TO_MM = 304.8


# -----------------------------------------------------------------------------
# General helpers
# -----------------------------------------------------------------------------

def as_text(value):
    if value is None:
        return u""
    try:
        return unicode(value)
    except Exception:
        try:
            return str(value)
        except Exception:
            return u""


def safe_get(obj, prop, default=None):
    try:
        return getattr(obj, prop)
    except Exception:
        return default


def id_text(element_id):
    if element_id is None:
        return u""
    try:
        return as_text(element_id.Value)
    except Exception:
        try:
            return as_text(element_id.IntegerValue)
        except Exception:
            return as_text(element_id)


def is_valid_id(element_id):
    if element_id is None:
        return False
    try:
        return element_id != ElementId.InvalidElementId
    except Exception:
        return False


def clean_name(value, max_length=70):
    text = as_text(value).strip()
    text = re.sub(r'[\\/:*?"<>|\[\]{};]', "_", text)
    text = re.sub(r"\s+", "_", text)
    text = re.sub(r"[^A-Za-z0-9_\-.]+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_ .")
    if not text:
        text = "CAD_Trace"
    return text[:max_length]


def html_escape(value):
    text = as_text(value)
    return (text.replace(u"&", u"&amp;")
                .replace(u"<", u"&lt;")
                .replace(u">", u"&gt;")
                .replace(u'"', u"&quot;"))


def safe_name(element):
    if element is None:
        return u""
    try:
        return as_text(element.Name)
    except Exception:
        return u""


def get_import_name(doc, import_instance):
    try:
        type_element = doc.GetElement(import_instance.GetTypeId())
        name = safe_name(type_element)
        if name:
            return name
    except Exception:
        pass
    name = safe_name(import_instance)
    return name or (u"Imported_CAD_" + id_text(import_instance.Id))


def get_source_view(doc, import_instance, uidoc):
    try:
        if import_instance.ViewSpecific:
            owner = doc.GetElement(import_instance.OwnerViewId)
            if owner and isinstance(owner, View):
                return owner
    except Exception:
        pass
    try:
        return uidoc.ActiveView
    except Exception:
        return doc.ActiveView


def view_axes(view):
    return (view.RightDirection.Normalize(),
            view.UpDirection.Normalize(),
            view.ViewDirection.Normalize())


def to_view_xy(point, right, up):
    return (point.DotProduct(right), point.DotProduct(up))


def distance_2d(a, b):
    dx = a[0] - b[0]
    dy = a[1] - b[1]
    return math.sqrt(dx * dx + dy * dy)


def get_import_bbox_extents(import_instance, source_view):
    """Return import extents projected into the owner-view XY axes.

    BoundingBoxXYZ.Min/Max are local to BoundingBoxXYZ.Transform. Project all
    eight transformed corners so rotated instances are measured correctly.
    """
    box = None
    try:
        box = import_instance.get_BoundingBox(source_view)
    except Exception:
        pass
    if box is None:
        try:
            box = import_instance.get_BoundingBox(None)
        except Exception:
            pass
    if box is None:
        return None

    try:
        right, up, normal = view_axes(source_view)
        transform = box.Transform
        xs = []
        ys = []
        for x in (box.Min.X, box.Max.X):
            for y in (box.Min.Y, box.Max.Y):
                for z in (box.Min.Z, box.Max.Z):
                    point = XYZ(x, y, z)
                    try:
                        point = transform.OfPoint(point)
                    except Exception:
                        pass
                    xs.append(point.DotProduct(right))
                    ys.append(point.DotProduct(up))

        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        return {
            "width_ft": max_x - min_x,
            "height_ft": max_y - min_y,
            "center_x": (min_x + max_x) * 0.5,
            "center_y": (min_y + max_y) * 0.5
        }
    except Exception:
        return None


def bbox_center_local(import_instance, source_view):
    """Backward-compatible helper returning projected import bbox centre."""
    extents = get_import_bbox_extents(import_instance, source_view)
    if extents:
        return (extents["center_x"], extents["center_y"])
    return (0.0, 0.0)


def get_group_id(import_instance):
    try:
        group_id = import_instance.GroupId
        if is_valid_id(group_id):
            return id_text(group_id)
    except Exception:
        pass
    return ""


# -----------------------------------------------------------------------------
# Selection
# -----------------------------------------------------------------------------

class ImportedCadSelectionFilter(ISelectionFilter):
    def AllowElement(self, element):
        try:
            return isinstance(element, ImportInstance)
        except Exception:
            return False

    def AllowReference(self, reference, position):
        return False


# -----------------------------------------------------------------------------
# CAD graphics style metadata
# -----------------------------------------------------------------------------

def get_style_metadata(source_doc, geometry_object):
    style_id = safe_get(geometry_object, "GraphicsStyleId", ElementId.InvalidElementId)
    key = id_text(style_id) if is_valid_id(style_id) else "NO_STYLE"

    default = {
        "name": "CAD_Default",
        "color": (0, 0, 0),
        "weight": 1,
        "pattern_id": None,
        "pattern_name": "",
        "pattern_segments": []
    }
    if key == "NO_STYLE":
        return key, default

    try:
        graphics_style = source_doc.GetElement(style_id)
        category = graphics_style.GraphicsStyleCategory if graphics_style else None
    except Exception:
        category = None

    if category is None:
        default["name"] = "CAD_Style_" + key
        return key, default

    info = dict(default)
    info["name"] = safe_get(category, "Name", "CAD_Layer_" + key) or ("CAD_Layer_" + key)

    try:
        color = category.LineColor
        info["color"] = (int(color.Red), int(color.Green), int(color.Blue))
    except Exception:
        pass

    try:
        weight = category.GetLineWeight(GraphicsStyleType.Projection)
        info["weight"] = max(1, min(16, int(weight)))
    except Exception:
        pass

    try:
        pattern_id = category.GetLinePatternId(GraphicsStyleType.Projection)
        if is_valid_id(pattern_id):
            info["pattern_id"] = pattern_id
            pattern = LinePatternElement.GetLinePattern(source_doc, pattern_id)
            if pattern:
                info["pattern_name"] = as_text(pattern.Name)
                segments = []
                for segment in pattern.GetSegments():
                    try:
                        seg_type = as_text(segment.Type).lower()
                        seg_length = abs(float(segment.Length))
                        if "dot" in seg_type or seg_length > 0:
                            segments.append((seg_type, seg_length))
                    except Exception:
                        pass
                info["pattern_segments"] = segments
    except Exception:
        pass

    return key, info


# -----------------------------------------------------------------------------
# Geometry extraction for DXF fallback
# -----------------------------------------------------------------------------

def add_line(records, p0, p1, style_key, approximate=False):
    if distance_2d(p0, p1) < MIN_SEGMENT_LENGTH:
        return False
    records.append({
        "kind": "LINE",
        "points": [p0, p1],
        "style_key": style_key,
        "approximate": bool(approximate)
    })
    return True


def curve_to_records(curve, style_key, right, up, records, stats):
    if isinstance(curve, Line):
        p0 = to_view_xy(curve.GetEndPoint(0), right, up)
        p1 = to_view_xy(curve.GetEndPoint(1), right, up)
        if add_line(records, p0, p1, style_key, False):
            stats["lines"] += 1
        return

    if isinstance(curve, Arc):
        p0 = to_view_xy(curve.GetEndPoint(0), right, up)
        p1 = to_view_xy(curve.GetEndPoint(1), right, up)
        pm = to_view_xy(curve.Evaluate(0.5, True), right, up)
        if distance_2d(p0, p1) >= MIN_SEGMENT_LENGTH:
            records.append({
                "kind": "ARC",
                "points": [p0, p1, pm],
                "style_key": style_key,
                "approximate": False
            })
            stats["arcs"] += 1
            return

    try:
        points = list(curve.Tessellate())
    except Exception:
        stats["unsupported"]["CurveTessellationFailed"] += 1
        return

    if len(points) < 2:
        stats["unsupported"]["CurveWithoutTessellation"] += 1
        return

    count = 0
    for index in range(len(points) - 1):
        p0 = to_view_xy(points[index], right, up)
        p1 = to_view_xy(points[index + 1], right, up)
        if add_line(records, p0, p1, style_key, True):
            count += 1
    stats["tessellated_segments"] += count


def walk_geometry(source_doc, geometry, right, up, records, styles, stats, depth=0):
    if geometry is None:
        return
    if depth > 12:
        stats["unsupported"]["GeometryNestingLimit"] += 1
        return

    for obj in geometry:
        stats["geometry_objects"] += 1
        if stats["geometry_objects"] > MAX_GEOMETRY_OBJECTS:
            stats["limit_reached"] = True
            return

        if isinstance(obj, GeometryInstance):
            try:
                nested = obj.GetInstanceGeometry()
                walk_geometry(source_doc, nested, right, up, records, styles,
                              stats, depth + 1)
            except Exception:
                stats["unsupported"]["GeometryInstanceReadFailed"] += 1
            if stats["limit_reached"]:
                return
            continue

        style_key, style_info = get_style_metadata(source_doc, obj)
        if style_key not in styles:
            styles[style_key] = style_info

        if isinstance(obj, PolyLine):
            try:
                coords = list(obj.GetCoordinates())
            except Exception:
                coords = []
            if len(coords) < 2:
                stats["unsupported"]["EmptyPolyLine"] += 1
                continue
            count = 0
            for index in range(len(coords) - 1):
                p0 = to_view_xy(coords[index], right, up)
                p1 = to_view_xy(coords[index + 1], right, up)
                if add_line(records, p0, p1, style_key, False):
                    count += 1
            # AutoCAD lightweight polylines may be closed. Revit PolyLine
            # exposes its final point as the first point for a closed polyline.
            try:
                if obj.IsClosed and len(coords) > 2:
                    p0 = to_view_xy(coords[-1], right, up)
                    p1 = to_view_xy(coords[0], right, up)
                    if add_line(records, p0, p1, style_key, False):
                        count += 1
            except Exception:
                pass
            stats["polylines"] += 1
            stats["polyline_segments"] += count

        elif isinstance(obj, Curve):
            curve_to_records(obj, style_key, right, up, records, stats)
        else:
            try:
                object_type = obj.GetType().Name
            except Exception:
                object_type = "UnknownGeometry"
            stats["unsupported"][as_text(object_type)] += 1

        if len(records) >= MAX_SEGMENTS:
            stats["limit_reached"] = True
            return


def extract_import_geometry(doc, import_instance, source_view):
    right, up, normal = view_axes(source_view)
    options = Options()
    options.ComputeReferences = False
    options.IncludeNonVisibleObjects = True
    try:
        options.View = source_view
    except Exception:
        pass

    geometry = None
    try:
        geometry = import_instance.get_Geometry(options)
    except Exception:
        pass
    if geometry is None:
        fallback = Options()
        fallback.ComputeReferences = False
        fallback.IncludeNonVisibleObjects = True
        geometry = import_instance.get_Geometry(fallback)

    records = []
    styles = {}
    stats = {
        "geometry_objects": 0,
        "lines": 0,
        "arcs": 0,
        "polylines": 0,
        "polyline_segments": 0,
        "tessellated_segments": 0,
        "unsupported": defaultdict(int),
        "limit_reached": False
    }
    walk_geometry(doc, geometry, right, up, records, styles, stats)

    if not records:
        return records, styles, stats, None

    all_x = []
    all_y = []
    for record in records:
        for point in record["points"]:
            all_x.append(point[0])
            all_y.append(point[1])

    min_x, max_x = min(all_x), max(all_x)
    min_y, max_y = min(all_y), max(all_y)
    center_x = (min_x + max_x) * 0.5
    center_y = (min_y + max_y) * 0.5

    for record in records:
        record["points"] = [
            (point[0] - center_x, point[1] - center_y)
            for point in record["points"]
        ]

    bounds = {
        "width_ft": max_x - min_x,
        "height_ft": max_y - min_y,
        "center_x": center_x,
        "center_y": center_y,
        "right": right,
        "up": up,
        "normal": normal
    }
    return records, styles, stats, bounds


# -----------------------------------------------------------------------------
# DXF fallback writer
# -----------------------------------------------------------------------------

def dxf_pair(code, value):
    return "{0}\r\n{1}\r\n".format(code, value)


def dxf_float(value):
    return "{0:.8f}".format(float(value))


def dxf_layer_name(value, index):
    name = clean_name(value, 28).upper()
    if not name:
        name = "CAD_LAYER_{0}".format(index)
    return name


def unique_layer_names(styles):
    result = {}
    used = set()
    ordered = sorted(styles.items(), key=lambda item: as_text(item[1].get("name", "")))
    for index, item in enumerate(ordered):
        key, info = item
        base = dxf_layer_name(info.get("name", "CAD_LAYER"), index + 1)
        candidate = base
        suffix = 1
        while candidate.lower() in used:
            suffix += 1
            candidate = (base[:24] + "_{0}".format(suffix))[:31]
        used.add(candidate.lower())
        result[key] = candidate
    return result


def style_pattern_name(info, key):
    segments = info.get("pattern_segments", [])
    if not segments:
        return "CONTINUOUS", None
    name = clean_name("P_" + (info.get("pattern_name") or key), 28).upper()
    name = re.sub(r"[^A-Z0-9_]+", "_", name)
    converted = []
    for segment_type, length_ft in segments:
        length_mm = abs(float(length_ft)) * FEET_TO_MM
        text = as_text(segment_type).lower()
        if "space" in text:
            converted.append(-length_mm)
        elif "dot" in text:
            converted.append(0.0)
        else:
            converted.append(length_mm)
    if not converted or sum([abs(x) for x in converted]) <= 0.0001:
        return "CONTINUOUS", None
    return name, converted


def three_point_arc(points):
    """Return DXF (cx, cy, radius, start_deg, end_deg), CCW through mid."""
    p1, p2, p3 = points[0], points[2], points[1]
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    determinant = 2.0 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(determinant) < 1e-12:
        return None

    a = x1 * x1 + y1 * y1
    b = x2 * x2 + y2 * y2
    c = x3 * x3 + y3 * y3
    cx = (a * (y2 - y3) + b * (y3 - y1) + c * (y1 - y2)) / determinant
    cy = (a * (x3 - x2) + b * (x1 - x3) + c * (x2 - x1)) / determinant
    radius = math.sqrt((x1 - cx) ** 2 + (y1 - cy) ** 2)

    def angle(point):
        return math.degrees(math.atan2(point[1] - cy, point[0] - cx)) % 360.0

    start_angle = angle(p1)
    mid_angle = angle(p2)
    end_angle = angle(p3)
    ccw_mid = (mid_angle - start_angle) % 360.0
    ccw_end = (end_angle - start_angle) % 360.0

    # DXF ARC always proceeds counter-clockwise from start to end. If the
    # supplied midpoint is not on that sweep, reverse the endpoints.
    if ccw_mid <= ccw_end:
        return (cx, cy, radius, start_angle, end_angle)
    return (cx, cy, radius, end_angle, start_angle)


def write_dxf(path, records, styles):
    layer_names = unique_layer_names(styles)
    ltypes = {"CONTINUOUS": None}
    style_to_ltype = {}

    for key, info in styles.items():
        name, pattern = style_pattern_name(info, key)
        style_to_ltype[key] = name
        if pattern and name not in ltypes:
            ltypes[name] = pattern

    content = []
    # Header: all emitted geometry is in millimetres.
    content.append(dxf_pair(0, "SECTION"))
    content.append(dxf_pair(2, "HEADER"))
    content.append(dxf_pair(9, "$ACADVER"))
    content.append(dxf_pair(1, "AC1018"))
    content.append(dxf_pair(9, "$INSUNITS"))
    content.append(dxf_pair(70, 4))  # millimetres
    content.append(dxf_pair(9, "$MEASUREMENT"))
    content.append(dxf_pair(70, 1))
    content.append(dxf_pair(0, "ENDSEC"))

    # Tables: line types and layers.
    content.append(dxf_pair(0, "SECTION"))
    content.append(dxf_pair(2, "TABLES"))
    content.append(dxf_pair(0, "TABLE"))
    content.append(dxf_pair(2, "LTYPE"))
    content.append(dxf_pair(70, len(ltypes)))

    for name, pattern in ltypes.items():
        content.append(dxf_pair(0, "LTYPE"))
        content.append(dxf_pair(100, "AcDbSymbolTableRecord"))
        content.append(dxf_pair(100, "AcDbLinetypeTableRecord"))
        content.append(dxf_pair(2, name))
        content.append(dxf_pair(70, 0))
        if pattern:
            total = sum([abs(x) for x in pattern])
            content.append(dxf_pair(3, "Imported Revit pattern"))
            content.append(dxf_pair(72, 65))
            content.append(dxf_pair(73, len(pattern)))
            content.append(dxf_pair(40, dxf_float(total)))
            for value in pattern:
                content.append(dxf_pair(49, dxf_float(value)))
                content.append(dxf_pair(74, 0))
        else:
            content.append(dxf_pair(3, "Solid line"))
            content.append(dxf_pair(72, 65))
            content.append(dxf_pair(73, 0))
            content.append(dxf_pair(40, "0.0"))

    content.append(dxf_pair(0, "ENDTAB"))
    content.append(dxf_pair(0, "TABLE"))
    content.append(dxf_pair(2, "LAYER"))
    content.append(dxf_pair(70, len(layer_names)))

    for key, layer_name in layer_names.items():
        info = styles.get(key, {})
        rgb = info.get("color", (0, 0, 0))
        r = max(0, min(255, int(rgb[0])))
        g = max(0, min(255, int(rgb[1])))
        b = max(0, min(255, int(rgb[2])))
        true_color = (r << 16) | (g << 8) | b
        weight = max(1, min(16, int(info.get("weight", 1))))
        lineweight_100mm = weight * 5
        ltype_name = style_to_ltype.get(key, "CONTINUOUS")

        content.append(dxf_pair(0, "LAYER"))
        content.append(dxf_pair(100, "AcDbSymbolTableRecord"))
        content.append(dxf_pair(100, "AcDbLayerTableRecord"))
        content.append(dxf_pair(2, layer_name))
        content.append(dxf_pair(70, 0))
        content.append(dxf_pair(62, 7))
        content.append(dxf_pair(6, ltype_name))
        content.append(dxf_pair(370, lineweight_100mm))
        content.append(dxf_pair(420, true_color))

    content.append(dxf_pair(0, "ENDTAB"))
    content.append(dxf_pair(0, "ENDSEC"))

    # Entities.
    content.append(dxf_pair(0, "SECTION"))
    content.append(dxf_pair(2, "ENTITIES"))
    entity_handle = 1000

    for record in records:
        points = record["points"]
        layer = layer_names.get(record["style_key"], "0")

        if record["kind"] == "ARC":
            arc_data = three_point_arc(points)
            if arc_data:
                cx, cy, radius, start_angle, end_angle = arc_data
                content.append(dxf_pair(0, "ARC"))
                content.append(dxf_pair(5, format(entity_handle, "X")))
                entity_handle += 1
                content.append(dxf_pair(100, "AcDbEntity"))
                content.append(dxf_pair(8, layer))
                content.append(dxf_pair(100, "AcDbCircle"))
                content.append(dxf_pair(10, dxf_float(cx * FEET_TO_MM)))
                content.append(dxf_pair(20, dxf_float(cy * FEET_TO_MM)))
                content.append(dxf_pair(30, "0.0"))
                content.append(dxf_pair(40, dxf_float(radius * FEET_TO_MM)))
                content.append(dxf_pair(100, "AcDbArc"))
                content.append(dxf_pair(50, dxf_float(start_angle)))
                content.append(dxf_pair(51, dxf_float(end_angle)))
            else:
                # Degenerate 3-point arc: retain both halves as linework.
                for idx in range(2):
                    p0 = points[idx]
                    p1 = points[idx + 1]
                    content.append(dxf_pair(0, "LINE"))
                    content.append(dxf_pair(5, format(entity_handle, "X")))
                    entity_handle += 1
                    content.append(dxf_pair(100, "AcDbEntity"))
                    content.append(dxf_pair(8, layer))
                    content.append(dxf_pair(100, "AcDbLine"))
                    content.append(dxf_pair(10, dxf_float(p0[0] * FEET_TO_MM)))
                    content.append(dxf_pair(20, dxf_float(p0[1] * FEET_TO_MM)))
                    content.append(dxf_pair(30, "0.0"))
                    content.append(dxf_pair(11, dxf_float(p1[0] * FEET_TO_MM)))
                    content.append(dxf_pair(21, dxf_float(p1[1] * FEET_TO_MM)))
                    content.append(dxf_pair(31, "0.0"))
        else:
            p0, p1 = points[0], points[1]
            content.append(dxf_pair(0, "LINE"))
            content.append(dxf_pair(5, format(entity_handle, "X")))
            entity_handle += 1
            content.append(dxf_pair(100, "AcDbEntity"))
            content.append(dxf_pair(8, layer))
            content.append(dxf_pair(100, "AcDbLine"))
            content.append(dxf_pair(10, dxf_float(p0[0] * FEET_TO_MM)))
            content.append(dxf_pair(20, dxf_float(p0[1] * FEET_TO_MM)))
            content.append(dxf_pair(30, "0.0"))
            content.append(dxf_pair(11, dxf_float(p1[0] * FEET_TO_MM)))
            content.append(dxf_pair(21, dxf_float(p1[1] * FEET_TO_MM)))
            content.append(dxf_pair(31, "0.0"))

    content.append(dxf_pair(0, "ENDSEC"))
    content.append(dxf_pair(0, "EOF"))

    # DXF is ASCII because layer names are normalised to safe ASCII names.
    with open(path, "wb") as stream:
        stream.write("".join(content).encode("ascii", "replace"))

    return len(layer_names), len(ltypes)


# -----------------------------------------------------------------------------
# Family document setup / reference transfer
# -----------------------------------------------------------------------------

def get_family_detail_view(family_doc):
    active = None
    try:
        active = family_doc.ActiveView
        if active and not active.IsTemplate and safe_get(active, "ViewType", None) != None:
            if safe_get(active, "ViewType", None).ToString() != "ThreeD":
                return active
    except Exception:
        pass

    for view in FilteredElementCollector(family_doc).OfClass(View):
        try:
            if view.IsTemplate:
                continue
            view_type_name = as_text(view.ViewType)
            if view_type_name in ("ThreeD", "Schedule", "Sheet",
                                  "DrawingSheet", "ProjectBrowser", "SystemBrowser"):
                continue
            return view
        except Exception:
            continue
    return None


def validate_detail_item_template(family_doc):
    try:
        category = family_doc.OwnerFamily.FamilyCategory
        expected = ElementId(BuiltInCategory.OST_DetailComponents)
        return category is not None and category.Id == expected, safe_get(category, "Name", "Unknown")
    except Exception:
        return False, "Unknown"


def try_native_copy(source_doc, import_instance, source_view,
                    family_doc, family_view, local_center):
    """Attempt a true Revit copy of the ImportInstance between 2D views."""
    if not import_instance.ViewSpecific:
        return False, "Source CAD is model-wide; view-to-view copy is not applicable.", []

    if source_view is None:
        return False, "The CAD import has no usable owner view.", []

    transaction = Transaction(family_doc, "Copy CAD reference into Detail Item")
    try:
        transaction.Start()
        id_list = List[ElementId]()
        id_list.Add(import_instance.Id)

        target_right = family_view.RightDirection.Normalize()
        target_up = family_view.UpDirection.Normalize()
        offset = target_right.Multiply(-local_center[0]).Add(
            target_up.Multiply(-local_center[1]))
        additional_transform = Transform.CreateTranslation(offset)

        copied_ids = ElementTransformUtils.CopyElements(
            source_view,
            id_list,
            family_view,
            additional_transform,
            CopyPasteOptions())

        copied = []
        if copied_ids is not None:
            for copied_id in copied_ids:
                copied.append(copied_id)
        if not copied:
            raise Exception("Revit did not return any copied element IDs.")

        transaction.Commit()
        return True, "Native Revit view-to-view copy succeeded.", copied

    except Exception as ex:
        try:
            if transaction.GetStatus() == TransactionStatus.Started:
                transaction.RollBack()
        except Exception:
            pass
        return False, as_text(ex), []


def import_dxf_reference(family_doc, family_view, dxf_path):
    """Import the generated DXF into the family as a view-specific reference."""
    options = DWGImportOptions()
    options.ThisViewOnly = True
    options.VisibleLayersOnly = False
    options.Unit = ImportUnit.Millimeter
    options.Placement = ImportPlacement.Origin
    options.ColorMode = ImportColorMode.Preserved

    transaction = Transaction(family_doc, "Import extracted CAD tracing reference")
    try:
        transaction.Start()
        out_id = clr.Reference[ElementId]()
        success = family_doc.Import(dxf_path, options, family_view, out_id)
        if not success:
            raise Exception("Revit returned False while importing the temporary DXF.")
        imported_id = out_id.Value
        if not is_valid_id(imported_id):
            # Some IronPython/Revit API combinations do not populate the out
            # reference consistently. Find the most recently added ImportInstance.
            imports = list(FilteredElementCollector(family_doc)
                           .OfClass(ImportInstance).WhereElementIsNotElementType())
            if imports:
                imported_id = imports[-1].Id
        transaction.Commit()
        return imported_id
    except Exception:
        try:
            if transaction.GetStatus() == TransactionStatus.Started:
                transaction.RollBack()
        except Exception:
            pass
        raise
    finally:
        try:
            options.Dispose()
        except Exception:
            pass


# -----------------------------------------------------------------------------
# Parametric bounding frame
# -----------------------------------------------------------------------------

def ensure_family_type(family_doc):
    """Ensure FamilyManager has a current type before setting values/formulas."""
    manager = family_doc.FamilyManager
    try:
        if manager.CurrentType is not None:
            return manager.CurrentType
    except Exception:
        pass

    try:
        iterator = manager.Types.ForwardIterator()
        iterator.Reset()
        if iterator.MoveNext():
            manager.CurrentType = iterator.Current
            return manager.CurrentType
    except Exception:
        pass

    return manager.NewType("MH_Default")


def unique_parameter_name(family_manager, base_name):
    used = set()
    try:
        for parameter in family_manager.Parameters:
            used.add(as_text(parameter.Definition.Name).lower())
    except Exception:
        pass
    candidate = base_name
    index = 2
    while candidate.lower() in used:
        candidate = "{0}_{1}".format(base_name, index)
        index += 1
    return candidate


def add_family_parameter(family_manager, base_name, parameter_kind, is_instance,
                         description=None):
    """Add a Revit 2024 family parameter, preferring ForgeTypeId overloads."""
    name = unique_parameter_name(family_manager, base_name)
    parameter = None

    try:
        from Autodesk.Revit.DB import GroupTypeId, SpecTypeId
        spec_id = SpecTypeId.Length if parameter_kind == "length" else SpecTypeId.Number
        parameter = family_manager.AddParameter(
            name, GroupTypeId.Geometry, spec_id, bool(is_instance))
    except Exception:
        # Revit 2024 retains the legacy overload for compatibility. This is a
        # fallback only; the ForgeTypeId overload above is preferred.
        from Autodesk.Revit.DB import BuiltInParameterGroup, ParameterType
        legacy_type = ParameterType.Length if parameter_kind == "length" else ParameterType.Number
        parameter = family_manager.AddParameter(
            name, BuiltInParameterGroup.PG_GEOMETRY, legacy_type, bool(is_instance))

    if description:
        try:
            family_manager.SetDescription(parameter, description)
        except Exception:
            pass
    return parameter


def view_point(view, right, up, x, y):
    """Point in the family view plane, measured from its origin."""
    origin = XYZ(0.0, 0.0, 0.0)
    try:
        origin = view.Origin
    except Exception:
        pass
    return origin.Add(right.Multiply(float(x))).Add(up.Multiply(float(y)))


def create_reference_plane(family_doc, family_view, name, bubble, free, cut):
    plane = family_doc.FamilyCreate.NewReferencePlane(
        bubble, free, cut, family_view)
    try:
        plane.Name = name
    except Exception:
        pass
    return plane


def create_dimension(family_doc, family_view, start, end, references, label=None,
                     equal_segments=False):
    reference_array = ReferenceArray()
    for reference_plane in references:
        reference_array.Append(reference_plane.GetReference())
    dimension_line = Line.CreateBound(start, end)
    dimension = family_doc.FamilyCreate.NewDimension(
        family_view, dimension_line, reference_array)
    if equal_segments:
        dimension.AreSegmentsEqual = True
    if label is not None:
        dimension.FamilyLabel = label
    return dimension


def create_parametric_frame(family_doc, family_view, width_ft, height_ft,
                            scaling_mode):
    """Create a centred reference-plane frame and labelled family parameters.

    This frame is a constraint scaffold for the user's subsequently traced
    native detail curves. It does not resize the imported CAD reference.
    """
    width_ft = max(float(width_ft), 1.0 / FEET_TO_MM)
    height_ft = max(float(height_ft), 1.0 / FEET_TO_MM)

    manager = family_doc.FamilyManager
    ensure_family_type(family_doc)

    right = family_view.RightDirection.Normalize()
    up = family_view.UpDirection.Normalize()
    normal = family_view.ViewDirection.Normalize()

    half_w = width_ft * 0.5
    half_h = height_ft * 0.5
    margin = max(0.10, max(width_ft, height_ft) * 0.12)
    plane_extension = max(0.15, max(width_ft, height_ft) * 0.15)

    # The native CAD copy is centred at the family view origin. The four outer
    # planes therefore frame the original import's measured extents.
    left = create_reference_plane(
        family_doc, family_view, "MH_Left",
        view_point(family_view, right, up, -half_w, -half_h - plane_extension),
        view_point(family_view, right, up, -half_w, half_h + plane_extension),
        normal)
    right_plane = create_reference_plane(
        family_doc, family_view, "MH_Right",
        view_point(family_view, right, up, half_w, -half_h - plane_extension),
        view_point(family_view, right, up, half_w, half_h + plane_extension),
        normal)
    center_vertical = create_reference_plane(
        family_doc, family_view, "MH_Center_V",
        view_point(family_view, right, up, 0.0, -half_h - plane_extension),
        view_point(family_view, right, up, 0.0, half_h + plane_extension),
        normal)

    bottom = create_reference_plane(
        family_doc, family_view, "MH_Bottom",
        view_point(family_view, right, up, -half_w - plane_extension, -half_h),
        view_point(family_view, right, up, half_w + plane_extension, -half_h),
        normal)
    top = create_reference_plane(
        family_doc, family_view, "MH_Top",
        view_point(family_view, right, up, -half_w - plane_extension, half_h),
        view_point(family_view, right, up, half_w + plane_extension, half_h),
        normal)
    center_horizontal = create_reference_plane(
        family_doc, family_view, "MH_Center_H",
        view_point(family_view, right, up, -half_w - plane_extension, 0.0),
        view_point(family_view, right, up, half_w + plane_extension, 0.0),
        normal)

    # Ensure names used in formulas are unique if the chosen template already
    # contains parameters with the same names.
    if scaling_mode == "Uniform Scale":
        source_width = add_family_parameter(
            manager, "SourceWidth", "length", False,
            "Measured source CAD width. Type parameter; do not edit unless redefining the source size.")
        source_height = add_family_parameter(
            manager, "SourceHeight", "length", False,
            "Measured source CAD height. Type parameter; do not edit unless redefining the source size.")
        scale = add_family_parameter(
            manager, "UniformScale", "number", True,
            "Uniform scale multiplier for the reference-plane frame. Start at 1.0.")
        symbol_width = add_family_parameter(
            manager, "SymbolWidth", "length", True,
            "Driven width of the reference-plane frame. Constrain traced detail geometry to the frame to make it flex.")
        symbol_height = add_family_parameter(
            manager, "SymbolHeight", "length", True,
            "Driven height of the reference-plane frame. Constrain traced detail geometry to the frame to make it flex.")

        manager.Set(source_width, width_ft)
        manager.Set(source_height, height_ft)
        manager.Set(scale, 1.0)
        manager.SetFormula(symbol_width, "{0} * {1}".format(
            source_width.Definition.Name, scale.Definition.Name))
        manager.SetFormula(symbol_height, "{0} * {1}".format(
            source_height.Definition.Name, scale.Definition.Name))
        width_parameter = symbol_width
        height_parameter = symbol_height
        parameter_note = "Uniform Scale drives the width/height reference planes proportionally."
    else:
        symbol_width = add_family_parameter(
            manager, "SymbolWidth", "length", True,
            "Independent width of the reference-plane frame. Constrain traced geometry to the frame to make it flex.")
        symbol_height = add_family_parameter(
            manager, "SymbolHeight", "length", True,
            "Independent height of the reference-plane frame. Constrain traced geometry to the frame to make it flex.")
        manager.Set(symbol_width, width_ft)
        manager.Set(symbol_height, height_ft)
        width_parameter = symbol_width
        height_parameter = symbol_height
        parameter_note = "SymbolWidth and SymbolHeight independently drive the reference-plane frame."

    # Label dimensions between the two outer planes. Separate equality
    # dimensions keep the centre planes centred without making a three-segment
    # labelled dimension double the intended parameter value.
    width_dim_y = -half_h - margin
    create_dimension(
        family_doc, family_view,
        view_point(family_view, right, up, -half_w, width_dim_y),
        view_point(family_view, right, up, half_w, width_dim_y),
        [left, right_plane], width_parameter)
    create_dimension(
        family_doc, family_view,
        view_point(family_view, right, up, -half_w, width_dim_y - margin),
        view_point(family_view, right, up, half_w, width_dim_y - margin),
        [left, center_vertical, right_plane], None, True)

    height_dim_x = half_w + margin
    create_dimension(
        family_doc, family_view,
        view_point(family_view, right, up, height_dim_x, -half_h),
        view_point(family_view, right, up, height_dim_x, half_h),
        [bottom, top], height_parameter)
    create_dimension(
        family_doc, family_view,
        view_point(family_view, right, up, height_dim_x + margin, -half_h),
        view_point(family_view, right, up, height_dim_x + margin, half_h),
        [bottom, center_horizontal, top], None, True)

    return {
        "mode": scaling_mode,
        "width_mm": width_ft * FEET_TO_MM,
        "height_mm": height_ft * FEET_TO_MM,
        "width_parameter": width_parameter.Definition.Name,
        "height_parameter": height_parameter.Definition.Name,
        "note": parameter_note
    }


def add_parametric_frame_safe(family_doc, family_view, width_ft, height_ft,
                              scaling_mode):
    """Add the frame in its own transaction; preserve the reference if it fails."""
    transaction = Transaction(family_doc, "Create Model Hygiene parametric frame")
    try:
        transaction.Start()
        result = create_parametric_frame(
            family_doc, family_view, width_ft, height_ft, scaling_mode)
        transaction.Commit()
        return result, ""
    except Exception as ex:
        try:
            if transaction.GetStatus() == TransactionStatus.Started:
                transaction.RollBack()
        except Exception:
            pass
        return None, as_text(ex)


# -----------------------------------------------------------------------------
# Reporting
# -----------------------------------------------------------------------------

def report_html(output, source_doc, import_instance, import_name, source_view,
                family_name, output_path, transfer_method, transfer_note,
                extraction_stats, bounds, layer_count, ltype_count,
                frame_info, frame_error):
    group_id = get_group_id(import_instance)
    is_linked = False
    try:
        is_linked = bool(import_instance.IsLinked)
    except Exception:
        pass

    rows = [
        ("Version", VERSION),
        ("Source project", safe_get(source_doc, "Title", "")),
        ("Source CAD type", import_name),
        ("Source instance ID", id_text(import_instance.Id)),
        ("Source owner view", safe_name(source_view)),
        ("Source linked", "Yes" if is_linked else "No — imported"),
        ("Source group ID", group_id or "Not in a group"),
        ("Transfer method", transfer_method),
        ("Transfer result", transfer_note),
        ("Generated family", family_name),
        ("Saved family", output_path)
    ]
    if frame_info:
        rows.extend([
            ("Scaling mode", frame_info["mode"]),
            ("Measured symbol width", "{0:.1f} mm".format(frame_info["width_mm"])),
            ("Measured symbol height", "{0:.1f} mm".format(frame_info["height_mm"])),
            ("Width parameter", frame_info["width_parameter"]),
            ("Height parameter", frame_info["height_parameter"])
        ])
    if frame_error:
        rows.append(("Parametric frame", "Not created: " + frame_error))

    if extraction_stats is not None:
        rows.extend([
            ("Geometry objects read", extraction_stats["geometry_objects"]),
            ("Source lines", extraction_stats["lines"]),
            ("Source arcs", extraction_stats["arcs"]),
            ("Source polylines", extraction_stats["polylines"]),
            ("Tessellated curve segments", extraction_stats["tessellated_segments"]),
            ("Layers/styles", layer_count),
            ("DXF linetypes", ltype_count),
            ("Unsupported objects", sum(extraction_stats["unsupported"].values()))
        ])
        if bounds:
            rows.append(("Approximate symbol size", "{0:.1f} x {1:.1f} mm".format(
                bounds["width_ft"] * FEET_TO_MM,
                bounds["height_ft"] * FEET_TO_MM)))

    html = [u'<div style="font-family:Segoe UI,Arial,sans-serif;">']
    html.append(u'<h2>CAD → DETAIL ITEM WORKBENCH</h2>')
    html.append(u'<p><b>Version {0}</b> | The source project was not modified.</p>'.format(VERSION))
    html.append(u'<table style="border-collapse:collapse;width:100%;font-size:12px;">')
    for label, value in rows:
        html.append(u'<tr><th style="text-align:left;background:#eee;border:1px solid #ccc;padding:5px;">{0}</th><td style="border:1px solid #ccc;padding:5px;">{1}</td></tr>'.format(
            html_escape(label), html_escape(value)))
    html.append(u'</table>')

    if extraction_stats is not None and extraction_stats["unsupported"]:
        html.append(u'<h3>Unsupported fallback geometry</h3><ul>')
        for name, count in sorted(extraction_stats["unsupported"].items()):
            html.append(u'<li>{0}: {1}</li>'.format(html_escape(name), count))
        html.append(u'</ul>')

    html.append(u'<h3>Parametric frame — important behaviour</h3>')
    if frame_info:
        html.append(u'<p>{0}</p>'.format(html_escape(frame_info["note"])))
    html.append(u'<p><b>The imported CAD reference itself does not resize with these parameters.</b> The dimensions control the six MH reference planes only. To make traced native detail geometry flex, constrain/lock suitable curve endpoints and region boundaries to the reference planes. A complex spline network will need additional internal constraints or may need to be redrawn with simpler geometry.</p>')
    html.append(u'<p><b>Next:</b> Trace over the imported CAD reference using native Detail Lines, arcs and Filled Regions. Test the family by changing its parameters before relying on it in production. Remove the reference import before saving the finished library family.</p>')
    html.append(u'</div>')
    output.print_html(u"".join(html))


# -----------------------------------------------------------------------------
# Main
# -----------------------------------------------------------------------------

def main():
    doc = revit.doc
    uidoc = revit.uidoc
    uiapp = uidoc.Application if uidoc else None

    if doc is None or doc.IsFamilyDocument:
        forms.alert("Open a Revit project and run this button from a project view.",
                    title="CAD to Detail Item Workbench")
        return

    try:
        reference = uidoc.Selection.PickObject(
            ObjectType.Element,
            ImportedCadSelectionFilter(),
            "Pick ONE imported CAD symbol. Use TAB to cycle to a member inside a Detail Group. Press ESC to cancel.")
    except Exception:
        return

    import_instance = doc.GetElement(reference.ElementId)
    if import_instance is None or not isinstance(import_instance, ImportInstance):
        forms.alert("The selected element is not an imported CAD instance.",
                    title="CAD selection")
        return

    try:
        if import_instance.IsLinked:
            forms.alert("Linked CAD is not supported in this version. Pick an imported CAD instance instead.",
                        title="Linked CAD selected")
            return
    except Exception:
        pass

    source_view = get_source_view(doc, import_instance, uidoc)
    import_name = get_import_name(doc, import_instance)
    local_center = bbox_center_local(import_instance, source_view)
    group_id = get_group_id(import_instance)

    template_path = forms.pick_file(
        file_ext="rft",
        title="Select a Metric Detail Item family template (.rft)")
    if not template_path:
        return

    output_folder = forms.pick_folder(
        title="Choose the output folder for the generated Detail Item family")
    if not output_folder:
        return

    default_name = "DI_{0}_{1}".format(
        clean_name(import_name, 35), id_text(import_instance.Id))
    family_name = forms.ask_for_string(
        default=default_name,
        prompt="Name for the new Detail Item family:",
        title="Create Detail Item family")
    if not family_name:
        return
    family_name = clean_name(family_name, 100)

    scaling_mode = forms.CommandSwitchWindow.show(
        ["Uniform Scale", "Independent Width / Height"],
        message="Choose how the generated Detail Item's reference frame should flex.")
    if not scaling_mode:
        return

    output_path = os.path.join(output_folder, family_name + ".rfa")
    if os.path.exists(output_path):
        forms.alert(
            "A file with this name already exists:\n{0}\n\nChoose a different name. Existing families are never overwritten.".format(output_path),
            title="File already exists")
        return

    family_doc = None
    temp_dxf_path = None
    transfer_method = ""
    transfer_note = ""
    extraction_stats = None
    bounds = None
    layer_count = 0
    ltype_count = 0
    frame_info = None
    frame_error = ""
    import_extents = get_import_bbox_extents(import_instance, source_view)
    if import_extents:
        local_center = (import_extents["center_x"], import_extents["center_y"])

    try:
        family_doc = uiapp.Application.NewFamilyDocument(template_path)
        if family_doc is None:
            raise Exception("Revit could not create a family document from the selected template.")

        valid_template, category_name = validate_detail_item_template(family_doc)
        if not valid_template:
            raise Exception(
                "The selected template is not a Detail Item family template.\n"
                "Template category detected: {0}".format(category_name))

        family_view = get_family_detail_view(family_doc)
        if family_view is None:
            raise Exception("Could not find a usable 2D view in the new Detail Item family.")

        # First attempt: true Revit copy, which retains the original imported
        # CAD data and display more faithfully where supported.
        native_ok, native_note, copied_ids = try_native_copy(
            doc, import_instance, source_view, family_doc, family_view, local_center)

        if native_ok:
            transfer_method = "Native Revit view-to-view copy"
            transfer_note = native_note
        else:
            # Fallback: extract the embedded CAD geometry and package it into
            # a temporary DXF reference. No original DWG file is required.
            records, styles, extraction_stats, bounds = extract_import_geometry(
                doc, import_instance, source_view)

            if extraction_stats["limit_reached"]:
                raise Exception(
                    "The geometry safety limit was reached ({0} generated segments).\n"
                    "No family reference was imported. Try a simpler CAD symbol.".format(len(records)))
            if not records:
                raise Exception(
                    "The native Revit copy failed and no supported 2D curve geometry could be extracted.\n\n"
                    "Native copy error: {0}\n\n"
                    "The import may contain hatch/proxy/solid content that Revit does not expose as curves.".format(native_note))

            # If Revit did not provide a usable bounding box, use the extracted
            # curve extents to size the family reference frame.
            if not import_extents and bounds:
                import_extents = bounds

            temp_dir = tempfile.gettempdir()
            temp_dxf_path = os.path.join(
                temp_dir,
                "ModelHygiene_Trace_{0}_{1}.dxf".format(
                    id_text(import_instance.Id), os.getpid() if hasattr(os, "getpid") else "temp"))
            layer_count, ltype_count = write_dxf(temp_dxf_path, records, styles)
            imported_ref_id = import_dxf_reference(family_doc, family_view, temp_dxf_path)
            if not is_valid_id(imported_ref_id):
                raise Exception("The temporary DXF import completed but no imported reference ID was returned.")

            transfer_method = "Extracted geometry → temporary DXF → family import"
            transfer_note = "Native copy unavailable; the fallback tracing reference was imported successfully. Native copy detail: {0}".format(native_note)

        # The measured instance extents initialise a parametric reference frame.
        # This frame is intentionally a tracing/constraint scaffold: the CAD
        # reference and un-constrained native curves do not auto-scale.
        frame_width = import_extents.get("width_ft", 0.0) if import_extents else 0.0
        frame_height = import_extents.get("height_ft", 0.0) if import_extents else 0.0
        if frame_width <= MIN_SEGMENT_LENGTH or frame_height <= MIN_SEGMENT_LENGTH:
            if bounds:
                frame_width = bounds.get("width_ft", frame_width)
                frame_height = bounds.get("height_ft", frame_height)
        if frame_width > MIN_SEGMENT_LENGTH and frame_height > MIN_SEGMENT_LENGTH:
            frame_info, frame_error = add_parametric_frame_safe(
                family_doc, family_view, frame_width, frame_height, scaling_mode)
        else:
            frame_error = "Could not obtain reliable source CAD width/height from the import bounding box or extracted geometry."

        save_options = SaveAsOptions()
        save_options.OverwriteExistingFile = False
        family_doc.SaveAs(output_path, save_options)

        # Best-effort zoom to the transferred import in the family editor.
        try:
            active_uidoc = uiapp.ActiveUIDocument
            if active_uidoc and active_uidoc.Document.Equals(family_doc):
                if native_ok and copied_ids:
                    active_uidoc.ShowElements(copied_ids)
                elif not native_ok and is_valid_id(imported_ref_id):
                    active_uidoc.ShowElements(imported_ref_id)
        except Exception:
            pass

        output = script.get_output()
        output.set_title("CAD to Detail Item Workbench | {0}".format(family_name))
        report_html(
            output, doc, import_instance, import_name, source_view,
            family_name, output_path, transfer_method, transfer_note,
            extraction_stats, bounds, layer_count, ltype_count,
            frame_info, frame_error)

        extra_note = ""
        if not native_ok:
            extra_note = (
                "\n\nFallback used: temporary DXF generated from Revit-exposed curves. "
                "Hatches, text and proxy geometry may not be represented.")
        if group_id:
            extra_note += (
                "\n\nSource is a member of Detail Group ID {0}. The source group was not changed.".format(group_id))

        if frame_info:
            extra_note += (
                "\n\nParametric frame created: {0:.1f} x {1:.1f} mm. "
                "Parameters: {2}, {3}.".format(
                    frame_info["width_mm"], frame_info["height_mm"],
                    frame_info["width_parameter"], frame_info["height_parameter"]))
            extra_note += (
                "\nThe parameters drive the reference planes, NOT the imported CAD reference. "
                "Constrain your native traced geometry to the planes and flex-test before production use.")
        elif frame_error:
            extra_note += "\n\nParametric frame was not created: {0}".format(frame_error)

        forms.alert(
            "Detail Item family created.\n\n"
            "Transfer method: {0}\n"
            "Family: {1}\n\n"
            "Saved to:\n{2}\n\n"
            "The imported CAD reference is intentionally retained in the family for manual tracing. "
            "Trace it with native Detail Lines / Filled Regions, constrain suitable geometry to the MH reference planes, and remove the reference CAD before saving your finished library family."
            "{3}".format(transfer_method, family_name, output_path, extra_note),
            title="CAD reference transferred")

    except Exception as ex:
        error_text = traceback.format_exc()
        forms.alert(
            "The CAD reference could not be transferred into a Detail Item family.\n\n{0}\n\n"
            "The source project and selected CAD import were not modified.".format(as_text(ex)),
            title="CAD to Detail Item failed",
            expanded=error_text)

    finally:
        if temp_dxf_path and os.path.exists(temp_dxf_path):
            try:
                os.remove(temp_dxf_path)
            except Exception:
                # The DXF is only temporary; failure to delete it does not
                # affect the imported copy stored in the family document.
                pass


if __name__ == "__main__":
    main()
