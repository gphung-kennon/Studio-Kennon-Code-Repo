# -*- coding: UTF-8 -*-
"""Create colour-coded Filled Regions (active view) or View Filters
(view templates) for Parking elements grouped by their Type Mark parameter.
Supports picking colours via Windows ColorDialog, entering hex codes, or
choosing existing Filled Region types.
"""

import os
import re
import colorsys

import clr
clr.AddReference("System.Windows.Forms")
clr.AddReference("System.Drawing")
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")

import System
from System.Collections.Generic import List
from System.Drawing import Color as DrawingColor
from System.Windows import (
    GridLength,
    GridUnitType,
    HorizontalAlignment,
    Thickness,
    VerticalAlignment,
    Visibility,
    FontWeights,
)
from System.Windows import Controls
from System.Windows.Forms import ColorDialog, DialogResult
from System.Windows.Input import Cursors
from System.Windows.Media import Color as MediaColor, SolidColorBrush

from pyrevit import revit, DB, forms, script

output = script.get_output()
doc = revit.doc

if doc is None or doc.IsFamilyDocument or doc.IsReadOnly:
    forms.alert(
        "Please run this tool in an open, writable project document.",
        exitscript=True,
    )

HEX_6_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")
HEX_3_RE = re.compile(r"^#?([0-9a-fA-F]{3})$")
PARKING_FR_TAG = "StudioKennon_ParkingFilter"
AUTO_FR_LABEL = "<Auto from Colour>"


def natural_sort_key(text):
    """Sort strings with embedded numbers numerically (e.g. P2 before P10)."""
    parts = re.split(r"(\d+)", text)
    return [int(p) if p.isdigit() else p.lower() for p in parts]


def generate_colors(n):
    """Return n evenly-spaced (r, g, b) tuples around the HSV colour wheel."""
    if n <= 0:
        return []
    result = []
    for idx in range(n):
        hue = idx / float(n)
        r, g, b = colorsys.hsv_to_rgb(hue, 0.65, 0.95)
        result.append((int(round(r * 255)), int(round(g * 255)), int(round(b * 255))))
    return result


def rgb_to_hex(rgb):
    return "#{:02X}{:02X}{:02X}".format(rgb[0], rgb[1], rgb[2])


def parse_hex_color(text):
    """Parse #RRGGBB, RRGGBB, #RGB, or RGB into an (r, g, b) tuple, or None."""
    if not text:
        return None
    cleaned = text.strip()
    m6 = HEX_6_RE.match(cleaned)
    if m6:
        val = m6.group(1)
        return (int(val[0:2], 16), int(val[2:4], 16), int(val[4:6], 16))
    m3 = HEX_3_RE.match(cleaned)
    if m3:
        val = m3.group(1)
        return (
            int(val[0] * 2, 16),
            int(val[1] * 2, 16),
            int(val[2] * 2, 16),
        )
    return None


def make_brush(rgb):
    return SolidColorBrush(MediaColor.FromRgb(rgb[0], rgb[1], rgb[2]))


def find_solid_fill_pattern(document):
    solid_fill = None
    fallback = None
    for fp in DB.FilteredElementCollector(document).OfClass(DB.FillPatternElement):
        fill_pattern = fp.GetFillPattern()
        if fill_pattern.IsSolidFill:
            if fill_pattern.Target == DB.FillPatternTarget.Drafting:
                solid_fill = fp
                break
            elif fallback is None:
                fallback = fp
    return solid_fill or fallback


def find_invisible_line_style(document):
    for gs in DB.FilteredElementCollector(document).OfClass(DB.GraphicsStyle):
        try:
            if gs.Name == "<Invisible lines>":
                return gs
        except Exception:
            continue
    return None


# ---------------------------------------------------------------------------
# 1. Collect Parking types, placed counts, and existing FilledRegionTypes
# ---------------------------------------------------------------------------

parking_types = (
    DB.FilteredElementCollector(doc)
    .OfCategory(DB.BuiltInCategory.OST_Parking)
    .WhereElementIsElementType()
    .ToElements()
)

if not parking_types:
    forms.alert("No Parking family types found in this project.", exitscript=True)

placed_counts_by_type_id = {}
for inst in (
    DB.FilteredElementCollector(doc)
    .OfCategory(DB.BuiltInCategory.OST_Parking)
    .WhereElementIsNotElementType()
):
    tid = inst.GetTypeId()
    placed_counts_by_type_id[tid] = placed_counts_by_type_id.get(tid, 0) + 1

