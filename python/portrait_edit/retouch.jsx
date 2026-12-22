// Photoshop ExtendScript. COM passes only verified file URIs and numeric geometry.
(function (args) {
    var input = new File(args[0]), folder = new Folder(args[1]);
    var psd = new File(folder.absoluteURI + "/retouch.psd");
    var png = new File(folder.absoluteURI + "/retouch.png");
    var rows = args[4] === "0" ? [] : String(args[4]).split("|");
    var regions = args[5] === "0" ? [] : String(args[5]).split("|");
    var details = args[6] === "0" ? [] : String(args[6]).split("|");
    if (!input.exists || !/^copy_\d{5,}\.png$/.test(input.name) ||
        !folder.exists || psd.exists || png.exists || rows.length > 12 || regions.length > 12 ||
        details.length > 96 || !(rows.length + regions.length + details.length)) {
        throw Error("Invalid render or output folder");
    }

    var dialogs = app.displayDialogs, units = app.preferences.rulerUnits;
    var previous = app.documents.length ? app.activeDocument : null;
    var doc = null, openIds = {}, i;
    function selection(f, start, feather) {
        var outer = [], inner = [], cx = 0, cy = 0, j;
        for (j = start; j < f.length; j += 2) {
            if (f[j] < 3 || f[j+1] < 3 || f[j] > Number(args[2])-3 || f[j+1] > Number(args[3])-3) {
                throw Error("Coordinates outside render");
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
        return function (layer, title, mode, opacity) {
            doc.selection.select(inner, SelectionType.REPLACE, feather, true);
            doc.selection.select(outer, SelectionType.INTERSECT, 0, false);
            doc.selection.invert();
            doc.selection.clear();
            doc.selection.deselect();
            layer.name = title;
            layer.blendMode = mode;
            layer.opacity = opacity;
        };
    }
    function skinRegion(row, base) {
        // Only integers arrive over COM. No plan text is evaluated or used for paths.
        if (!/^\d+,\d+,\d+,\d+,\d+,\d+(,-?\d+){4}(,\d+){4}(,\d+,\d+){3,12}$/.test(row)) {
            throw Error("Invalid skin coordinates");
        }
        var f = row.split(","), j;
        for (j = 0; j < f.length; j++) f[j] = Number(f[j]);
        var id = "P" + f.shift() + ".", lightOpacity = f.shift(), colorOpacity = f.shift();
        if (lightOpacity > 100 || colorOpacity > 65) throw Error("Invalid opacity");
        var feather = f[0], radius = f[1], smooth = f[2], light = f[3];
        var red = f[4], green = f[5], blue = f[6], match = f[7];
        if (feather < 1 || feather > 60 || radius < 3 || radius > 32 || smooth > 24 ||
            Math.abs(light) > 12 || Math.max(Math.abs(red), Math.abs(green), Math.abs(blue)) > 24 ||
            match > 32 || Math.max(f[8], f[9], f[10]) > 255 || (match && (red || green || blue))) {
            throw Error("Invalid skin parameters");
        }
        var isolate = selection(f, 11, feather);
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
            isolate(layer, id + "smooth", BlendMode.LINEARLIGHT, smooth);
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
            isolate(layer, id + "color", BlendMode.COLORBLEND, colorOpacity);
        }
        if (light) {
            layer = base.duplicate();
            doc.activeLayer = layer;
            layer.adjustCurves([[0, 0], [64, 64+light], [128, 128+light], [192, 192+light], [255, 255]]);
            isolate(layer, id + "light - " + (light > 0 ? "Dodge" : "Burn"), BlendMode.LUMINOSITY, lightOpacity);
        }
    }
    function detailLayer(row, base) {
        if (!/^\d+,\d+,\d+(,-?\d+){3},\d+(,\d+,\d+){3,12}$/.test(row)) throw Error("Invalid detail");
        var f = row.split(","), j;
        for (j = 0; j < f.length; j++) f[j] = Number(f[j]);
        var names = ["", "light", "contrast", "color", "desaturate", "sharpen", "denoise", "blur",
                     "frequency_low", "frequency_high", "clone"];
        var op = f[2], x = f[3], y = f[4], z = f[5], opacity = f[6];
        if (!names[op] || f[1] < 1 || f[1] > 60 || opacity < 1 || opacity > 100 ||
            (op !== 10 && (Math.abs(x) > 24 || Math.abs(y) > 56 || Math.abs(z) > 24))) {
            throw Error("Invalid detail parameters");
        }
        var isolate = selection(f, 7, f[1]);
        var layer = base.duplicate(), mode = BlendMode.LUMINOSITY, title = "P" + f[0] + "." + names[op];
        doc.activeLayer = layer;
        if (op === 1) {
            layer.adjustCurves([[0,0], [64,64+x], [128,128+x], [192,192+x], [255,255]]);
            title += x > 0 ? " - Dodge" : " - Burn";
        } else if (op === 2) {
            layer.adjustCurves([[0,0], [64,64-x], [128,128], [192,192+x], [255,255]]);
        } else if (op === 3) {
            var half = [Math.round(x/2), Math.round(y/2), Math.round(z/2)];
            layer.adjustColorBalance(half, [x,y,z], half, true);
            mode = BlendMode.COLORBLEND;
        } else if (op === 4) {
            layer.desaturate();
            mode = BlendMode.COLORBLEND;
        } else if (op === 5) {
            layer.applyUnSharpMask(y, x/10, 1);
        } else if (op === 6) {
            layer.applyDustAndScratches(x, 5);
            mode = BlendMode.NORMAL;
        } else if (op === 7) {
            layer.applyGaussianBlur(x);
            mode = BlendMode.NORMAL;
        } else if (op === 8 || op === 9) {
            // Keep the original as the reconstruction. Low-band correction is the
            // inverted residual of the blurred image. High corrects only its complement.
            if (op === 8) layer.applyGaussianBlur(x);
            layer.applyHighPass(op === 8 ? 2*x : x);
            layer.invert();
            mode = BlendMode.LINEARLIGHT;
        } else {
            layer.translate(x, y);
            mode = BlendMode.NORMAL;
        }
        isolate(layer, title, mode, opacity);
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
            if (!/^\d+(,\d+){6}$/.test(rows[i])) throw Error("Invalid patch");
            var fields = rows[i].split(",");
            var x = Number(fields[0]), y = Number(fields[1]), r = Number(fields[4]);
            var sx = Number(fields[2]), sy = Number(fields[3]);
            var layer = base.duplicate();
            doc.activeLayer = layer;
            layer.name = "P" + fields[5] + ".patch";
            layer.opacity = Number(fields[6]);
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
            skinRegion(regions[i], base);
        }
        for (i = 0; i < details.length; i++) detailLayer(details[i], base);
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
