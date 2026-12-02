# -*- coding: utf-8 -*-
"""Batch Rename Views - pyRevit

Run this button, select one or more views (from the current Revit selection
when available, otherwise from the view picker), enter a naming pattern,
review the preview, and confirm.

Supported tokens:
    {name}       Original full view name
    {base}       Original name with a trailing 'Copy 1', 'Copy 2', etc. removed
    {copy}       Numeric Copy suffix; 0 when the name has no Copy suffix
    {index}      1-based sequence number, sorted alphabetically by original name
    {type}       Revit ViewType (for example FloorPlan, Section, ThreeD)

Examples:
    {base}                         Remove the trailing Copy N suffix
    {base} - {copy:02d}            Keep the copy number as 01, 02, 03...
    {base} - View {index:02d}      Renumber the selected views alphabetically
    {type} - {base}                Prefix the view type

Set DEFAULT_TEMPLATE below to change the initial value shown in the prompt.
Compatible with IronPython 2.7 and CPython 3.
"""

import re
import uuid

from pyrevit import DB, forms, revit


# -----------------------------------------------------------------------------
# User configuration
# -----------------------------------------------------------------------------
DEFAULT_TEMPLATE = "{base}"

# Only non-template views are processed. View sheets are deliberately excluded.
EXCLUDE_VIEW_SHEETS = True

COPY_SUFFIX_REGEX = re.compile(r"\s+Copy\s+(\d+)\s*$", re.IGNORECASE)


# Python 2/3-compatible text type
try:
    text_type = unicode  # noqa: F821 (exists in IronPython 2.7)
except NameError:
    text_type = str


def as_text(value):
    """Convert .NET/Python values to unicode/text safely."""
    try:
        return text_type(value)
    except Exception:
        try:
            return text_type(str(value))
        except Exception:
            return u""


def element_id_value(element_id):
    """Get a stable integer from a Revit ElementId across API versions."""
    try:
        return int(element_id.IntegerValue)
    except Exception:
        try:
            return int(element_id.Value)
        except Exception:
            return int(str(element_id))


def is_view_sheet(view):
    try:
        return isinstance(view, DB.ViewSheet)
    except Exception:
        return False


def is_eligible_view(view):
    if not isinstance(view, DB.View):
        return False
    try:
        if view.IsTemplate:
            return False
    except Exception:
        pass
    if EXCLUDE_VIEW_SHEETS and is_view_sheet(view):
        return False
    return True


def sort_views(views):
    # Selection order is not guaranteed by Revit. Alphabetical ordering makes
    # {index} predictable and repeatable between runs.
    return sorted(
        views,
        key=lambda v: (as_text(v.Name).lower(), as_text(v.Name), element_id_value(v.Id))
    )


class ViewChoice(object):
    """Display wrapper for the fallback view picker."""
    def __init__(self, view):
        self.view = view
        try:
            view_type = as_text(view.ViewType)
        except Exception:
            view_type = u"View"
        self.Name = u"{0}  [{1}]".format(as_text(view.Name), view_type)


def selected_views(document, uidocument):
    """Use selected view elements when available; otherwise show a view picker.

    Revit does not expose every Project Browser selection consistently through
    UIDocument.Selection, so the picker is the reliable fallback.
    """
    selected = []
    ignored = 0
    selected_ids = list(uidocument.Selection.GetElementIds())

    for element_id in selected_ids:
        element = document.GetElement(element_id)
        if is_eligible_view(element):
            selected.append(element)
        else:
            ignored += 1

    if selected:
        return sort_views(selected), ignored

    available_views = [
        view for view in DB.FilteredElementCollector(document).OfClass(DB.View).ToElements()
        if is_eligible_view(view)
    ]
    available_views = sort_views(available_views)
    choices = [ViewChoice(view) for view in available_views]

    picked = forms.SelectFromList.show(
        choices,
        title="Select Views to Rename",
        button_name="Use Selected Views",
        multiselect=True,
        name_attr="Name"
    )
    if not picked:
        return [], ignored

    return sort_views([choice.view for choice in picked]), ignored


def build_name(view, index, pattern):
    original_name = as_text(view.Name)
    match = COPY_SUFFIX_REGEX.search(original_name)

    if match:
        base_name = original_name[:match.start()].rstrip()
        copy_number = int(match.group(1))
    else:
        base_name = original_name
        copy_number = 0

    try:
        view_type = as_text(view.ViewType)
    except Exception:
        view_type = u""

    values = {
        "name": original_name,
        "base": base_name,
        "copy": copy_number,
        "index": index,
        "type": view_type,
    }

    try:
        result = as_text(pattern.format(**values)).strip()
    except KeyError as error:
        missing = as_text(error).strip("u\'\"")
        raise ValueError(
            u"Unknown token {{{0}}}. Available tokens: {{name}}, {{base}}, "
            u"{{copy}}, {{index}}, {{type}}.".format(missing)
        )
    except Exception as error:
        raise ValueError(
            u"Could not interpret the naming pattern. Check token names and "
            u"formatting such as {{index:02d}}. Details: {0}".format(as_text(error))
        )

    if not result:
        raise ValueError(u"The naming pattern generated an empty view name for: {0}".format(original_name))

    return result


