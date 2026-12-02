# -*- coding: UTF-8 -*-
"""Create colour-coded view filters for ceilings grouped by their
Height Offset From Level value, and apply them to selected View Templates.

Supports a close-height contrast threshold (default 5 mm) so nearby
heights (e.g. 2700 / 2702 / 2704 mm) receive high-contrast colours
for QA, and lets you choose between fill-only or fill + line overrides.
"""

import colorsys

from System.Collections.Generic import List
from pyrevit import revit, DB, forms, script

output = script.get_output()
doc = revit.doc

if doc is None or doc.IsFamilyDocument or doc.IsReadOnly:
    forms.alert(
        "Please run this tool in an open, writable project document.",
        exitscript=True,
    )

MM_PER_FT = 304.8
# Tolerance so floating-point noise doesn't split one real height into two
# separate filters (+/-0.5 mm).
EPSILON_FT = 0.5 / MM_PER_FT
CEILING_HEIGHT_PARAM = DB.BuiltInParameter.CEILING_HEIGHTABOVELEVEL_PARAM

# ---------------------------------------------------------------------------
# 1. Collect distinct ceiling heights (rounded to the nearest whole mm)
# ---------------------------------------------------------------------------

ceilings = (
    DB.FilteredElementCollector(doc)
    .OfCategory(DB.BuiltInCategory.OST_Ceilings)
    .WhereElementIsNotElementType()
    .ToElements()
)

if not ceilings:
    forms.alert("No ceilings found in this project.", exitscript=True)

heights_mm = set()
for c in ceilings:
    p = c.get_Parameter(CEILING_HEIGHT_PARAM)
    if p and p.HasValue:
        heights_mm.add(int(round(p.AsDouble() * MM_PER_FT)))

if not heights_mm:
    forms.alert(
        "No ceilings with a Height Offset From Level value were found.",
        exitscript=True,
    )

sorted_heights = sorted(heights_mm)

# ---------------------------------------------------------------------------
# 2. Ask for close-height contrast threshold and override style
# ---------------------------------------------------------------------------

threshold_text = forms.ask_for_string(
    default="5",
    prompt=(
        "Heights within this many millimetres receive high-contrast colours\n"
        "together so small differences are easy to spot.\n"
        "Enter 0 for standard evenly spaced colours."
    ),
    title="Ceiling Height Contrast Threshold (mm)",
)

if threshold_text is None:
    script.exit()

try:
    contrast_threshold_mm = float(threshold_text.strip())
except (ValueError, AttributeError):
    forms.alert(
        "Contrast threshold must be a number in millimetres.",
        exitscript=True,
    )

if contrast_threshold_mm < 0:
    forms.alert("Contrast threshold cannot be negative.", exitscript=True)

override_mode = forms.CommandSwitchWindow.show(
    ["Fill only (keep linework clear)", "Fill + line colours"],
    message="Choose how ceiling filter colours should be applied:",
)

if not override_mode:
    script.exit()

color_lines = override_mode == "Fill + line colours"

# ---------------------------------------------------------------------------
# 3. Generate colours (with optional high-contrast clusters for nearby heights)
# ---------------------------------------------------------------------------


def generate_colors(n):
    colors = []
    for idx in range(n):
        hue = (idx / float(n)) if n else 0
        r, g, b = colorsys.hsv_to_rgb(hue, 0.65, 0.95)
        colors.append(DB.Color(int(r * 255), int(g * 255), int(b * 255)))
    return colors


def find_close_groups(heights, threshold_mm):
    if threshold_mm <= 0 or len(heights) < 2:
        return []

    groups = []
    current = [heights[0]]
    for mm in heights[1:]:
        if (mm - current[-1]) <= threshold_mm:
            current.append(mm)
        else:
            if len(current) > 1:
                groups.append(current)
            current = [mm]

    if len(current) > 1:
        groups.append(current)
    return groups


def generate_contrast_colors(n, anchor_color):
    if n <= 0:
        return []
    anchor_hue, _, _ = colorsys.rgb_to_hsv(
        anchor_color.Red / 255.0,
        anchor_color.Green / 255.0,
        anchor_color.Blue / 255.0,
    )
    colors = []
    for idx in range(n):
        hue = (anchor_hue + idx / float(n)) % 1.0
        r, g, b = colorsys.hsv_to_rgb(hue, 0.82, 0.92)
        colors.append(DB.Color(int(r * 255), int(g * 255), int(b * 255)))
    return colors


