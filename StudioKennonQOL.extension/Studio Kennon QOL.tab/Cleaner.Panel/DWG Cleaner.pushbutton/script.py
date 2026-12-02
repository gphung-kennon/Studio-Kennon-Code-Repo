# -*- coding: utf-8 -*-
"""\
Model Hygiene - Checkpoint 01: Project CAD Scanner (clickable element links)

Read-only audit of ImportInstance elements in the active Revit project.
Reports imported versus linked CAD, groups instances by CAD type, and records
view ownership, element IDs, worksets, grouping and linked file paths where
available. No Revit model changes are made by this script.

Target: Revit 2024 + pyRevit (IronPython-compatible syntax)
"""

__title__ = "Model Hygiene - Project CAD Scan"
__author__ = "Studio Kennon"

import os
import re
import traceback

from pyrevit import revit, forms, script
from Autodesk.Revit.DB import (
    FilteredElementCollector,
    ImportInstance,
    CADLinkType,
    ExternalFileUtils,
    ModelPathUtils,
    ElementId
)
from System.IO import File
from System.Text import Encoding, StringBuilder


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

REPORT_TITLE = "MODEL HYGIENE | PROJECT CAD AUDIT"
CSV_DEFAULT_NAME = "ModelHygiene_ProjectCAD_Audit.csv"
REPORT_VERSION = "1.0.2"