grouped_marks = {}  # key: upper(mark) -> dict
for pt in parking_types:
    param = pt.get_Parameter(DB.BuiltInParameter.ALL_MODEL_TYPE_MARK)
    if not param:
        continue
    raw_mark = param.AsString()
    if not raw_mark or not raw_mark.strip():
        continue

    mark = raw_mark.strip()
    key = mark.upper()
    if key not in grouped_marks:
        grouped_marks[key] = {
            "mark": mark,
            "type_names": [],
            "placed_count": 0,
        }

    entry = grouped_marks[key]
    family_name = getattr(pt, "FamilyName", "") or ""
    type_name = DB.Element.Name.GetValue(pt) or ""
    label = "{}: {}".format(family_name, type_name) if family_name else type_name
    if label and label not in entry["type_names"]:
        entry["type_names"].append(label)
    entry["placed_count"] += placed_counts_by_type_id.get(pt.Id, 0)

if not grouped_marks:
    forms.alert(
        "No Parking types with a Type Mark value were found in this project.",
        exitscript=True,
    )

entries = sorted(grouped_marks.values(), key=lambda e: natural_sort_key(e["mark"]))
has_any_placed = any(e["placed_count"] > 0 for e in entries)

existing_fr_types = sorted(
    DB.FilteredElementCollector(doc).OfClass(DB.FilledRegionType).ToElements(),
    key=lambda t: (DB.Element.Name.GetValue(t) or "").lower(),
)
fr_type_by_name = {}
fr_type_names = [AUTO_FR_LABEL]
for frt in existing_fr_types:
    name = DB.Element.Name.GetValue(frt)
    if name and name not in fr_type_by_name:
        fr_type_by_name[name] = frt
        fr_type_names.append(name)

# ---------------------------------------------------------------------------
# 2. WPF Dialog for selecting mode, Type Marks, colours/hex, or existing FR
# ---------------------------------------------------------------------------

DEFAULT_BORDER = SolidColorBrush(MediaColor.FromRgb(209, 213, 219))
ERROR_BORDER = SolidColorBrush(MediaColor.FromRgb(220, 38, 38))
SUBTLE_TEXT = SolidColorBrush(MediaColor.FromRgb(107, 114, 128))
ROW_BORDER = SolidColorBrush(MediaColor.FromRgb(243, 244, 246))


