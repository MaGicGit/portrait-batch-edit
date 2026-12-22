# Lightroom Classic SDK notes

Verified SDK concepts used by the plugin:
- `LrCatalog:getTargetPhoto()` can be used to ensure a photo is selected before relying on `getTargetPhotos()`.
- `LrCatalog:getTargetPhotos()` returns selected photos, or the whole filmstrip if no selection exists; always guard against no explicit target.
- `LrCatalog:setSelectedPhotos(activePhoto, otherSelectedPhotos)` sets selection.
- `LrCatalog:createVirtualCopies(copyName)` creates virtual copies for currently selected photos and must run in an asynchronous `LrTasks` task.
- `LrPhoto:requestJpegThumbnail(width, height, callback)` asynchronously requests a rendered JPEG preview.
- `LrPhoto:applyDevelopSettings(settings, historyName)` applies global Develop settings.
- For display, read the per-photo `cameraModel` and `lens` with [LrPhoto:getFormattedMetadata](https://lrc.mcor.dev/modules/LrPhoto.html). Do not parse the display strings to select a lens profile.
- The [Develop parameter list](https://lrc.mcor.dev/modules/LrDevelopController.html) includes `AutoLateralCA` and `LensProfileEnable`. The project follows the built-in Lightroom Classic 13.4 preset `Resources/Settings/Adobe/Presets/Optics/Optics - Lens + CA Correction.xmp`, requesting both switches at 1 and `LensProfileSetup` set to `LensDefaults`. Let Lightroom resolve the defaults for each copy. A switch alone does not establish that a matching profile exists. Check readbacks and review the render. See [Adobe lens profile support](https://helpx.adobe.com/x-productkb/multi/lens-profile-support.html).
- Lens Blur relies on depth information. A controller parameter for the active selection does not establish a safe settings table for a specific virtual copy. Record the required steps for manual review.
- `LrDevelopController.createNewMask("aiSelection", subtype)` exists from SDK 11.0 and must be called while Develop module is active.
- `LrPhoto` Develop settings include `MaskGroupBasedCorrections` from SDK 11.0, but the mask-group payload schema is not treated as a stable public contract here.

The plugin deliberately does not write `MaskGroupBasedCorrections` or automate local masks. Confirm exact API details against the SDK distributed with the installed Lightroom Classic version.
