"""Names and attenuation shared by the Photoshop worker, retry loop and audit log."""

from __future__ import annotations

COLORS = ("red", "warmth", "tint", "match")
EFFECTS = ("light", "contrast", "color", "desaturate", "sharpen", "denoise", "blur",
           "frequency_low", "frequency_high", "clone")


class LayerIssue(ValueError):
    """An attributable quality failure. Host, input and integrity errors must never be retried as such."""

    def __init__(self, layer, message):
        super().__init__(message)
        self.layer = layer


def parts(step):
    if step["action"] == "clone_patch":
        return ["patch"]
    if step["action"] == "clone_region":
        return ["clone"]
    fields = {part(k) for k in step["adjustments"]}
    return [k for k in ("smooth", *EFFECTS) if k in fields]


def part(field):
    return "color" if field in COLORS else field


def initial(steps):
    return {s["id"] + "." + key: 100 for s in steps for key in parts(s)}


def enabled(steps, levels):
    """Rebuild from the original recipe every time, never from a previously retouched PNG."""
    if levels.keys() != initial(steps).keys() or any(type(v) is not int or v not in (100, 50, 0)
                                                     for v in levels.values()):
        raise ValueError("精修图层记录异常")
    active = []
    for step in steps:
        factors = {k: levels[step["id"] + "." + k] for k in parts(step)}
        if not any(factors.values()):
            continue
        item = dict(step, _opacity=factors)
        if "adjustments" in step:
            item["adjustments"] = {k: v for k, v in step["adjustments"].items() if factors[part(k)]}
            if not {"frequency_low", "frequency_high"}.intersection(item["adjustments"]):
                item.pop("face_width", None)
        active.append(item)
    return active


def opacity(step, key, value=100):
    return max(1, round(value * step.get("_opacity", {}).get(key, 100) / 100))


def number(step, fallback):
    return int(step["id"][1:]) if "id" in step else fallback
