"""Export the open Fusion design into the repo's enclosure/ folder.

    enclosure/on-air.step          the whole design, for remixing
    enclosure/print/<part>.3mf     one per distinct part, for printing
    enclosure/print/<part>.stl     the same parts, for older tools

A part is a visible solid body. A component used several times is exported
once, with the count in its name: connector-x4.3mf. Files are written as the
parts sit in their component, so orient them for the print bed in Fusion.

Run it from Fusion: Utilities > Add-Ins > Scripts and Add-Ins, + > Script or
add-in from device, pick this folder, then Run. It lists what it will write
and asks before writing anything.
"""

import os
import re
import traceback

import adsk.core
import adsk.fusion

EXPORT_STL = True
STEP_NAME = "on-air.step"

OUT_DIR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                        "..", "..", "..", "enclosure"))
PRINT_DIR = os.path.join(OUT_DIR, "print")


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "part"


def _parts(design):
    """[(file stem, body)] for every visible solid body, one per component use."""
    root = design.rootComponent
    parts = []
    taken = set()
    for comp in design.allComponents:
        if comp == root:
            copies = 1
        else:
            copies = sum(1 for occ in root.allOccurrencesByComponent(comp) if occ.isVisible)
            if copies == 0:
                continue
        bodies = [b for b in comp.bRepBodies if b.isSolid and b.isLightBulbOn]
        for body in bodies:
            if comp == root:
                name = body.name
            elif len(bodies) == 1:
                name = comp.name
            else:
                name = comp.name + " " + body.name
            stem = _slug(name)
            if copies > 1:
                stem += "-x%d" % copies
            unique, n = stem, 2
            while unique in taken:
                unique, n = "%s-%d" % (stem, n), n + 1
            taken.add(unique)
            parts.append((unique, body))
    return parts


def _export_mesh(export_mgr, body, path, stl):
    if stl:
        opts = export_mgr.createSTLExportOptions(body, path)
        opts.isBinaryFormat = True
    else:
        opts = export_mgr.createC3MFExportOptions(body, path)
    if hasattr(opts, "meshRefinement"):
        opts.meshRefinement = adsk.fusion.MeshRefinementSettings.MeshRefinementHigh
    if hasattr(opts, "sendToPrintUtility"):
        opts.sendToPrintUtility = False
    if not export_mgr.execute(opts):
        raise RuntimeError("Fusion would not export " + path)


def run(context):
    ui = None
    try:
        app = adsk.core.Application.get()
        ui = app.userInterface
        design = adsk.fusion.Design.cast(app.activeProduct)
        if not design:
            ui.messageBox("Open the design in the Design workspace first.")
            return

        parts = _parts(design)
        if not parts:
            ui.messageBox("No visible solid bodies to export.")
            return

        kinds = ".3mf and .stl" if EXPORT_STL else ".3mf"
        listing = "\n".join("    " + stem for stem, _ in parts)
        question = ("Export to %s:\n\n    %s\n\nand %s for each part in print/:\n\n%s\n\n"
                    "Existing files with these names are replaced. Continue?"
                    % (OUT_DIR, STEP_NAME, kinds, listing))
        answer = ui.messageBox(question, "Export model",
                               adsk.core.MessageBoxButtonTypes.YesNoButtonType,
                               adsk.core.MessageBoxIconTypes.QuestionIconType)
        if answer != adsk.core.DialogResults.DialogYes:
            return

        os.makedirs(PRINT_DIR, exist_ok=True)
        export_mgr = design.exportManager

        step = export_mgr.createSTEPExportOptions(os.path.join(OUT_DIR, STEP_NAME),
                                                  design.rootComponent)
        if not export_mgr.execute(step):
            raise RuntimeError("Fusion would not export the STEP file")

        written = set()
        for stem, body in parts:
            for ext in (".3mf", ".stl") if EXPORT_STL else (".3mf",):
                _export_mesh(export_mgr, body, os.path.join(PRINT_DIR, stem + ext),
                             stl=ext == ".stl")
                written.add(stem + ext)

        stale = sorted(f for f in os.listdir(PRINT_DIR)
                       if f.lower().endswith((".3mf", ".stl")) and f not in written)
        note = ""
        if stale:
            note = ("\n\nThese files in print/ are from an earlier export and no longer "
                    "match a part; delete them if the part is gone:\n\n    "
                    + "\n    ".join(stale))
        ui.messageBox("Exported %d parts and %s.%s" % (len(parts), STEP_NAME, note))
    except Exception:
        if ui:
            ui.messageBox("Export failed:\n\n" + traceback.format_exc())
