# Rename (Batch Rename Views)

## What It Does
Batch-renames selected views (or lets you pick from non-template, non-sheet views) using a tokenised naming pattern. By default it uses `{base}` to strip Revit's `"Copy 1"`, `"Copy 2"`, etc. suffixes.

## How to Use
1. Optionally select views in Revit, then click **Rename** (if no views are selected, a view picker opens).
2. Enter a naming pattern using the supported tokens (default `{base}`).
3. Review the old → new name preview and confirm to apply the rename.

## Supported Tokens
- `{name}` — current view name
- `{base}` — view name with trailing `Copy N` removed
- `{copy}` — extracted copy number (if any)
- `{index}` — sequential index across the selected views
- `{type}` — view type name

## Safety
- Previews all old -> new names before applying changes.
- Validates against duplicate or colliding view names across the project.
- Renames in a two-pass transaction (`_BR_TMP_<uuid>` then target names) so swap/shift renames succeed cleanly.

## Requirements & Notes
- Target: Revit 2024+ / pyRevit