# The scanner reports every ImportInstance it finds. These extensions are
# used only to classify the format; they are not used to exclude elements.
KNOWN_FORMATS = [
    "dwg", "dxf", "dgn", "sat", "skp", "ifc", "3dm", "step", "stp",
    "iges", "igs", "obj", "fbx"
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def as_text(value):
    """Convert values to text safely under IronPython 2.7."""
    if value is None:
        return u""
    try:
        return unicode(value)
    except Exception:
        try:
            return str(value)
        except Exception:
            return u""


def safe_property(obj, property_name, default=None):
    try:
        return getattr(obj, property_name)
    except Exception:
        return default


def id_text(element_id):
    if element_id is None:
        return u""
    # Revit 2024 supports 64-bit ElementId values. Prefer Value and fall back
    # to IntegerValue for older API contexts.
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
        try:
            return element_id.IntegerValue != -1
        except Exception:
            return False


def detect_format(type_name, external_path):
    """Find a known file extension in the type name or linked path."""
    candidates = [as_text(external_path), as_text(type_name)]
    for candidate in candidates:
        lower = candidate.lower()
        for extension in KNOWN_FORMATS:
            pattern = r"\." + re.escape(extension) + r"(?:$|[^a-z0-9])"
            if re.search(pattern, lower):
                return "." + extension.upper()
    return "Unconfirmed"


def get_link_path(doc, type_id, is_linked):
    """Return a user-visible path for a linked CAD type, when accessible."""
    if not is_linked or not is_valid_id(type_id):
        return u""

    try:
        external_ref = ExternalFileUtils.GetExternalFileReference(doc, type_id)
        if external_ref is None:
            return u""
        model_path = external_ref.GetPath()
        if model_path is None:
            return u""
        return as_text(ModelPathUtils.ConvertModelPathToUserVisiblePath(model_path))
    except Exception:
        # Some external references may not expose a readable path in the
        # current session. This is a reporting limitation, not a scan failure.
        return u""


def get_owner_view(doc, import_instance):
    """Return (placement description, owning view name)."""
    try:
        raw_view_specific = import_instance.ViewSpecific
        view_specific = bool(raw_view_specific)
    except Exception:
        return u"Unknown", u"Could not read owner-view status"

    if not view_specific:
        return u"Model-wide", u""

    try:
        owner_id = import_instance.OwnerViewId
        owner_id_value = id_text(owner_id)
        owner_view = doc.GetElement(owner_id) if is_valid_id(owner_id) else None
        if owner_view:
            return u"View-specific", as_text(owner_view.Name)
        return u"View-specific", u"View ID " + owner_id_value
    except Exception:
        return u"View-specific", u"Owner view unavailable"


def get_workset_name(doc, element):
    try:
        workset_id = element.WorksetId
        workset_table = doc.GetWorksetTable()
        workset = workset_table.GetWorkset(workset_id)
        if workset:
            return as_text(workset.Name)
    except Exception:
        pass
    return u""


def get_group_id(element):
    try:
        group_id = element.GroupId
        if is_valid_id(group_id):
            return id_text(group_id)
    except Exception:
        pass
    return u""


def html_escape(value):
    text = as_text(value)
    return (text.replace(u"&", u"&amp;")
                .replace(u"<", u"&lt;")
                .replace(u">", u"&gt;")
                .replace(u'"', u"&quot;"))


def csv_escape(value):
    text = as_text(value)
    return u'"' + text.replace(u'"', u'""') + u'"'


def write_csv(path, headers, rows):
    builder = StringBuilder()
    builder.Append(u",".join([csv_escape(item) for item in headers]))
    builder.Append(u"\r\n")
    for row in rows:
        builder.Append(u",".join([csv_escape(item) for item in row]))
        builder.Append(u"\r\n")
    File.WriteAllText(path, builder.ToString(), Encoding.UTF8)


def report_html_table(headers, rows, max_rows=None, raw_columns=None):
    """Build a compact HTML table. Values are escaped unless marked as trusted HTML."""
    raw_columns = raw_columns or []
    shown_rows = rows
    omitted = 0
    if max_rows is not None and len(rows) > max_rows:
        shown_rows = rows[:max_rows]
        omitted = len(rows) - max_rows

    table_style = (
        u"border-collapse:collapse;width:100%;font-family:Segoe UI,Arial,sans-serif;"
        u"font-size:12px;margin:8px 0 16px 0;"
    )
    header_style = (
        u"background:#e8e8e8;border:1px solid #c9c9c9;padding:6px 8px;"
        u"text-align:left;white-space:nowrap;"
    )
    cell_style = u"border:1px solid #d5d5d5;padding:5px 8px;vertical-align:top;"

    parts = [u'<table class="mh-table" style="{0}"><thead><tr>'.format(table_style)]
    for header in headers:
        parts.append(u'<th style="{0}">{1}</th>'.format(header_style, html_escape(header)))
    parts.append(u"</tr></thead><tbody>")

    for row in shown_rows:
        parts.append(u"<tr>")
        for column_index, cell in enumerate(row):
            # raw_columns is reserved for HTML generated by pyRevit itself
            # (e.g. output.linkify). All model-derived text remains escaped.
            if column_index in raw_columns:
                cell_html = as_text(cell)
            else:
                cell_html = html_escape(cell)
            parts.append(u'<td style="{0}">{1}</td>'.format(cell_style, cell_html))
        parts.append(u"</tr>")

    parts.append(u"</tbody></table>")
    if omitted:
        parts.append(u'<p class="mh-muted">Showing {0} of {1} rows in this report window. Export CSV for the complete list.</p>'.format(
            len(shown_rows), len(rows)))
    return u"".join(parts)


# ---------------------------------------------------------------------------
# Scan
# ---------------------------------------------------------------------------

def scan_project_cad(doc):
    instance_records = []
    type_summary = {}
    scan_errors = []

    collector = FilteredElementCollector(doc).OfClass(ImportInstance).WhereElementIsNotElementType()

    for import_instance in collector:
        notes = []
        instance_id = id_text(safe_property(import_instance, "Id"))

        try:
            type_id = import_instance.GetTypeId()
            type_id_string = id_text(type_id)
        except Exception as error:
            type_id = None
            type_id_string = u""
            notes.append(u"Could not read type ID: " + as_text(error))

        type_element = None
        if is_valid_id(type_id):
            try:
                type_element = doc.GetElement(type_id)
            except Exception as error:
                notes.append(u"Could not resolve CAD type: " + as_text(error))

        type_name = as_text(safe_property(type_element, "Name", u""))
        if not type_name:
            type_name = u"(Type name unavailable)"
            notes.append(u"Type name unavailable")

        is_linked = None
        try:
            is_linked = bool(import_instance.IsLinked)
        except Exception as error:
            notes.append(u"Could not determine import/link status: " + as_text(error))

        if is_linked is True:
            classification = u"Linked"
        elif is_linked is False:
            classification = u"Imported"
        else:
            classification = u"Unknown"
        external_path = get_link_path(doc, type_id, is_linked)
        file_format = detect_format(type_name, external_path)

        placement, owner_view = get_owner_view(doc, import_instance)

        pinned_value = safe_property(import_instance, "Pinned", False)
        pinned_text = u"Yes" if bool(pinned_value) else u"No"
        group_id = get_group_id(import_instance)
        workset_name = get_workset_name(doc, import_instance)

        try:
            type_class = as_text(type_element.GetType().Name) if type_element else u"Unavailable"
        except Exception:
            type_class = u"Unavailable"

        record = {
            # Keep the actual Revit ElementId object for native pyRevit links.
            # The string ID remains available for CSV/report text.
            "element_id": safe_property(import_instance, "Id"),
            "instance_id": instance_id,
            "type_id": type_id_string,
            "type_name": type_name,
            "type_class": type_class,
            "format": file_format,
            "classification": classification,
            "is_linked": is_linked,
            "placement": placement,
            "owner_view": owner_view,
            "pinned": pinned_text,
            "group_id": group_id,
            "workset": workset_name,
            "external_path": external_path,
            "notes": u"; ".join(notes)
        }
        instance_records.append(record)

        # Group records by CAD type ID. A missing type ID is deliberately
        # kept as a separate row rather than merging unrelated elements.
        type_key = type_id_string if type_id_string else u"NO_TYPE_" + instance_id
        if type_key not in type_summary:
            type_summary[type_key] = {
                "type_id": type_id_string,
                "type_name": type_name,
                "type_class": type_class,
                "format": file_format,
                "classification": classification,
                "external_path": external_path,
                "instance_count": 0,
                "imported_count": 0,
                "linked_count": 0,
                "view_specific_count": 0,
                "model_wide_count": 0
            }

        summary = type_summary[type_key]
        summary["instance_count"] += 1
        if is_linked is True:
            summary["linked_count"] += 1
        elif is_linked is False:
            summary["imported_count"] += 1
        if placement == u"View-specific":
            summary["view_specific_count"] += 1
        elif placement == u"Model-wide":
            summary["model_wide_count"] += 1

        if notes:
            scan_errors.append(u"Element ID {0}: {1}".format(instance_id, u"; ".join(notes)))

    # Deterministic ordering makes it easier to compare repeat scans.
    instance_records.sort(key=lambda item: (
        item["classification"],
        item["type_name"].lower(),
        item["instance_id"]
    ))

    summary_records = list(type_summary.values())
    summary_records.sort(key=lambda item: (
        item["classification"],
        item["type_name"].lower(),
        item["type_id"]
    ))

    return instance_records, summary_records, scan_errors


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def show_report(doc, instance_records, summary_records, scan_errors):
    output = script.get_output()
    output.set_title("Model Hygiene | Project CAD Scan")

    total_instances = len(instance_records)
    imported_count = len([r for r in instance_records if r["classification"] == u"Imported"])
    linked_count = len([r for r in instance_records if r["classification"] == u"Linked"])
    unknown_status_count = total_instances - imported_count - linked_count
    dwg_count = len([r for r in instance_records if r["format"] == u".DWG"])
    model_wide_count = len([r for r in instance_records if r["placement"] == u"Model-wide"])
    view_specific_count = len([r for r in instance_records if r["placement"] == u"View-specific"])
    unknown_placement_count = total_instances - model_wide_count - view_specific_count
    unique_types = len(summary_records)
    unconfirmed_count = len([r for r in instance_records if r["format"] == u"Unconfirmed"])

    output.print_html(
        u'<div style="font-family:Segoe UI,Arial,sans-serif;">'
        u'<h1 style="margin-bottom:4px;">{0}</h1>'
        u'<div style="color:#777;margin-bottom:14px;">Read-only scan | Version {12} | {1}</div>'
        u'<div style="display:flex;flex-wrap:wrap;gap:10px;margin:12px 0 18px 0;">'
        u'<div style="padding:12px 16px;background:#f1f1f1;border-radius:6px;min-width:125px;"><div style="font-size:25px;font-weight:600;">{2}</div><div>Total instances</div></div>'
        u'<div style="padding:12px 16px;background:#f1f1f1;border-radius:6px;min-width:125px;"><div style="font-size:25px;font-weight:600;">{3}</div><div>Imported</div></div>'
        u'<div style="padding:12px 16px;background:#f1f1f1;border-radius:6px;min-width:125px;"><div style="font-size:25px;font-weight:600;">{4}</div><div>Linked</div></div>'
        u'<div style="padding:12px 16px;background:#f1f1f1;border-radius:6px;min-width:125px;"><div style="font-size:25px;font-weight:600;">{5}</div><div>DWG identified</div></div>'
        u'<div style="padding:12px 16px;background:#f1f1f1;border-radius:6px;min-width:125px;"><div style="font-size:25px;font-weight:600;">{6}</div><div>Unique CAD types</div></div>'
        u'</div>'
        u'<p><b>Placement:</b> {7} model-wide | {8} view-specific | {9} undetermined</p>'
        u'<p><b>Status:</b> {10} entries have an undetermined import/link status.</p>'
        u'<p><b>Format:</b> {11} entries have an unconfirmed extension. These are retained in the report rather than excluded.</p>'
        u'<p style="color:#777;">No elements were deleted or modified. Family documents are not scanned in this checkpoint.</p>'
        u'</div>'.format(
            REPORT_TITLE,
            html_escape(doc.Title),
            total_instances,
            imported_count,
            linked_count,
            dwg_count,
            unique_types,
            model_wide_count,
            view_specific_count,
            unknown_placement_count,
            unknown_status_count,
            unconfirmed_count,
            REPORT_VERSION
        )
    )

    summary_rows = []
    for record in summary_records:
        summary_rows.append([
            record["type_id"],
            record["type_name"],
            record["format"],
            record["classification"],
            record["instance_count"],
            record["imported_count"],
            record["linked_count"],
            record["model_wide_count"],
            record["view_specific_count"],
            record["external_path"]
        ])

    output.print_md("## CAD types / grouped instances")
    if summary_rows:
        output.print_html(report_html_table(
            ["Type ID", "CAD type name", "Format", "Status", "Instances", "Imported", "Linked", "Model-wide", "View-specific", "Linked path"],
            summary_rows
        ))
    else:
        output.print_md("No ImportInstance elements were found in the active project.")

    output.print_md("## Individual CAD instances")
    output.print_md("Click the element ID link to select it in Revit. Use the adjacent show/zoom icon when available to navigate to it.")
    if instance_records:
        # Replace the plain element-ID text in the report with pyRevit's
        # native element link. This produces a select link plus a show/zoom
        # icon, without requiring users to copy IDs into Revit.
        linked_detail_rows = []
        for record in instance_records:
            try:
                element_link = output.linkify(
                    record["element_id"],
                    title=record["instance_id"]
                )
            except Exception:
                # Never let a link-rendering problem break the audit report.
                element_link = html_escape(record["instance_id"])

            linked_detail_rows.append([
                element_link,
                record["type_id"],
                record["type_name"],
                record["format"],
                record["classification"],
                record["placement"],
                record["owner_view"],
                record["pinned"],
                record["group_id"],
                record["workset"],
                record["external_path"],
                record["notes"]
            ])

        output.print_html(report_html_table(
            ["Element (click to select / show)", "Type ID", "CAD type name", "Format", "Status", "Placement", "Owner view", "Pinned", "Group ID", "Workset", "Linked path", "Notes"],
            linked_detail_rows,
            raw_columns=[0]
        ))

    if scan_errors:
        output.print_md("## Items requiring attention")
        output.print_md("The element was included in the report, but one or more properties could not be read.")
        error_rows = [[message] for message in scan_errors]
        output.print_html(report_html_table(["Scan note"], error_rows))
    else:
        output.print_md("## Scan notes")
        output.print_md("No per-element read errors were reported.")

    output.print_md("---")
    output.print_md("**Next checkpoint:** inspect imported CAD inside editable loadable families and nested family definitions.")


def export_report(instance_records, summary_records):
    csv_path = forms.save_file(
        file_ext="csv",
        files_filter="CSV files (*.csv)|*.csv",
        default_name=CSV_DEFAULT_NAME,
        title="Export Model Hygiene CAD Audit"
    )
    if not csv_path:
        return None

    type_count_lookup = {}
    for record in summary_records:
        type_count_lookup[record["type_id"]] = record["instance_count"]

    headers = [
        "Instance ID",
        "Type ID",
        "CAD type name",
        "Revit type class",
        "Detected format",
        "Status",
        "Placement",
        "Owner view",
        "Pinned",
        "Group ID",
        "Workset",
        "Instances of this type",
        "Linked path",
        "Notes"
    ]

    rows = []
    for record in instance_records:
        rows.append([
            record["instance_id"],
            record["type_id"],
            record["type_name"],
            record["type_class"],
            record["format"],
            record["classification"],
            record["placement"],
            record["owner_view"],
            record["pinned"],
            record["group_id"],
            record["workset"],
            type_count_lookup.get(record["type_id"], 1),
            record["external_path"],
            record["notes"]
        ])

    write_csv(csv_path, headers, rows)
    return csv_path


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    doc = revit.doc
    output = script.get_output()

    if doc is None:
        forms.alert("No active Revit document was found.", title="Model Hygiene")
        return

    if doc.IsFamilyDocument:
        forms.alert(
            "Open a Revit project document before running the Project CAD Scanner.",
            title="Model Hygiene"
        )
        return

    try:
        output.set_title("Model Hygiene | Project CAD Scan")
        output.print_md("# Model Hygiene | Project CAD Scan")
        output.print_md("Scanning project-level CAD imports and links. This is a read-only operation.")

        instance_records, summary_records, scan_errors = scan_project_cad(doc)
        show_report(doc, instance_records, summary_records, scan_errors)

        if forms.alert(
            "Scan complete.\n\n{0} CAD instances found across {1} CAD types.\n\nWould you like to export the detailed instance report to CSV?".format(
                len(instance_records), len(summary_records)
            ),
            title="Model Hygiene | Export Report",
            yes=True,
            no=True
        ):
            csv_path = export_report(instance_records, summary_records)
            if csv_path:
                forms.alert(
                    "CSV report saved to:\n{0}".format(csv_path),
                    title="Model Hygiene"
                )

    except Exception as error:
        output.print_md("## Model Hygiene scan failed")
        output.print_md("```text\n{0}\n```".format(as_text(error)))
        output.print_md("```text\n{0}\n```".format(as_text(traceback.format_exc())))
        forms.alert(
            "The CAD scan encountered an error. See the pyRevit output window for details.",
            title="Model Hygiene"
        )


if __name__ == "__main__":
    main()
