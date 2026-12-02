# -*- coding: utf-8 -*-
""" 
Survey Coordinate Manager - pyRevit

Revit 2024-compatible, written to run on pyRevit's default IronPython engine.

IMPORTANT:
- This script does NOT move or rotate the Revit building/model geometry.
- Acquire mode reads the WCS of a linked CAD instance and updates the host
  model's shared-coordinate relationship.
- The linked DWG instance must already be correctly positioned relative to
  the building before Acquire mode is run.
- The Revit API AcquireCoordinates method can overwrite or clear the host
  model's geographic coordinate-system metadata. Work on a backup copy.
"""

import math

from pyrevit import revit, DB, UI, forms
from Autodesk.Revit.Exceptions import OperationCanceledException


TITLE = "Survey Coordinate Manager"


class LinkedCadSelectionFilter(UI.Selection.ISelectionFilter):
    """Allow selection of linked CAD instances only."""

    def AllowElement(self, element):
        try:
            return isinstance(element, DB.ImportInstance) and element.IsLinked
        except Exception:
            return False

    def AllowReference(self, reference, position):
        return False


def metres_to_internal(value):
    """Convert metres to Revit internal length units (feet)."""
    return DB.UnitUtils.ConvertToInternalUnits(
        float(value), DB.UnitTypeId.Meters
    )


def internal_to_metres(value):
    """Convert Revit internal length units (feet) to metres."""
    return DB.UnitUtils.ConvertFromInternalUnits(
        float(value), DB.UnitTypeId.Meters
    )


def get_geographic_system_id(doc):
    try:
        site_location = doc.ActiveProjectLocation.GetSiteLocation()
        value = site_location.GeoCoordinateSystemId
        if value:
            return value
        return "None recorded"
    except Exception:
        return "Could not read"


def get_point_coordinates(doc, point):
    """Return shared coordinates for an internal model point."""
    project_position = doc.ActiveProjectLocation.GetProjectPosition(point)
    return (
        internal_to_metres(project_position.EastWest),
        internal_to_metres(project_position.NorthSouth),
        internal_to_metres(project_position.Elevation),
    )


def format_point_coordinates(doc, point, heading):
    east, north, elevation = get_point_coordinates(doc, point)
    return (
        "{0}\n"
        "Easting / East-West: {1:,.3f} m\n"
        "Northing / North-South: {2:,.3f} m\n"
        "Elevation: {3:,.3f} m"
    ).format(heading, east, north, elevation)


def ask_float(prompt, default_value):
    """Prompt until a valid number is entered, or return None on cancel."""
    while True:
        raw_value = forms.ask_for_string(
            default=str(default_value),
            prompt=prompt,
            title=TITLE
        )

        if raw_value is None:
            return None

        try:
            return float(raw_value.strip())
        except Exception:
            forms.alert(
                "Please enter a valid number using a decimal point. "
                "Do not include thousands separators.",
                title=TITLE,
                warn_icon=True
            )


def pick_linked_survey(doc, uidoc):
    """Ask the user to pick a linked CAD instance in the Revit model."""
    try:
        reference = uidoc.Selection.PickObject(
            UI.Selection.ObjectType.Element,
            LinkedCadSelectionFilter(),
            "Select the linked survey DWG instance"
        )
    except OperationCanceledException:
        return None
    except Exception as ex:
        forms.alert(
            "Could not complete CAD selection:\n\n{0}".format(ex),
            title=TITLE,
            warn_icon=True
        )
        return None

    element = doc.GetElement(reference.ElementId)
    if not isinstance(element, DB.ImportInstance) or not element.IsLinked:
        forms.alert(
            "The selected element is not a linked CAD instance.",
            title=TITLE,
            warn_icon=True
        )
        return None

    return element


def count_same_type_instances(doc, selected_instance):
    """Count placements of the same linked CAD type in the host model."""
    count = 0
    selected_type_id = selected_instance.GetTypeId()

    instances = (
        DB.FilteredElementCollector(doc)
        .OfClass(DB.ImportInstance)
        .WhereElementIsNotElementType()
    )

    for instance in instances:
        try:
            if instance.IsLinked and instance.GetTypeId() == selected_type_id:
                count += 1
        except Exception:
            pass

    return count


