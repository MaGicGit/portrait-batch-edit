// Photoshop ExtendScript. COM passes only verified file URIs and numeric geometry.
(function (args) {
    var input = new File(args[0]), folder = new Folder(args[1]);
    var psd = new File(folder.absoluteURI + "/retouch.psd");
    var png = new File(folder.absoluteURI + "/retouch.png");
    var rows = args[4] === "0" ? [] : String(args[4]).split("|");
    var regions = args[5] === "0" ? [] : String(args[5]).split("|");
    if (!input.exists || !/^copy_\d{5,}\.png$/.test(input.name) ||
        !folder.exists || psd.exists || png.exists || rows.length > 12 || regions.length > 12 ||
        !(rows.length + regions.length)) {
        throw Error("Invalid render or output folder");
    }

    var dialogs = app.displayDialogs, units = app.preferences.rulerUnits;
    var previous = app.documents.length ? app.activeDocument : null;
    var doc = null, openIds = {}, i;
    function skinRegion(row, index, base) {
        // Only integers arrive over COM. No plan text is evaluated or used for paths.
        if (!/^\d+,\d+,\d+(,-?\d+){4}(,\d+){4}(,\d+,\d+){3,12}$/.test(row)) {
            throw Error("Invalid skin coordinates");
        }
        var f = row.split(","), j;
        for (j = 0; j < f.length; j++) f[j] = Number(f[j]);
        var feather = f[0], radius = f[1], smooth = f[2], light = f[3];
        var red = f[4], green = f[5], blue = f[6], match = f[7];
        if (feather < 1 || feather > 60 || radius < 3 || radius > 32 || smooth > 24 ||
            Math.abs(light) > 12 || Math.max(Math.abs(red), Math.abs(green), Math.abs(blue)) > 24 ||
            match > 32 || Math.max(f[8], f[9], f[10]) > 255 || (match && (red || green || blue))) {
            throw Error("Invalid skin parameters");
        }
        var outer = [], inner = [], cx = 0, cy = 0;
        for (j = 11; j < f.length; j += 2) {
            if (f[j] < 3 || f[j+1] < 3 || f[j] > Number(args[2])-3 || f[j+1] > Number(args[3])-3) {
                throw Error("Skin coordinates outside render");
            }
            outer.push([f[j], f[j+1]]);
            cx += f[j];
            cy += f[j+1];
        }
        cx /= outer.length;
        cy /= outer.length;
        for (j = 0; j < outer.length; j++) {
            inner.push([0.78 * outer[j][0] + 0.22 * cx, 0.78 * outer[j][1] + 0.22 * cy]);
        }
        function selectSkin() {
            doc.selection.select(inner, SelectionType.REPLACE, feather, true);
            doc.selection.select(outer, SelectionType.INTERSECT, 0, false);
        }
        function isolate(layer, title, mode, opacity) {
            selectSkin();
            doc.selection.invert();
            doc.selection.clear();
            doc.selection.deselect();
            layer.name = "Skin " + index + " - " + title;
            layer.blendMode = mode;
            layer.opacity = opacity;
        }
        // Each copy is inserted immediately above the untouched render. With the
        // color and luminosity modes separated, neither replaces the other.
        var layer;
        if (smooth) {
            layer = base.duplicate();
            doc.activeLayer = layer;
            // Inverted, band-limited high pass. Blur only the high-pass layer
            // so fine pores and the broad lighting gradient remain in the base.
            layer.applyHighPass(radius);
            layer.applyGaussianBlur(radius / 3);
            layer.invert();
            isolate(layer, "Texture", BlendMode.LINEARLIGHT, smooth);
        }
        if (red || green || blue || match) {
            layer = base.duplicate();
            doc.activeLayer = layer;
            if (match) {
                var color = new SolidColor();
                color.rgb.red = f[8];
                color.rgb.green = f[9];
                color.rgb.blue = f[10];
                doc.selection.selectAll();
                doc.selection.fill(color, ColorBlendMode.NORMAL, 100, false);
                doc.selection.deselect();
            } else {
                var half = [Math.round(red/2), Math.round(green/2), Math.round(blue/2)];
                layer.adjustColorBalance(half, [red, green, blue], half, true);
            }
            isolate(layer, match ? "Match" : "Color", BlendMode.COLORBLEND, match || 65);
        }
        if (light) {
            layer = base.duplicate();
            doc.activeLayer = layer;
            layer.adjustCurves([[0, 0], [64, 64+light], [128, 128+light], [192, 192+light], [255, 255]]);
            isolate(layer, light > 0 ? "Dodge" : "Burn", BlendMode.LUMINOSITY, 100);
        }
    }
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
        for (i = 0; i < regions.length; i++) {
            skinRegion(regions[i], i + 1, base);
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
