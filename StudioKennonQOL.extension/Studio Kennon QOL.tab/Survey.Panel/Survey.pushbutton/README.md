# Survey Alignment

## What It Does
Manages project shared coordinates in two modes:
1. **Acquire from Linked DWG**: Pick a linked DWG instance to acquire its shared coordinates (`doc.AcquireCoordinates`), with single-placement validation, geographic CRS warnings, and optional point inspection.
2. **Specify at Control Point**: Pick a model control point and enter Easting, Northing, Elevation (in metres), and rotation angle (in degrees) to set the active project location (`SetProjectPosition`).

## Requirements & Notes
- Target: Revit 2024+ / pyRevit
- Must be run in a writable project document.
