# Studio Kennon QOL (pyRevit Extension)

Quality-of-life pyRevit tools for Revit 2024+, organised under the **Studio Kennon QOL** ribbon tab.

## Panels & Tools

| Panel | Tool | Summary |
|---|---|---|
| **Cleaner** | [DWG Cleaner](<Studio Kennon QOL.tab/Cleaner.Panel/DWG Cleaner.pushbutton/README.md>) | Read-only audit of all linked and imported CAD instances with clickable element links and CSV export. |
| **Cleaner** | [Tracer](<Studio Kennon QOL.tab/Cleaner.Panel/Tracer.pushbutton/README.md>) | Converts a selected imported CAD instance into a new Detail Item family (`.rfa`) for tracing or cleanup. |
| **Export** | [Export Sheets](<Studio Kennon QOL.tab/Export.Panel/Export Sheets.pushbutton/README.md>) | Exports sheets to PDF and/or DWG in drawing-index order using customisable naming formats. |
| **Filters** | [Ceiling Filter](<Studio Kennon QOL.tab/Filters.panel/Ceiling Filter.pushbutton/README.md>) | Creates colour-coded view filters for ceilings by `Height Offset From Level` and applies them to View Templates. |
| **Filters** | [Parking Filter](<Studio Kennon QOL.tab/Filters.panel/Parking Filter.pushbutton/README.md>) | Colour-codes Parking elements by `Type Mark` as active-view Filled Regions or View Template filters. |
| **Filters** | [W Filter](<Studio Kennon QOL.tab/Filters.panel/W Filter.pushbutton/README.md>) | Creates colour-coded view filters (with odd-number diagonal hatches) for `W1`, `W2`, `W3`... wall types. |
| **Filters** | [WT Filter](<Studio Kennon QOL.tab/Filters.panel/WT Filter.pushbutton/README.md>) | Creates colour-coded view filters and hatches for `WT-E##`, `WT-I##`, and `LT-##` wall types. |
| **Numbering** | [Number Parking](<Studio Kennon QOL.tab/Numbering.panel/Number Parking.pushbutton/README.md>) | Numbers parking stalls of chosen type(s) on a level sequentially along a picked driving path. |
| **Renaming** | [Rename](<Studio Kennon QOL.tab/Renaming.Panel/Rename.pushbutton/README.md>) | Batch-renames views using tokenised patterns (default `{base}` strips trailing `"Copy 1"`, `"Copy 2"`, etc.). |
| **Survey** | [Survey Alignment](<Studio Kennon QOL.tab/Survey.Panel/Survey.pushbutton/README.md>) | Aligns shared coordinates from a linked DWG or by specifying Easting, Northing, Elevation, and rotation at a control point. |

## Requirements
- Revit 2024+
- pyRevit