class ParkingColorDialog(forms.WPFWindow):
    def __init__(self, xaml_path, mark_entries, default_placed_only, fr_names):
        forms.WPFWindow.__init__(self, xaml_path)
        self.mark_entries = mark_entries
        self.fr_names = fr_names
        self.rows = []
        self.confirmed = False
        self.mode = "filled_regions"
        self.selected_items = []  # list of (mark, (r, g, b), chosen_fr_name)
        self.filter_prefix = "Parking - "
        self.color_lines = False
        self.transparency = 60
        self.replace_existing = True

        self._build_rows(default_placed_only)

        self.rb_filled_regions.Checked += self._on_mode_changed
        self.rb_view_filters.Checked += self._on_mode_changed
        self.btn_select_all.Click += self._on_select_all
        self.btn_select_none.Click += self._on_select_none
        self.btn_select_placed.Click += self._on_select_placed
        self.btn_auto_colors.Click += self._on_auto_colors
        self.btn_cancel.Click += self._on_cancel
        self.btn_apply.Click += self._on_apply

        self._sync_mode_ui()

    def _build_rows(self, default_placed_only):
        default_colors = generate_colors(len(self.mark_entries))
        for entry, rgb in zip(self.mark_entries, default_colors):
            row_data = self._create_row(entry, rgb, default_placed_only)
            self.rows.append(row_data)
            self.rows_panel.Children.Add(row_data["container"])

    def _create_row(self, entry, rgb, default_placed_only):
        grid = Controls.Grid()
        grid.Margin = Thickness(2, 3, 2, 3)

        col_chk = Controls.ColumnDefinition()
        col_chk.Width = GridLength(26, GridUnitType.Pixel)
        col_info = Controls.ColumnDefinition()
        col_info.Width = GridLength(1, GridUnitType.Star)
        col_swatch = Controls.ColumnDefinition()
        col_swatch.Width = GridLength(46, GridUnitType.Pixel)
        col_hex = Controls.ColumnDefinition()
        col_hex.Width = GridLength(90, GridUnitType.Pixel)
        col_fr = Controls.ColumnDefinition()
        col_fr.Width = GridLength(165, GridUnitType.Pixel)

        grid.ColumnDefinitions.Add(col_chk)
        grid.ColumnDefinitions.Add(col_info)
        grid.ColumnDefinitions.Add(col_swatch)
        grid.ColumnDefinitions.Add(col_hex)
        grid.ColumnDefinitions.Add(col_fr)

        chk = Controls.CheckBox()
        chk.IsChecked = (entry["placed_count"] > 0) if default_placed_only else True
        chk.VerticalAlignment = VerticalAlignment.Center
        Controls.Grid.SetColumn(chk, 0)
        grid.Children.Add(chk)

        info_panel = Controls.StackPanel()
        info_panel.VerticalAlignment = VerticalAlignment.Center
        info_panel.Margin = Thickness(4, 0, 8, 0)

        lbl_mark = Controls.TextBlock()
        lbl_mark.Text = entry["mark"]
        lbl_mark.FontSize = 13
        lbl_mark.FontWeight = FontWeights.SemiBold
        info_panel.Children.Add(lbl_mark)

        placed = entry["placed_count"]
        type_preview = ", ".join(entry["type_names"][:2])
        if len(entry["type_names"]) > 2:
            type_preview += " (+{} more)".format(len(entry["type_names"]) - 2)
        subtitle = "{} placed  |  {}".format(placed, type_preview)

        lbl_sub = Controls.TextBlock()
        lbl_sub.Text = subtitle
        lbl_sub.FontSize = 11
        lbl_sub.Foreground = SUBTLE_TEXT
        lbl_sub.TextTrimming = System.Windows.TextTrimming.CharacterEllipsis
        lbl_sub.ToolTip = "\n".join(entry["type_names"])
        info_panel.Children.Add(lbl_sub)

        Controls.Grid.SetColumn(info_panel, 1)
        grid.Children.Add(info_panel)

        btn_swatch = Controls.Button()
        btn_swatch.Width = 36
        btn_swatch.Height = 26
        btn_swatch.Background = make_brush(rgb)
        btn_swatch.BorderBrush = DEFAULT_BORDER
        btn_swatch.BorderThickness = Thickness(1)
        btn_swatch.Cursor = Cursors.Hand
        btn_swatch.ToolTip = "Click to pick a colour"
        btn_swatch.VerticalAlignment = VerticalAlignment.Center
        btn_swatch.HorizontalAlignment = HorizontalAlignment.Center
        Controls.Grid.SetColumn(btn_swatch, 2)
        grid.Children.Add(btn_swatch)

        txt_hex = Controls.TextBox()
        txt_hex.Text = rgb_to_hex(rgb)
        txt_hex.Height = 26
        txt_hex.Padding = Thickness(6, 0, 6, 0)
        txt_hex.VerticalContentAlignment = VerticalAlignment.Center
        txt_hex.BorderBrush = DEFAULT_BORDER
        txt_hex.BorderThickness = Thickness(1)
        txt_hex.VerticalAlignment = VerticalAlignment.Center
        txt_hex.Margin = Thickness(0, 0, 6, 0)
        txt_hex.ToolTip = "Enter hex colour (e.g. #3A86FF)"
        Controls.Grid.SetColumn(txt_hex, 3)
        grid.Children.Add(txt_hex)

        cmb_fr = Controls.ComboBox()
        cmb_fr.Height = 26
        cmb_fr.VerticalAlignment = VerticalAlignment.Center
        cmb_fr.VerticalContentAlignment = VerticalAlignment.Center
        cmb_fr.ToolTip = "Choose an existing Filled Region type or create one from colour"
        for name in self.fr_names:
            cmb_fr.Items.Add(name)
        cmb_fr.SelectedIndex = 0
        Controls.Grid.SetColumn(cmb_fr, 4)
        grid.Children.Add(cmb_fr)

        border = Controls.Border()
        border.BorderBrush = ROW_BORDER
        border.BorderThickness = Thickness(0, 0, 0, 1)
        border.Padding = Thickness(2, 4, 2, 4)
        border.Child = grid

        row_state = {
            "entry": entry,
            "rgb": rgb,
            "chk": chk,
            "btn_swatch": btn_swatch,
            "txt_hex": txt_hex,
            "cmb_fr": cmb_fr,
            "container": border,
        }

        def on_swatch_click(sender, args, state=row_state):
            dlg = ColorDialog()
            dlg.AllowFullOpen = True
            dlg.FullOpen = True
            r, g, b = state["rgb"]
            dlg.Color = DrawingColor.FromArgb(r, g, b)
            if dlg.ShowDialog() == DialogResult.OK:
                picked = (dlg.Color.R, dlg.Color.G, dlg.Color.B)
                state["txt_hex"].Text = rgb_to_hex(picked)

        def on_hex_changed(sender, args, state=row_state):
            parsed = parse_hex_color(state["txt_hex"].Text)
            if parsed is not None:
                state["rgb"] = parsed
                state["btn_swatch"].Background = make_brush(parsed)
                state["txt_hex"].BorderBrush = DEFAULT_BORDER
            else:
                state["txt_hex"].BorderBrush = ERROR_BORDER

        def on_fr_changed(sender, args, state=row_state):
            is_auto = state["cmb_fr"].SelectedItem == AUTO_FR_LABEL
            state["btn_swatch"].IsEnabled = is_auto
            state["txt_hex"].IsEnabled = is_auto

        btn_swatch.Click += on_swatch_click
        txt_hex.TextChanged += on_hex_changed
        cmb_fr.SelectionChanged += on_fr_changed

        return row_state

    def _on_mode_changed(self, sender, args):
        self._sync_mode_ui()

    def _sync_mode_ui(self):
        is_fr = bool(self.rb_filled_regions.IsChecked)
        self.panel_fr_options.Visibility = (
            Visibility.Visible if is_fr else Visibility.Collapsed
        )
        self.chk_color_lines.Visibility = (
            Visibility.Collapsed if is_fr else Visibility.Visible
        )
        self.btn_apply.Content = (
            "Create Filled Regions" if is_fr else "Next: Select View Templates"
        )
        for row in self.rows:
            row["cmb_fr"].Visibility = (
                Visibility.Visible if is_fr else Visibility.Collapsed
            )
            if is_fr:
                is_auto = row["cmb_fr"].SelectedItem == AUTO_FR_LABEL
                row["btn_swatch"].IsEnabled = is_auto
                row["txt_hex"].IsEnabled = is_auto
            else:
                row["btn_swatch"].IsEnabled = True
                row["txt_hex"].IsEnabled = True

    def _on_select_all(self, sender, args):
        for row in self.rows:
            row["chk"].IsChecked = True

    def _on_select_none(self, sender, args):
        for row in self.rows:
            row["chk"].IsChecked = False

    def _on_select_placed(self, sender, args):
        for row in self.rows:
            row["chk"].IsChecked = row["entry"]["placed_count"] > 0

    def _on_auto_colors(self, sender, args):
        colors = generate_colors(len(self.rows))
        for row, rgb in zip(self.rows, colors):
            row["txt_hex"].Text = rgb_to_hex(rgb)

    def _on_cancel(self, sender, args):
        self.confirmed = False
        self.Close()

    def _on_apply(self, sender, args):
        is_fr = bool(self.rb_filled_regions.IsChecked)
        transparency = 60
        if is_fr:
            try:
                transparency = int(self.txt_transparency.Text.strip())
                if transparency < 0 or transparency > 100:
                    raise ValueError()
            except Exception:
                forms.alert(
                    "Transparency must be a whole number between 0 and 100.",
                    title="Invalid Transparency",
                )
                return

        chosen = []
        invalid_marks = []
        for row in self.rows:
            if not row["chk"].IsChecked:
                continue
            fr_choice = row["cmb_fr"].SelectedItem if is_fr else AUTO_FR_LABEL
            if fr_choice == AUTO_FR_LABEL:
                parsed = parse_hex_color(row["txt_hex"].Text)
                if parsed is None:
                    invalid_marks.append(row["entry"]["mark"])
                    continue
                chosen.append((row["entry"]["mark"], parsed, None))
            else:
                chosen.append((row["entry"]["mark"], row["rgb"], fr_choice))

        if invalid_marks:
            forms.alert(
                "Invalid hex colour for Type Mark(s): {}\n\n"
                "Please enter a valid 6-digit or 3-digit hex code (e.g. #3A86FF).".format(
                    ", ".join(invalid_marks)
                ),
                title="Invalid Hex Colour",
            )
            return

        if not chosen:
            forms.alert(
                "Please select at least one Type Mark.",
                title="Nothing Selected",
            )
            return

        self.mode = "filled_regions" if is_fr else "view_filters"
        self.selected_items = chosen
        self.filter_prefix = self.txt_prefix.Text or ""
        self.color_lines = bool(self.chk_color_lines.IsChecked)
        self.transparency = transparency
        self.replace_existing = bool(self.chk_replace_existing.IsChecked)
        self.confirmed = True
        self.Close()


