# Tracer (CAD to Detail Item Family)

## What It Does
Converts a user-selected **imported** (non-linked) CAD `ImportInstance` into a new **Detail Item** family (`.rfa`) so it can be traced or cleaned up outside the project model.

## Workflow
1. Pick an imported CAD instance in the active project view.
2. Select a Detail Item family template (`.rft`).
3. The script creates a new family document, transfers the 2D CAD geometry (via native `CopyElements` or a temporary millimetre-unit DXF fallback), and builds 6 centred reference planes with parametric `SymbolWidth` / `SymbolHeight` (or `UniformScale` + `SourceWidth` / `SourceHeight`) controls.
4. Saves the resulting `.rfa` to your chosen location.

## Requirements & Notes
- Target: Revit 2024+ / pyRevit
- Works with **imported** CAD instances (not linked DWGs).