def acquire_from_linked_dwg(doc, uidoc):
    """Acquire the coordinate system from a selected linked CAD instance."""
    linked_cad = pick_linked_survey(doc, uidoc)
    if linked_cad is None:
        return

    cad_type = doc.GetElement(linked_cad.GetTypeId())
    cad_name = linked_cad.Name
    try:
        if cad_type and cad_type.Name:
            cad_name = cad_type.Name
    except Exception:
        pass

    placement_count = count_same_type_instances(doc, linked_cad)
    if placement_count > 1:
        forms.alert(
            "This CAD link has {0} placements in the project.\n\n"
            "Revit cannot acquire coordinates from a model placed more than "
            "once. Keep one placement of this linked DWG, then run the tool "
            "again.".format(placement_count),
            title=TITLE,
            warn_icon=True
        )
        return

    existing_geo_id = get_geographic_system_id(doc)
    warning = (
        "You are about to acquire coordinates from:\n\n"
        "{0}\n\n"
        "Before continuing, confirm all of the following:\n"
        "- This is the correct linked survey DWG.\n"
        "- The DWG instance is already aligned to the building using "
        "reliable survey/building control points.\n"
        "- The DWG has not simply been left at an approximate "
        "Centre-to-Centre position.\n"
        "- You have saved a backup / Save As copy of this project.\n\n"
        "Current host geographic coordinate system: {1}\n\n"
        "IMPORTANT: Document.AcquireCoordinates() can overwrite the host "
        "geographic coordinate-system metadata. If the linked DWG has no "
        "geographic coordinate-system metadata, existing host metadata can "
        "be cleared. This is an API behaviour; this script cannot reliably "
        "preserve or restore that metadata automatically.\n\n"
        "The building geometry and its internal coordinates are not moved."
    ).format(cad_name, existing_geo_id)

    if not forms.alert(
        warning,
        title=TITLE,
        yes=True,
        no=True,
        warn_icon=True
    ):
        return

    transaction = DB.Transaction(doc, "Acquire Survey Coordinates")
    try:
        transaction.Start()
        doc.AcquireCoordinates(linked_cad.Id)
        transaction.Commit()
    except Exception as ex:
        try:
            if transaction.GetStatus() == DB.TransactionStatus.Started:
                transaction.RollBack()
        except Exception:
            pass

        forms.alert(
            "Coordinate acquisition failed.\n\n"
            "Revit reported:\n{0}\n\n"
            "Possible causes include an already-matching coordinate system, "
            "a DWG placed more than once, or an invalid link placement. "
            "The model has not been intentionally moved by this script."
            .format(ex),
            title=TITLE,
            warn_icon=True
        )
        return

    result_message = (
        "Coordinates acquired successfully.\n\n"
        "Linked DWG: {0}\n"
        "Active Project Location: {1}\n"
        "Geographic coordinate system after acquisition: {2}\n\n"
        "The Revit model geometry and internal coordinates were not moved.\n\n"
        "Would you like to pick a known control point in the model and "
        "inspect its resulting shared coordinates?"
    ).format(
        cad_name,
        doc.ActiveProjectLocation.Name,
        get_geographic_system_id(doc)
    )

    if forms.alert(
        result_message,
        title=TITLE,
        yes=True,
        no=True
    ):
        try:
            point = uidoc.Selection.PickPoint(
                "Pick a model point corresponding to a known survey control point"
            )
            report = format_point_coordinates(
                doc,
                point,
                "Shared coordinates at picked model point:"
            )
            forms.alert(report, title=TITLE)
        except OperationCanceledException:
            forms.alert(
                "Control-point inspection was cancelled. The coordinate "
                "acquisition itself has already completed.",
                title=TITLE
            )
        except Exception as ex:
            forms.alert(
                "Could not inspect that point:\n\n{0}".format(ex),
                title=TITLE,
                warn_icon=True
            )


