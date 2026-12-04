# Studio Kennon Code Repository

This repository contains Studio Kennon's Revit pyRevit extension and a
ComfyUI workflow.

> **Status: in BETA. PERPEPTUALLY** Several tools change project data, view templates,
> shared coordinates, or export files. Test them on a copy of a project first.

## Contents

| Area | Description |
| --- | --- |
| [StudioKennonQOL.extension](StudioKennonQOL.extension/) | A pyRevit extension that adds the **Studio Kennon QOL** tab to Revit. |
| [ComfyUI Workflows](ComfyUI%20Workflows/) | Reusable ComfyUI workflows, including SeedVR2 image upscaling. |
| [LICENSE](LICENSE) | MIT license. |

## Studio Kennon QOL (pyRevit)

The extension is organised into the following ribbon panels.

| Panel | Tool | What it does |
| --- | --- | --- |
| Cleaner | [DWG Cleaner](StudioKennonQOL.extension/Studio%20Kennon%20QOL.tab/Cleaner.Panel/DWG%20Cleaner.pushbutton/README.md) | Audits linked and imported CAD instances in a project and produces an interactive report and optional CSV. Read-only. |
| Cleaner | [Tracer](StudioKennonQOL.extension/Studio%20Kennon%20QOL.tab/Cleaner.Panel/Tracer.pushbutton/README.md) | Converts a selected imported CAD instance into a Detail Item family (`.rfa`) for tracing or cleanup. |
| Export | [Export Sheets](StudioKennonQOL.extension/Studio%20Kennon%20QOL.tab/Export.Panel/Export%20Sheets.pushbutton/README.md) | Exports sheets to PDF and/or DWG in drawing-index order. Supports host and linked models, custom naming, combined PDFs, and variable paper sizes. |
| Filters | [Ceiling Filter](StudioKennonQOL.extension/Studio%20Kennon%20QOL.tab/Filters.panel/Ceiling%20Filter.pushbutton/README.md) | Creates and applies colour-coded View Filters based on ceiling height offsets. |
| Filters | [Parking Filter](StudioKennonQOL.extension/Studio%20Kennon%20QOL.tab/Filters.panel/Parking%20Filter.pushbutton/README.md) | Colour-codes parking by `Type Mark` using Filled Regions or View Template filters. |
| Filters | [W Filter](StudioKennonQOL.extension/Studio%20Kennon%20QOL.tab/Filters.panel/W%20Filter.pushbutton/README.md) | Creates wall filters for `W1`, `W2`, `W3`, and similar Type Marks, including diagonal hatches for odd numbers. |
| Filters | [WT Filter](StudioKennonQOL.extension/Studio%20Kennon%20QOL.tab/Filters.panel/WT%20Filter.pushbutton/README.md) | Creates wall filters for `WT-E##`, `WT-I##`, and `LT-##` Type Marks with crosshatch, diagonal, or solid overrides. |
| Numbering | [Number Parking](StudioKennonQOL.extension/Studio%20Kennon%20QOL.tab/Numbering.panel/Number%20Parking.pushbutton/README.md) | Numbers parking stalls along a picked path and writes the sequence to a chosen parameter. |
| Renaming | [Rename](StudioKennonQOL.extension/Studio%20Kennon%20QOL.tab/Renaming.Panel/Rename.pushbutton/README.md) | Batch-renames views with tokenised patterns, preview, and duplicate-name validation. |
| Survey | [Survey Alignment](StudioKennonQOL.extension/Studio%20Kennon%20QOL.tab/Survey.Panel/Survey.pushbutton/README.md) | Acquires coordinates from a linked DWG or sets shared coordinates at a control point. |

See the [extension README](StudioKennonQOL.extension/README.md) for the
complete panel and tool overview.

### Requirements

- Revit 2024 or later
- pyRevit

### Install

1. Download or clone this repository.
2. Locate the `StudioKennonQOL.extension` folder in this repository.
3. Copy or move that **whole folder** into
   `%APPDATA%\pyRevit\Extensions`.
4. In Revit, open the pyRevit tab and click **Reload**.

The folder directly inside `Extensions` must be named
`StudioKennonQOL.extension` and contain `Studio Kennon QOL.tab`.

```text
%APPDATA%\pyRevit\Extensions\
└── StudioKennonQOL.extension\
    ├── README.md
    └── Studio Kennon QOL.tab\
        ├── Cleaner.Panel\
        ├── Export.Panel\
        ├── Filters.panel\
        ├── Numbering.panel\
        ├── Renaming.Panel\
        └── Survey.Panel\
```

For pyRevit CLI installation:

```text
pyrevit extend ui StudioKennonQOL https://github.com/gphung-kennon/Studio-Kennon-Code-Repo.git
```

Reload pyRevit or restart Revit after installation or updates.

### Repository layout

```text
Studio-Kennon-Code-Repo/
├── StudioKennonQOL.extension/
│   └── Studio Kennon QOL.tab/
│       ├── Cleaner.Panel/
│       ├── Export.Panel/
│       ├── Filters.panel/
│       ├── Numbering.panel/
│       ├── Renaming.Panel/
│       └── Survey.Panel/
├── ComfyUI Workflows/
│   └── SeedVR Upscale/
├── LICENSE
└── README.md
```

Each pyRevit `.pushbutton` folder contains:

| File | Purpose |
| --- | --- |
| `script.py` | Tool implementation. |
| `bundle.yaml` | Ribbon title and tooltip. |
| `icon.png` / `icon.dark.png` | Light and dark theme icons. |
| `README.md` | Tool-specific documentation. |

## ComfyUI Workflows

### [SeedVR2 Upscaler](ComfyUI%20Workflows/SeedVR%20Upscale/README.md)

The SeedVR Upscale workflow uses SeedVR2 to upscale images with ComfyUI.
It includes model setup instructions, a configurable target length, and an
original-versus-upscaled comparison.

- Workflow:
  [Upscale VRSEED.json](ComfyUI%20Workflows/SeedVR%20Upscale/Upscale%20VRSEED.json)
- Documentation:
  [SeedVR Upscale README](ComfyUI%20Workflows/SeedVR%20Upscale/README.md)

## Contributing

1. Clone the repository.
2. Register the repository's `StudioKennonQOL.extension` folder, or clone it
   into a custom pyRevit Extensions folder, under a folder name ending in
   `.extension`.
3. Put new tools inside the appropriate `.panel` folder under
   `Studio Kennon QOL.tab`.
4. Include `script.py`, `bundle.yaml`, icons, and a tool README.
5. Reload pyRevit in Revit to test.

## License

MIT. See [LICENSE](LICENSE).
