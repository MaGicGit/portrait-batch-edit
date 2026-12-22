"""Local, read-only proof images for the exact geometry used at delivery."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

from PIL import Image

from . import frame_geometry, framing
from .formats import digest, load_json


def _publish(folder, frame):
    buf = io.BytesIO()
    frame.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
    frame.save(buf, format="PNG", icc_profile=frame.info.get("icc_profile"))
    data = buf.getvalue()
    stamp = hashlib.sha256(data).hexdigest()
    path = folder / (stamp + ".png")
    if path.resolve() != path:
        raise ValueError("裁剪样片不能重定向")
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError("构图样片内容已改变，请重新打样")
    else:
        with path.open("xb") as stream:
            stream.write(data)
    return str(path)


def make(run, photo, row, path, stamp):
    folder = run / "framing"
    if folder.resolve() != folder:
        raise ValueError("构图样片目录不能重定向")
    folder.mkdir(exist_ok=True)
    specs = [frame_geometry.resolve(photo, ratio, row["size"]) for ratio, _ in framing.selected_frames(photo)]
    key = digest([photo["source_path"], stamp, specs])
    index = folder / (key + ".json")
    if index.is_file():
        record = load_json(index)
        if record["key"] != key or [p["spec"] for p in record["proofs"]] != specs:
            raise ValueError("构图样片清单与当前版本不符")
        for proof in record["proofs"]:
            preview = Path(proof["path"])
            if (preview.parent != folder or preview.resolve() != preview or
                    hashlib.sha256(preview.read_bytes()).hexdigest() + ".png" != preview.name):
                raise ValueError("构图样片已改变，请重新打样")
        return record["proofs"]
    proofs = []
    with Image.open(path) as image:
        if list(image.size) != row["size"]:
            raise ValueError("构图样片输入尺寸不一致")
        for spec in specs:
            frame = frame_geometry.render(image, spec)
            proofs.append(dict(path=_publish(folder, frame), spec=spec))
    with index.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump({"key": key, "proofs": proofs}, stream, sort_keys=True, ensure_ascii=False, indent=2)
    return proofs
