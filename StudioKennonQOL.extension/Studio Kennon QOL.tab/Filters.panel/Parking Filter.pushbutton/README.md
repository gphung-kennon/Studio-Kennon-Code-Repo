# Parking Filter

## What It Does
Color-codes Parking (`OST_Parking`) elements grouped by their `Type Mark` parameter, supporting two modes:
1. **Filled Regions (Active View)** — Places colour-coded `FilledRegion`s under each parking stall in the active plan/2D view (ideal when parking families only contain model/symbolic lines).
2. **View Filters (View Templates)** — Creates `ParameterFilterElement` view filters and applies solid fill and/or line colour overrides to selected View Templates.

## How to Use
1. Open a plan/2D view (for Filled Regions) or any writable project view (for View Filters) and click **Parking Filter**.
2. Choose **Filled Regions (Active View)** or **View Filters (View Templates)**.
3. Review or customise each detected `Type Mark` colour using the colour swatch picker or hex input (and in Filled Regions mode, choose `<Auto from Colour>` or an existing `FilledRegionType`, plus transparency and **Replace previous in view**).
4. Apply (and for View Filters, pick the target View Templates).

## Features
- **Colour Picker & Hex Input**: Every detected Parking `Type Mark` is pre-assigned an evenly spaced default colour. Click the colour swatch to open the Windows colour picker or type a hex code (e.g. `#3A86FF` or `3A86FF`).
- **Use Existing Filled Regions**: In Filled Regions mode, choose `<Auto from Colour>` to create/update a `FilledRegionType` per Type Mark, or pick any existing `FilledRegionType` in the project.
- **500+ Stall Performance**: Caches local family geometry bounds once per `FamilySymbol`, processes only stalls visible in the active view, uses invisible boundary lines, and creates all regions in a single transaction.
- **Clean Refresh**: Tags generated regions so re-running with **Replace previous in view** replaces old regions without duplicating them.
- **Transparency Control**: Default `60%` surface transparency keeps parking stripes and numbers readable underneath.

## Requirements & Notes
- Target: Revit 2024+ / pyRevit
- Must be run in a writable project document containing Parking family types with `Type Mark` values.