def validate_targets(document, views, target_names):
    """Check duplicate target names and collisions with unselected views."""
    selected_ids = set(element_id_value(v.Id) for v in views)
    target_to_views = {}

    for view, target in zip(views, target_names):
        key = target.lower()
        target_to_views.setdefault(key, []).append((view, target))

    duplicate_targets = []
    for entries in target_to_views.values():
        if len(entries) > 1:
            duplicate_targets.append([entry[1] for entry in entries])

    existing_names = {}
    all_views = DB.FilteredElementCollector(document).OfClass(DB.View).ToElements()
    for existing_view in all_views:
        if element_id_value(existing_view.Id) in selected_ids:
            continue
        if EXCLUDE_VIEW_SHEETS and is_view_sheet(existing_view):
            continue
        try:
            existing_name = as_text(existing_view.Name)
            existing_names.setdefault(existing_name.lower(), []).append(existing_name)
        except Exception:
            pass

    collisions = []
    for target in target_names:
        matches = existing_names.get(target.lower())
        if matches:
            collisions.append((target, matches[0]))

    return duplicate_targets, collisions


def show_error(message, title="Batch Rename Views"):
    forms.alert(as_text(message), title=title, warn_icon=True)


def main():
    document = revit.doc
    uidocument = revit.uidoc

    if document is None or uidocument is None:
        show_error(u"No active Revit document was found.")
        return

    views, ignored_count = selected_views(document, uidocument)
    if not views:
        show_error(
            u"No eligible views were selected.\n\n"
            u"Select one or more views in the Project Browser, then run this button.\n"
            u"View templates and sheets are excluded."
        )
        return

    help_text = (
        u"Enter a naming pattern. Available tokens:\n"
        u"  {name}   Original view name\n"
        u"  {base}   Name with trailing 'Copy N' removed\n"
        u"  {copy}   Copy number (0 when there is no Copy suffix)\n"
        u"  {index}  Selected-view number, sorted by original name\n"
        u"  {type}   Revit view type\n\n"
        u"Examples:\n"
        u"  {base}\n"
        u"  {base} - {copy:02d}\n"
        u"  {base} - View {index:02d}\n"
        u"  {type} - {base}"
    )

    pattern = forms.ask_for_string(
        default=DEFAULT_TEMPLATE,
        prompt=help_text,
        title="Batch Rename Views"
    )
    if pattern is None:
        return

    pattern = as_text(pattern)
    try:
        target_names = [build_name(view, i + 1, pattern) for i, view in enumerate(views)]
    except ValueError as error:
        show_error(as_text(error))
        return

    duplicate_targets, collisions = validate_targets(document, views, target_names)
    if duplicate_targets or collisions:
        lines = [u"The proposed names are not unique in this project. No views were renamed."]

        if duplicate_targets:
            lines.append(u"\nDuplicate names generated by this pattern:")
            for duplicate_group in duplicate_targets[:8]:
                lines.append(u"  • " + u" / ".join(duplicate_group))
            if len(duplicate_targets) > 8:
                lines.append(u"  ... and {0} more duplicate groups".format(len(duplicate_targets) - 8))

        if collisions:
            lines.append(u"\nNames already used by other views:")
            for target, existing in collisions[:8]:
                lines.append(u"  • {0} (already used by: {1})".format(target, existing))
            if len(collisions) > 8:
                lines.append(u"  ... and {0} more collisions".format(len(collisions) - 8))

        lines.append(
            u"\nTry a pattern such as:\n"
            u"  {base} - {copy:02d}\n"
            u"or\n"
            u"  {base} - View {index:02d}"
        )
        show_error(u"\n".join(lines))
        return

    preview_lines = []
    changed_count = 0
    max_preview = 35

    for view, target in zip(views, target_names):
        original = as_text(view.Name)
        if original != target:
            changed_count += 1
        if len(preview_lines) < max_preview:
            preview_lines.append(u"{0}  →  {1}".format(original, target))

    if changed_count == 0:
        forms.alert(
            u"The naming pattern does not change any of the {0} selected views.".format(len(views)),
            title="Batch Rename Views"
        )
        return

    preview = [
        u"Rename {0} selected view(s)?".format(len(views)),
        u"Pattern: {0}".format(pattern),
        u"Changed: {0}".format(changed_count),
        u"",
        u"PREVIEW (sorted by current view name):",
    ]
    preview.extend(preview_lines)
    if len(views) > max_preview:
        preview.append(u"... and {0} more view(s)".format(len(views) - max_preview))
    if ignored_count:
        preview.append(u"\nIgnored selected element(s): {0}".format(ignored_count))

    confirmed = forms.alert(
        u"\n".join(preview),
        title="Confirm Batch Rename",
        yes=True,
        no=True
    )
    if not confirmed:
        return

    transaction = DB.Transaction(document, "Batch Rename Views")
    try:
        transaction.Start()

        # Rename to temporary unique names first. This permits swaps/renames
        # where a target name is currently held by another selected view.
        for view in views:
            temporary_name = u"_BR_TMP_{0}".format(uuid.uuid4().hex[:16])
            view.Name = temporary_name

        for view, target in zip(views, target_names):
            view.Name = target

        commit_status = transaction.Commit()
        if commit_status != DB.TransactionStatus.Committed:
            raise Exception(u"Revit did not commit the rename transaction (status: {0}).".format(commit_status))

    except Exception as error:
        try:
            if transaction.HasStarted() and not transaction.HasEnded():
                transaction.RollBack()
        except Exception:
            pass
        show_error(
            u"Revit could not complete the rename. The transaction was rolled back, "
            u"so the selected views should be unchanged.\n\nDetails: {0}".format(as_text(error))
        )
        return

    forms.alert(
        u"Successfully renamed {0} view(s).".format(changed_count),
        title="Batch Rename Views"
    )


if __name__ == "__main__":
    main()
