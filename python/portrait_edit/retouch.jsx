// Photoshop ExtendScript. COM passes only verified file URIs and numeric geometry.
(function (args) {
    var input = new File(args[0]), folder = new Folder(args[1]);
    var psd = new File(folder.absoluteURI + "/retouch.psd");
    var png = new File(folder.absoluteURI + "/retouch.png");
    var rows = String(args[4]).split("|");
    if (!input.exists || !/^copy_\d{5,}\.png$/.test(input.name) ||
        !folder.exists || psd.exists || png.exists || rows.length > 12) {
        throw Error("Invalid render or output folder");
    }

    var dialogs = app.displayDialogs, units = app.preferences.rulerUnits;
    var previous = app.documents.length ? app.activeDocument : null;
    var doc = null, openIds = {}, i;
    for (i = 0; i < app.documents.length; i++) {
        openIds[app.documents[i].id] = true;
    }
    try {
        app.displayDialogs = DialogModes.NO;
        app.preferences.rulerUnits = Units.PIXELS;
        var opened = app.open(input);
        if (openIds[opened.id]) throw Error("The render is already open in Photoshop");
        doc = opened;
        if (doc.fullName.fsName !== input.fsName || doc.mode !== DocumentMode.RGB ||
            doc.width.as("px") !== Number(args[2]) || doc.height.as("px") !== Number(args[3])) {
            throw Error("Unexpected Photoshop document or dimensions");
        }
        var base = doc.activeLayer;
        for (i = 0; i < rows.length; i++) {
            if (!/^\d+(,\d+){4}$/.test(rows[i])) throw Error("Invalid patch");
            var fields = rows[i].split(",");
            var x = Number(fields[0]), y = Number(fields[1]), r = Number(fields[4]);
            var sx = Number(fields[2]), sy = Number(fields[3]);
            var layer = base.duplicate();
            doc.activeLayer = layer;
            layer.name = "Patch " + (i + 1);
            // Retain a feathered circle on a separate layer, sampling the untouched base.
            var polygon = [];
            for (var j = 0; j < 32; j++) {
                var angle = Math.PI * j / 16;
                polygon.push([sx + r * Math.cos(angle), sy + r * Math.sin(angle)]);
            }
            doc.selection.select(polygon, SelectionType.REPLACE, Math.max(0.5, r / 5), true);
            doc.selection.invert();
            doc.selection.clear();
            doc.selection.deselect();
            layer.translate(x - sx, y - sy);
        }
        var options = new PhotoshopSaveOptions();
        options.layers = true;
        options.embedColorProfile = true;
        doc.saveAs(psd, options, true, Extension.LOWERCASE);
        doc.flatten();
        var pngOptions = new PNGSaveOptions();
        pngOptions.compression = 4;
        doc.saveAs(png, pngOptions, true, Extension.LOWERCASE);
        return "retouched";
    } finally {
        try {
            if (doc) doc.close(SaveOptions.DONOTSAVECHANGES);
        } finally {
            app.preferences.rulerUnits = units;
            app.displayDialogs = dialogs;
            if (previous) app.activeDocument = previous;
        }
    }
}(arguments));
