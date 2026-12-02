# Survey Alignment

## What It Does
Manages project shared coordinates in two modes:
1. **Acquire from Linked DWG**: Pick a linked DWG instance to acquire its shared coordinates (`doc.AcquireCoordinates`), with single-placement validation, geographic CRS warnings, and optional point inspection.
2. **Specify at Control Point**: Pick a model control point and enter Easting, Northing, Elevation (in metres), and rotation angle (in degrees) to set the active project location (`SetProjectPosition`).

## How to Use
1. Open a writable project document (work on a backup copy if testing coordinate changes) and click **Survey Alignment**.
2. Choose **Acquire coordinates from linked survey DWG** or **Specify coordinates at a picked control point**.
3. Follow the prompt to pick the linked survey DWG (positioned correctly relative to the building) or pick a model control point and enter Easting, Northing, Elevation (m), and rotation (°).

## Requirements & Notes
- Target: Revit 2024+ / pyRevit
- Must be run in a writable project document.
