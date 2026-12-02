# Ceiling Filter

## What It Does
Creates colour-coded `ParameterFilterElement` view filters for every distinct ceiling `Height Offset From Level` value in the project (rounded to the nearest millimetre) and applies them to one or more selected View Templates.

## How to Use
1. Open a writable project containing ceilings and at least one View Template, then click **Ceiling Filter**.
2. Enter a close-height contrast threshold in millimetres (default `5`, or `0` for evenly spaced colours).
3. Choose **Fill only (keep linework clear)** or **Fill + line colours**.
4. Select one or more View Templates to apply the filters and colour overrides.

## Features
- **Close-Height Contrast Threshold**: Prompts for a millimetre threshold (default `5` mm; enter `0` for standard evenly spaced hues). Ceilings within the threshold of each other receive high-contrast colours so tiny modelling discrepancies (e.g. `2700` vs `2702` mm) stand out immediately during QA.
- **Override Style**: Choose between **Fill only (keep linework clear)** or **Fill + line colours**.
- **Reuses Existing Filters**: Matches `Ceiling Offset <mm>mm` case-insensitively and updates overrides on selected View Templates.

## Requirements & Notes
- Target: Revit 2024+ / pyRevit
- Must be run in a writable project document containing ceilings and at least one View Template.