color_map = dict(zip(sorted_heights, generate_colors(len(sorted_heights))))
close_groups = find_close_groups(sorted_heights, contrast_threshold_mm)

if contrast_threshold_mm > 0:
    for group in close_groups:
        contrast_colors = generate_contrast_colors(
            len(group), color_map[group[0]]
        )
        for mm, color in zip(group, contrast_colors):
            color_map[mm] = color

# ---------------------------------------------------------------------------
# 4. Create (or reuse) a ParameterFilterElement per distinct height
# ---------------------------------------------------------------------------

ceiling_cat_ids = List[DB.ElementId]()
ceiling_cat_ids.Add(DB.ElementId(DB.BuiltInCategory.OST_Ceilings))
height_param_id = DB.ElementId(CEILING_HEIGHT_PARAM)

existing_filters = {
    f.Name.lower(): f
    for f in DB.FilteredElementCollector(doc).OfClass(DB.ParameterFilterElement)
}


def filter_name_for(mm):
    return "Ceiling Offset {}mm".format(mm)


created_filters = []  # (mm, ParameterFilterElement)

t = DB.Transaction(doc, "Create ceiling height view filters")
t.Start()
try:
    for mm in sorted_heights:
        name = filter_name_for(mm)
        pfe = existing_filters.get(name.lower())
        if pfe is None:
            value_ft = mm / MM_PER_FT
            rule = DB.ParameterFilterRuleFactory.CreateEqualsRule(
                height_param_id, value_ft, EPSILON_FT
            )
            elem_filter = DB.ElementParameterFilter(rule)
            pfe = DB.ParameterFilterElement.Create(
                doc, name, ceiling_cat_ids, elem_filter
            )
            existing_filters[name.lower()] = pfe
        created_filters.append((mm, pfe))
    t.Commit()
except Exception as ex:
    t.RollBack()
    forms.alert("Failed creating filters:\n{}".format(ex), exitscript=True)

# ---------------------------------------------------------------------------
# 5. Pick view template(s) to apply the filters to
# ---------------------------------------------------------------------------

templates = [
    v for v in DB.FilteredElementCollector(doc).OfClass(DB.View) if v.IsTemplate
]

if not templates:
    forms.alert("No view templates found in this project.", exitscript=True)

selected_templates = forms.SelectFromList.show(
    sorted(templates, key=lambda v: v.Name),
    name_attr="Name",
    title="Select View Template(s) to apply the ceiling height filters to",
    multiselect=True,
)

if not selected_templates:
    script.exit()

# ---------------------------------------------------------------------------
# 6. Apply filters + graphic overrides to each selected view template
# ---------------------------------------------------------------------------

t2 = DB.Transaction(doc, "Apply ceiling height filters to view template(s)")
t2.Start()
try:
    solid_fill = None
    fallback_solid_fill = None
    for fp in DB.FilteredElementCollector(doc).OfClass(DB.FillPatternElement):
        fill_pattern = fp.GetFillPattern()
        if fill_pattern.IsSolidFill:
            if fill_pattern.Target == DB.FillPatternTarget.Drafting:
                solid_fill = fp
                break
            elif fallback_solid_fill is None:
                fallback_solid_fill = fp
    if not solid_fill:
        solid_fill = fallback_solid_fill

    if not solid_fill:
        output.print_md(
            "**Warning:** no solid fill pattern found in this document — "
            "background fills were not applied."
        )

    for view in selected_templates:
        view_filter_ids = set(view.GetFilters())
        for mm, pfe in created_filters:
            fid = pfe.Id
            if fid not in view_filter_ids:
                view.AddFilter(fid)
                view_filter_ids.add(fid)

            ogs = DB.OverrideGraphicSettings()
            color = color_map[mm]

            if color_lines:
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

# ---------------------------------------------------------------------------
# 7. Report
# ---------------------------------------------------------------------------

output.print_md("### Ceiling height filters created/applied")
output.print_md("**Applied to:** " + ", ".join(v.Name for v in selected_templates))
if contrast_threshold_mm > 0 and close_groups:
    grouped = ", ".join(
        " / ".join("{}mm".format(h) for h in g) for g in close_groups
    )
    output.print_md(
        "**High-contrast close groups (<= {}mm):** {}".format(
            contrast_threshold_mm, grouped
        )
    )
output.print_md("| Height Offset | Color (RGB) |")
output.print_md("|---|---|")
for mm, pfe in created_filters:
    c = color_map[mm]
    output.print_md("| {}mm | {}, {}, {} |".format(mm, c.Red, c.Green, c.Blue))
