# Export Sheets

## What It Does
Exports sheets to **PDF** and/or **DWG** in drawing-index order using a shared naming convention. Supports exporting from the active model, a single linked model, or `<All Models>` (host + all linked models) in one run.

## How to Use
1. **Select Model & Sheet Index**: Choose the target model (or `<All Models>`) and pick a **Sheet Index** schedule, sheet set, or all/unlisted sheets.
2. **Configure Sheet Ordering**: Optionally reverse order, show/include non-printable sheets in indexing, adjust **Index Digits** and **Index Start**, or filter with **Sheet Lookup**.
3. **Choose Export Settings**:
   - Check **Export PDF** (with optional **Combine Into One PDF**) and/or **Export DWG** (with optional **Split into PDF / DWG subfolders**).
   - Pick a **Naming Format** (or click **Edit Formats** to build custom templates from tokens such as `{index}`, `{number}`, `{name}`, `{rev_number}`, `{sheet_param:PARAM_NAME}`, etc.).
   - Choose a **Printer** and **Page Settings** (or **DWG Setup** for DWG exports).
   - Set the **Output Folder** and optional **Subfolder** template (supports `{date}`, `{time}`, `{model}`, `{sheet_index}`).
4. **Select Sheets & Export**: Select the sheets to export in the grid (right-click any row to copy generated file names) and click the **Export Sheets** button in the top-right corner.

## Tips & Project Defaults
- **Project Default Naming Format**: Add a **Project Information** text parameter named `Naming Format` in Revit to set the default naming format for the project. Right-click an item in the **Naming Format** dropdown and choose **Copy naming format** to copy its exact name.
- **Variable Paper Size**: Add a type parameter named `Print Setting` (Text) on titleblock families so **Variable Paper Size** automatically picks the matching print setting per sheet.

## Requirements & Notes
- Target: Revit 2024+ / pyRevit
- Based on Ryan McCullough's `PrintFromIndex`.