xaml_file = os.path.join(os.path.dirname(__file__), "ui.xaml")
dialog = ParkingColorDialog(xaml_file, entries, has_any_placed, fr_type_names)
dialog.ShowDialog()

if not dialog.confirmed:
    script.exit()

selected_items = dialog.selected_items
filter_prefix = dialog.filter_prefix

# ---------------------------------------------------------------------------
# MODE A: Filled Regions in Active View
# ---------------------------------------------------------------------------

if dialog.mode == "filled_regions":
    active_view = doc.ActiveView
    valid_view_types = (
        DB.ViewType.FloorPlan,
        DB.ViewType.CeilingPlan,
        DB.ViewType.EngineeringPlan,
        DB.ViewType.AreaPlan,
        DB.ViewType.Detail,
        DB.ViewType.DraftingView,
        DB.ViewType.Section,
        DB.ViewType.Elevation,
    )
    if active_view is None or active_view.IsTemplate or active_view.ViewType not in valid_view_types:
        forms.alert(
            "Please open a Floor Plan or 2D view (not a Sheet, 3D View, or Schedule) "
            "before creating Filled Regions.",
            exitscript=True,
        )

    if not existing_fr_types:
        forms.alert(
            "No Filled Region types exist in this project to duplicate.",
            exitscript=True,
        )

    solid_fill = find_solid_fill_pattern(doc)
    if solid_fill is None:
        forms.alert(
            "Could not find a Solid Fill pattern in this project.",
            exitscript=True,
        )

    selected_mark_map = {}  # upper(mark) -> (mark, rgb, existing_fr_name)
    for mark, rgb, existing_fr_name in selected_items:
        selected_mark_map[mark.upper()] = (mark, rgb, existing_fr_name)

    view_parking = (
        DB.FilteredElementCollector(doc, active_view.Id)
        .OfCategory(DB.BuiltInCategory.OST_Parking)
        .WhereElementIsNotElementType()
        .ToElements()
    )

    if not view_parking:
        forms.alert(
            "No Parking elements are visible in the active view '{}'.".format(
                active_view.Name
            ),
            exitscript=True,
        )

    # Determine view plane Z so every CurveLoop is strictly planar
    if active_view.SketchPlane is not None:
        plane_z = active_view.SketchPlane.GetPlane().Origin.Z
    elif active_view.GenLevel is not None:
        plane_z = active_view.GenLevel.Elevation
    else:
        plane_z = 0.0

    # Cache local XY bounds per FamilySymbol (TypeId) for fast 500+ stall processing
    local_bounds_cache = {}
    type_mark_cache = {}
    geom_opts = DB.Options()
    view_geom_opts = DB.Options()
    view_geom_opts.View = active_view

    def get_type_mark_for_type_id(type_id):
        if type_id in type_mark_cache:
            return type_mark_cache[type_id]
        sym = doc.GetElement(type_id)
        mark_val = None
        if sym is not None:
            p = sym.get_Parameter(DB.BuiltInParameter.ALL_MODEL_TYPE_MARK)
            if p:
                raw = p.AsString()
                if raw and raw.strip():
                    mark_val = raw.strip()
        type_mark_cache[type_id] = mark_val
        return mark_val

    def _valid_xy_bbox(bbox):
        if bbox is None:
            return None
        dx = bbox.Max.X - bbox.Min.X
        dy = bbox.Max.Y - bbox.Min.Y
        if 1e-4 < dx < 1000.0 and 1e-4 < dy < 1000.0:
            return (bbox.Min.X, bbox.Min.Y, bbox.Max.X, bbox.Max.Y)
        return None

    def get_local_xy_bounds(inst, type_id):
        if type_id in local_bounds_cache:
            return local_bounds_cache[type_id]
        bounds = None
        source = "none"
        try:
            orig = inst.GetOriginalGeometry(geom_opts)
            if orig is not None:
                bounds = _valid_xy_bbox(orig.GetBoundingBox())
                if bounds is not None:
                    source = "orig_geom"
        except Exception:
            bounds = None

        if bounds is None:
            try:
                vgeom = inst.get_Geometry(view_geom_opts)
                if vgeom is not None:
                    for gobj in vgeom:
                        if isinstance(gobj, DB.GeometryInstance):
                            sgeom = gobj.GetSymbolGeometry()
                            if sgeom is not None:
                                bounds = _valid_xy_bbox(sgeom.GetBoundingBox())
                                if bounds is not None:
                                    source = "symbol_geom"
                                    break
            except Exception:
                bounds = None

        result = (bounds, source)
        local_bounds_cache[type_id] = result
        return result

    short_tol = max(doc.Application.ShortCurveTolerance * 2.0, 0.005)

    def _make_rect_loop(pts):
        flat = [DB.XYZ(p.X, p.Y, plane_z) for p in pts]
        loop = DB.CurveLoop()
        for i in range(4):
            p1 = flat[i]
            p2 = flat[(i + 1) % 4]
            if p1.DistanceTo(p2) < short_tol:
                return None
            loop.Append(DB.Line.CreateBound(p1, p2))
        return loop

    def build_stall_loop(inst):
        trf = inst.GetTransform()
        bx = DB.XYZ(trf.BasisX.X, trf.BasisX.Y, 0.0)
        if bx.GetLength() < 1e-4:
            bx = DB.XYZ.BasisX
        else:
            bx = bx.Normalize()
        # Guarantee strictly orthonormal 2D basis
        by = DB.XYZ(-bx.Y, bx.X, 0.0)
        origin = DB.XYZ(trf.Origin.X, trf.Origin.Y, 0.0)

        min_u = min_v = float("inf")
        max_u = max_v = float("-inf")
        source = "inst_geom"
        try:
            vgeom = inst.get_Geometry(view_geom_opts)
            if vgeom is not None:
                for gobj in vgeom:
                    if isinstance(gobj, DB.GeometryInstance):
                        igeom = gobj.GetInstanceGeometry()
                        if igeom is not None:
                            for sub in igeom:
                                pts_to_check = []
                                if isinstance(sub, DB.Curve):
                                    pts_to_check.append(sub.GetEndPoint(0))
                                    pts_to_check.append(sub.GetEndPoint(1))
                                elif isinstance(sub, DB.PolyLine):
                                    for cp in sub.GetCoordinates():
                                        pts_to_check.append(cp)
                                elif hasattr(sub, "GetBoundingBox"):
                                    sb = sub.GetBoundingBox()
                                    if sb is not None:
                                        pts_to_check.append(sb.Min)
                                        pts_to_check.append(sb.Max)
                                for p in pts_to_check:
                                    rel = DB.XYZ(p.X - origin.X, p.Y - origin.Y, 0.0)
                                    u = rel.DotProduct(bx)
                                    v = rel.DotProduct(by)
                                    if u < min_u:
                                        min_u = u
                                    if u > max_u:
                                        max_u = u
                                    if v < min_v:
                                        min_v = v
                                    if v > max_v:
                                        max_v = v
        except Exception:
            pass

        if min_u < max_u and min_v < max_v and (max_u - min_u) > short_tol and (max_v - min_v) > short_tol:
            pts = [
                origin + bx * min_u + by * min_v,
                origin + bx * max_u + by * min_v,
                origin + bx * max_u + by * max_v,
                origin + bx * min_u + by * max_v,
            ]
            loop = _make_rect_loop(pts)
            if loop is not None:
                return loop, source

        source = "view_bbox"
        bbox = inst.get_BoundingBox(active_view)
        if bbox is None:
            return None, source
        pts = [
            DB.XYZ(bbox.Min.X, bbox.Min.Y, plane_z),
            DB.XYZ(bbox.Max.X, bbox.Min.Y, plane_z),
            DB.XYZ(bbox.Max.X, bbox.Max.Y, plane_z),
            DB.XYZ(bbox.Min.X, bbox.Max.Y, plane_z),
        ]
        return _make_rect_loop(pts), source

    stalls_to_fill = []  # (mark_upper, CurveLoop, inst, source)
    skipped_count = 0
    for inst in view_parking:
        mark_val = get_type_mark_for_type_id(inst.GetTypeId())
        if not mark_val or mark_val.upper() not in selected_mark_map:
            continue
        loop, source = build_stall_loop(inst)
        if loop is None:
            skipped_count += 1
            continue
        stalls_to_fill.append((mark_val.upper(), loop, inst, source))

    if not stalls_to_fill:
        forms.alert(
            "No parking stalls matching the selected Type Marks were found in '{}'.".format(
                active_view.Name
            ),
            exitscript=True,
        )

    invisible_style = find_invisible_line_style(doc)
    base_fr_type = existing_fr_types[0]

    t_fr = DB.Transaction(doc, "Create parking filled regions")
    t_fr.Start()
    try:
        removed_count = 0
        if dialog.replace_existing:
            to_delete = List[DB.ElementId]()
            for old_fr in (
                DB.FilteredElementCollector(doc, active_view.Id)
                .OfClass(DB.FilledRegion)
            ):
                cp = old_fr.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
                if cp and cp.AsString() == PARKING_FR_TAG:
                    to_delete.Add(old_fr.Id)
            if to_delete.Count > 0:
                doc.Delete(to_delete)
                removed_count = to_delete.Count

        # Resolve or create FilledRegionType for each selected Type Mark
        resolved_fr_types = {}  # upper(mark) -> (FilledRegionType, name)
        for mark, rgb, existing_name in selected_items:
            if existing_name is not None:
                frt = fr_type_by_name[existing_name]
                resolved_fr_types[mark.upper()] = (frt, existing_name)
            else:
                target_name = "{}{}".format(filter_prefix, mark)
                frt = fr_type_by_name.get(target_name)
                if frt is None:
                    frt = base_fr_type.Duplicate(target_name)
                    fr_type_by_name[target_name] = frt
                db_color = DB.Color(rgb[0], rgb[1], rgb[2])
                frt.ForegroundPatternId = solid_fill.Id
                frt.ForegroundPatternColor = db_color
                frt.BackgroundPatternId = DB.ElementId.InvalidElementId
                frt.IsMasking = False
                resolved_fr_types[mark.upper()] = (frt, target_name)

        ogs_trans = None
        if dialog.transparency > 0:
            ogs_trans = DB.OverrideGraphicSettings()
            ogs_trans.SetSurfaceTransparency(dialog.transparency)

        created_counts = {}
        created_ids = List[DB.ElementId]()
        diag_samples = []
        failed_stalls = []
        for mark_upper, loop, inst, source in stalls_to_fill:
            frt, fr_name = resolved_fr_types[mark_upper]
            fr = None
            used_source = source
            try:
                loops = List[DB.CurveLoop]()
                loops.Add(loop)
                fr = DB.FilledRegion.Create(doc, frt.Id, active_view.Id, loops)
            except Exception as first_err:
                # Fallback to axis-aligned view bounding box if oriented loop failed
                bbox = inst.get_BoundingBox(active_view)
                if bbox is not None:
                    fb_pts = [
                        DB.XYZ(bbox.Min.X, bbox.Min.Y, plane_z),
                        DB.XYZ(bbox.Max.X, bbox.Min.Y, plane_z),
                        DB.XYZ(bbox.Max.X, bbox.Max.Y, plane_z),
                        DB.XYZ(bbox.Min.X, bbox.Max.Y, plane_z),
                    ]
                    fb_loop = _make_rect_loop(fb_pts)
                    if fb_loop is not None:
                        try:
                            loops = List[DB.CurveLoop]()
                            loops.Add(fb_loop)
                            fr = DB.FilledRegion.Create(doc, frt.Id, active_view.Id, loops)
                            used_source = "view_bbox_fallback"
                        except Exception as second_err:
                            failed_stalls.append((inst.Id, str(second_err)))
                    else:
                        failed_stalls.append((inst.Id, "fallback loop too small"))
                else:
                    failed_stalls.append((inst.Id, str(first_err)))

            if fr is None:
                continue

            cp = fr.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
            if cp and not cp.IsReadOnly:
                cp.Set(PARKING_FR_TAG)
            if invisible_style is not None:
                fr.SetLineStyleId(invisible_style.Id)
            if ogs_trans is not None:
                active_view.SetElementOverrides(fr.Id, ogs_trans)
            created_ids.Add(fr.Id)
            created_counts[mark_upper] = created_counts.get(mark_upper, 0) + 1
            if len(diag_samples) < 5:
                diag_samples.append((fr, frt, inst, used_source))

        commit_status = t_fr.Commit()
    except Exception as ex:
        t_fr.RollBack()
        forms.alert(
            "Failed creating parking filled regions:\n{}".format(ex),
            exitscript=True,
        )

    still_exists = sum(1 for eid in created_ids if doc.GetElement(eid) is not None)

    try:
        revit.uidoc.Selection.SetElementIds(created_ids)
    except Exception:
        pass

    detail_cat_id = DB.ElementId(DB.BuiltInCategory.OST_DetailComponents)
    detail_hidden = False
    try:
        detail_hidden = active_view.GetCategoryHidden(detail_cat_id)
    except Exception:
        pass

    output.print_md("### Parking Filled Regions Created")
    output.print_md("**Active View:** {}".format(active_view.Name))
    if detail_hidden:
        output.print_md(
            "**WARNING:** **Detail Items** (`OST_DetailComponents`) is **hidden** "
            "in `{}` (or its View Template). Turn on Detail Items in Visibility/Graphics (`VV`) to see the filled regions.".format(
                active_view.Name
            )
        )
    if removed_count:
        output.print_md("**Replaced previous regions:** {}".format(removed_count))
    if skipped_count:
        output.print_md("**Skipped (degenerate geometry):** {}".format(skipped_count))
    if failed_stalls:
        output.print_md("**Failed stalls:** {}".format(len(failed_stalls)))
        for fid, err in failed_stalls[:5]:
            output.print_md("- `{}`: {}".format(fid, err))
    output.print_md("| Type Mark | Filled Region Type | Stalls Filled | Colour |")
    output.print_md("|---|---|---|---|")
    for mark, rgb, existing_name in selected_items:
        count = created_counts.get(mark.upper(), 0)
        _frt, fr_name = resolved_fr_types[mark.upper()]
        col_str = "Existing type" if existing_name else "`{}`".format(rgb_to_hex(rgb))
        output.print_md("| {} | {} | {} | {} |".format(mark, fr_name, count, col_str))

    output.print_md("---")
    output.print_md("### Diagnostics")
    sf_target = solid_fill.GetFillPattern().Target if solid_fill else "N/A"
    output.print_md(
        "- **Doc:** `{}` | **Commit Status:** `{}` | **Elements Existing Post-Commit:** `{}/{}`".format(
            doc.Title, commit_status, still_exists, created_ids.Count
        )
    )
    output.print_md(
        "- **ViewType:** `{}` | **Plane Z:** `{:.1f} mm` | **Detail Items Hidden:** `{}` | **Solid Fill:** `{}` (`{}`) | **Invisible Line:** `{}`".format(
            active_view.ViewType,
            plane_z * 304.8,
            detail_hidden,
            solid_fill.Name if solid_fill else "None",
            sf_target,
            invisible_style.Name if invisible_style else "None",
        )
    )
    if diag_samples:
        output.print_md("| FR Id | Source | IsHidden | FG Pattern | FG Color | Masking | Stall BBox (mm) | FR BBox (mm) |")
        output.print_md("|---|---|---|---|---|---|---|---|")
        for fr, frt, inst, source in diag_samples:
            sb = inst.get_BoundingBox(active_view)
            fb = fr.get_BoundingBox(active_view)
            sb_txt = (
                "({:.0f},{:.0f})->({:.0f},{:.0f})".format(
                    sb.Min.X * 304.8, sb.Min.Y * 304.8, sb.Max.X * 304.8, sb.Max.Y * 304.8
                )
                if sb
                else "None"
            )
            fb_txt = (
                "({:.0f},{:.0f})->({:.0f},{:.0f})".format(
                    fb.Min.X * 304.8, fb.Min.Y * 304.8, fb.Max.X * 304.8, fb.Max.Y * 304.8
                )
                if fb
                else "None"
            )
            fg_pat = doc.GetElement(frt.ForegroundPatternId)
            fg_name = fg_pat.Name if fg_pat else "None"
            fc = frt.ForegroundPatternColor
            fc_txt = "{},{},{}".format(fc.Red, fc.Green, fc.Blue) if fc and fc.IsValid else "Invalid"
            output.print_md(
                "| {} | `{}` | {} | `{}` | {} | {} | {} | {} |".format(
                    fr.Id.IntegerValue if hasattr(fr.Id, "IntegerValue") else fr.Id.Value,
                    source,
                    fr.IsHidden(active_view),
                    fg_name,
                    fc_txt,
                    frt.IsMasking,
                    sb_txt,
                    fb_txt,
                )
            )

