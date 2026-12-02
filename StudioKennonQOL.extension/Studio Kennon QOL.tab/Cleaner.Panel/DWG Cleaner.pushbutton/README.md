# DWG Cleaner (Project CAD Scan)

## What It Does
Scans the active Revit project (read-only) for all `ImportInstance` elements (Linked and Imported CAD files) and generates an interactive HTML summary table in the pyRevit output window, with optional CSV export.

## Reported Details
- **Link vs. Import classification** and file format
- **Owner view** (for view-specific imports) or model placement
- **Workset**, **Group ID**, and **Pinned** status
- **Linked file path** and instance count per type
- **Clickable element links** (`output.linkify`) to jump directly to or select each instance in Revit

## Requirements & Notes
- Target: Revit 2024+ / pyRevit
- Must be run in a project document (not a family document).
- Read-only audit: makes no changes to the model.
