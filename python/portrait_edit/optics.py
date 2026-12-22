"""Per-photo Lightroom requests and readbacks, independent of creative slider offsets."""

from pathlib import Path

from .formats import load_json


DEVELOP = load_json(Path(__file__).with_name("develop-settings.json"))
TARGETS = DEVELOP["lens_correction"]
SWITCHES = {"AutoLateralCA": "移除色差", "LensProfileEnable": "启用配置文件校正"}


def plan(source):
    baseline = source.get("current_settings") or {}
    current = {k: baseline.get(k) for k in SWITCHES}
    if any(v is not None and (isinstance(v, bool) or v not in (0, 1)) for v in current.values()):
        raise ValueError(f'{source["source_path"]} · 镜头校正开关读数无效')
    return {"camera_model": source.get("camera_model") or "", "lens": source.get("lens") or "",
            "file_format": source.get("file_format") or "", "current": current, "settings": TARGETS.copy()}


def describe(request):
    camera = request["camera_model"] or "机身未记录"
    lens = request["lens"] or "镜头未记录，需核实匹配结果"
    states = {0: "关", 1: "开", None: "未记录"}
    controls = "，".join(f'{name}（{states[request["current"][k]]} → 开）' for k, name in SWITCHES.items())
    text = f'{camera} / {lens}。{controls}。由 Lightroom 按本片元数据匹配，检查配置文件、轮廓和画面四角。'
    if request["file_format"].upper() in {"JPEG", "JPG", "TIFF", "TIF", "PNG", "PSD", "WEBP"}:
        text += "检查是否已有机内校正，避免重复修正。"
    return text


def review(rows):
    """Expose unresolved matches even when only a CLI summary is visible."""
    return [dict(source_path=r["source_path"], uuid=r["uuid"], detail=r["lens_detail"])
            for r in rows if r.get("lens_status") == "review"]