def set_coordinates_at_control_point(doc, uidoc):
    """Set shared coordinates for a user-picked model control point."""
    message = (
        "This mode is for a survey where you know the actual coordinates "
        "of a specific point in the Revit model.\n\n"
        "You will pick that point, then enter its Easting, Northing, "
        "elevation and rotation.\n\n"
        "This changes the active Project Location transform only. It does "
        "not move the building geometry and it does not import a geographic "
        "coordinate-system definition from the DWG.\n\n"
        "Use a backup copy. Make sure the selected point and rotation values "
        "are from the same survey datum."
    )

    if not forms.alert(
        message,
        title=TITLE,
        yes=True,
        no=True,
        warn_icon=True
    ):
        return

    try:
        picked_point = uidoc.Selection.PickPoint(
            "Pick a point in the model with known survey coordinates"
        )
    except OperationCanceledException:
        return
    except Exception as ex:
        forms.alert(
            "Could not pick the control point:\n\n{0}".format(ex),
            title=TITLE,
            warn_icon=True
        )
        return

    easting = ask_float("Survey Easting for this point (metres):", 0.0)
    if easting is None:
        return

    northing = ask_float("Survey Northing for this point (metres):", 0.0)
    if northing is None:
        return

    elevation = ask_float("Survey elevation for this point (metres):", 0.0)
    if elevation is None:
        return

    angle_degrees = ask_float(
        "Project-to-True-North angle (degrees).\n"
        "Use 0 if the model's Project North is already aligned with the "
        "survey northing axis.\n"
        "Revit convention: positive = East / counter-clockwise; "
        "negative = West / clockwise.",
        0.0
    )
    if angle_degrees is None:
        return

    if angle_degrees < -180.0 or angle_degrees > 180.0:
        forms.alert(
            "Enter an angle between -180 and +180 degrees.",
            title=TITLE,
            warn_icon=True
        )
        return

    before_report = format_point_coordinates(
        doc,
        picked_point,
        "Current shared coordinates at picked point:"
    )

    confirm = (
        "Apply these coordinates to the picked point?\n\n"
        "Easting: {0:,.3f} m\n"
        "Northing: {1:,.3f} m\n"
        "Elevation: {2:,.3f} m\n"
        "Rotation: {3:.6f} degrees\n\n"
        "{4}"
    ).format(easting, northing, elevation, angle_degrees, before_report)

    if not forms.alert(
        confirm,
        title=TITLE,
        yes=True,
        no=True,
        warn_icon=True
    ):
        return

    transaction = DB.Transaction(doc, "Specify Survey Coordinates")
    try:
        transaction.Start()

        new_position = DB.ProjectPosition(
            metres_to_internal(easting),
            metres_to_internal(northing),
            metres_to_internal(elevation),
            math.radians(angle_degrees)
        )

        doc.ActiveProjectLocation.SetProjectPosition(
            picked_point,
            new_position
        )

        transaction.Commit()
    except Exception as ex:
        try:
            if transaction.GetStatus() == DB.TransactionStatus.Started:
                transaction.RollBack()
        except Exception:
            pass

        forms.alert(
            "Could not set the project coordinates.\n\n{0}".format(ex),
            title=TITLE,
            warn_icon=True
        )
        return

    try:
        report = format_point_coordinates(
            doc,
            picked_point,
            "Resulting shared coordinates at picked point:"
        )
        forms.alert(
            "Coordinates applied.\n\n{0}\n\n"
            "The building geometry and internal coordinates were not moved.\n"
            "Note: this operation does not assign an MGA/EPSG coordinate "
            "system definition to the project."
            .format(report),
            title=TITLE
        )
    except Exception as ex:
        forms.alert(
            "Coordinates were applied, but the result report could not be "
            "generated:\n\n{0}".format(ex),
            title=TITLE,
            warn_icon=True
        )


def main():
    doc = revit.doc
    uidoc = revit.uidoc

    if doc is None or uidoc is None:
        forms.alert("No active Revit document was found.", title=TITLE)
        return

    if doc.IsFamilyDocument:
        forms.alert(
            "This tool must be run in a Revit project, not a family document.",
            title=TITLE,
            warn_icon=True
        )
        return

    if doc.IsReadOnly:
        forms.alert(
            "The active document is read-only. Open an editable project "
            "before running this tool.",
            title=TITLE,
            warn_icon=True
        )
        return

    modes = [
        "Acquire coordinates from linked survey DWG",
        "Specify coordinates at a picked control point"
    ]

    selected_mode = forms.SelectFromList.show(
        modes,
        title=TITLE,
        button_name="Continue"
    )

    if not selected_mode:
        return

    if selected_mode == modes[0]:
        acquire_from_linked_dwg(doc, uidoc)
    elif selected_mode == modes[1]:
        set_coordinates_at_control_point(doc, uidoc)


if __name__ == "__main__":
    main()