else:
    # -----------------------------------------------------------------------
    # MODE B: View Filters applied to View Templates
    # -----------------------------------------------------------------------

    color_map = {}
    for mark, rgb, _fr_name in selected_items:
        color_map[mark] = DB.Color(rgb[0], rgb[1], rgb[2])

    parking_cat_ids = List[DB.ElementId]()
    parking_cat_ids.Add(DB.ElementId(DB.BuiltInCategory.OST_Parking))
    mark_param_id = DB.ElementId(DB.BuiltInParameter.ALL_MODEL_TYPE_MARK)

    existing_filters = {
        f.Name.lower(): f
        for f in DB.FilteredElementCollector(doc).OfClass(DB.ParameterFilterElement)
    }

    created_filters = []  # (mark, ParameterFilterElement)

    t = DB.Transaction(doc, "Create parking view filters")
    t.Start()
    try:
        for mark, _rgb, _fr_name in selected_items:
            filter_name = "{}{}".format(filter_prefix, mark)
            pfe = existing_filters.get(filter_name.lower())
            if pfe is None:
                rule = DB.ParameterFilterRuleFactory.CreateEqualsRule(
                    mark_param_id, mark
                )
                elem_filter = DB.ElementParameterFilter(rule)
                pfe = DB.ParameterFilterElement.Create(
                    doc, filter_name, parking_cat_ids, elem_filter
                )
                existing_filters[filter_name.lower()] = pfe
            created_filters.append((mark, pfe))
        t.Commit()
    except Exception as ex:
        t.RollBack()
        forms.alert("Failed creating parking filters:\n{}".format(ex), exitscript=True)

    templates = [
        v for v in DB.FilteredElementCollector(doc).OfClass(DB.View) if v.IsTemplate
    ]

    if not templates:
        forms.alert(
            "Filters were created, but no View Templates were found in this project.",
            exitscript=True,
        )

    selected_templates = forms.SelectFromList.show(
        sorted(templates, key=lambda v: v.Name),
        name_attr="Name",
        title="Select View Template(s) to apply the parking filters to",
        multiselect=True,
    )

    if not selected_templates:
        script.exit()

    t2 = DB.Transaction(doc, "Apply parking filters to view template(s)")
    t2.Start()
    try:
        solid_fill = find_solid_fill_pattern(doc)
        if not solid_fill:
            output.print_md(
                "**Warning:** no solid fill pattern found in this document — "
                "background fills were not applied."
            )

        for view in selected_templates:
            view_filter_ids = set(view.GetFilters())
            for mark, pfe in created_filters:
                fid = pfe.Id
                if fid not in view_filter_ids:
                    view.AddFilter(fid)
                    view_filter_ids.add(fid)

                ogs = DB.OverrideGraphicSettings()
                color = color_map[mark]

                if dialog.color_lines:
                    ogs.SetProjectionLineColor(color)
                    ogs.SetCutLineColor(color)

                if solid_fill:
                    ogs.SetSurfaceBackgroundPatternId(solid_fill.Id)
                    ogs.SetSurfaceBackgroundPatternColor(color)
                    ogs.SetCutBackgroundPatternId(solid_fill.Id)
                    ogs.SetCutBackgroundPatternColor(color)

                view.SetFilterOverrides(fid, ogs)

        t2.Commit()
    except Exception as ex:
        t2.RollBack()
        forms.alert(
            "Failed applying filters to view template(s):\n{}".format(ex),
            exitscript=True,
        )

    output.print_md("### Parking Type Mark filters created/applied")
    output.print_md("**Applied to:** " + ", ".join(v.Name for v in selected_templates))
    output.print_md("| Filter Name | Type Mark | Hex | RGB |")
    output.print_md("|---|---|---|---|")
    for mark, pfe in created_filters:
        c = color_map[mark]
        hex_str = rgb_to_hex((c.Red, c.Green, c.Blue))
        output.print_md(
            "| {} | {} | `{}` | {}, {}, {} |".format(
                pfe.Name, mark, hex_str, c.Red, c.Green, c.Blue
            )
        )
