"""One bounded child process per image. Only explicit prepare may download OCR weights."""

import hashlib
import json
import sys
import time
from importlib.metadata import version
from pathlib import Path
from urllib.parse import urlsplit

PARAMS = {
    "Global.log_level": "error",
    "Global.text_score": 0.01,
    "EngineConfig.onnxruntime.intra_op_num_threads": 2,
    "EngineConfig.onnxruntime.inter_op_num_threads": 1,
    "Det.ocr_version": "PP-OCRv5",
    "Det.model_type": "mobile",
    "Rec.ocr_version": "PP-OCRv5",
    "Rec.model_type": "mobile",
}


def manifest(root):
    return {
        "packages": {
            name: version(name)
            for name in ("rapidocr", "onnxruntime", "opencv-python-headless", "pillow")
        },
        "params": PARAMS,
        "files": {
            str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*"))
            if p.is_file() and p.name != "manifest.json"
        },
    }


def prepare(root):
    from rapidocr import RapidOCR

    root.mkdir(parents=True, exist_ok=True)
    engine = RapidOCR(params=engine_params(root))
    # RapidOCR 3.10 lazily loads each stage. Preparing must materialize all three,
    # including the recognizer even when a blank warm-up image has no detections.
    engine._load_det_model()
    engine._load_cls_model()
    engine._load_rec_model()
    result = manifest(root)
    (root / "manifest.json").write_text(json.dumps(result, sort_keys=True), encoding="utf-8")
    return result


def engine_params(root):
    from rapidocr import ModelType, OCRVersion

    params = {**PARAMS, "Global.model_root_dir": str(root)}
    for stage in ("Det", "Rec"):
        params[f"{stage}.ocr_version"] = OCRVersion.PPOCRV5
        params[f"{stage}.model_type"] = ModelType.MOBILE
    return params


def recognize(path, root):
    import cv2
    import numpy as np
    import requests
    from PIL import Image
    from rapidocr import RapidOCR

    # A missing model/dictionary fails instead of performing an untracked download.
    def offline(*args, **kwargs):
        raise RuntimeError("offline_worker")

    requests.sessions.Session.request = offline
    start = time.monotonic()
    engine = RapidOCR(params=engine_params(root))
    with Image.open(path) as image:
        pixels = cv2.cvtColor(np.array(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    output = engine(pixels)
    lines = [
        {"text": text, "confidence": float(score), "box": box.tolist()}
        for box, text, score in zip(
            output.boxes if output.boxes is not None else [], output.txts or [], output.scores or []
        )
    ]
    codes = decode_qr(pixels)
    return {"lines": lines, "qr_codes": codes, "elapsed_seconds": time.monotonic() - start}


def decode_qr(pixels):
    import cv2
    import numpy as np

    height, width = pixels.shape[:2]
    detectors = [cv2.QRCodeDetector(), cv2.QRCodeDetectorAruco()]
    codes = []
    conflicts = set()
    scales = [1, 0.5] + ([2] if width * height * 4 <= 16_000_000 else [])
    for scale in scales:
        image = pixels if scale == 1 else cv2.resize(pixels, None, fx=scale, fy=scale)
        for detector in detectors:
            _, decoded, points, _ = detector.detectAndDecodeMulti(image)
            if points is None:
                found, points = detector.detectMulti(image)
                decoded = [""] * len(points) if found else []
            for index, raw_box in enumerate(points if points is not None else []):
                box = raw_box / scale
                box[:, 0] = np.clip(box[:, 0], 0, width)
                box[:, 1] = np.clip(box[:, 1], 0, height)
                payload = decoded[index] if index < len(decoded) else ""
                if len(payload) > 4096:
                    payload = ""  # Overlong data is unresolved, never silently truncated.
                try:
                    parsed = urlsplit(payload)
                except ValueError:
                    parsed = urlsplit("")
                kind = "unresolved" if not payload else "text"
                if (
                    parsed.scheme in {"http", "https"}
                    and parsed.hostname
                    and not parsed.username
                    and not parsed.password
                    and not any(ord(c) < 32 for c in payload)
                ):
                    kind = "url"
                existing = next(
                    (
                        c
                        for c in codes
                        if np.linalg.norm(np.asarray(c["box"]).mean(axis=0) - box.mean(axis=0))
                        < max(5, np.linalg.norm(box[0] - box[2]) / 4)
                    ),
                    None,
                )
                result = {"payload": payload or None, "kind": kind, "box": box.tolist()}
                if existing is None:
                    codes.append(result)
                elif id(existing) in conflicts:
                    continue
                elif not existing["payload"] and payload:
                    existing.update(result)
                elif payload and existing["payload"] != payload:
                    existing.update(payload=None, kind="unresolved")
                    conflicts.add(id(existing))
    return codes


def main():
    try:
        mode, root, output, *args = sys.argv[1:]
        result = prepare(Path(root)) if mode == "prepare" else recognize(Path(args[0]), Path(root))
        data = json.dumps(result, ensure_ascii=False)
        if len(data.encode()) > 1_000_000:
            raise ValueError("output_limit")
        Path(output).write_text(data, encoding="utf-8")
    except Exception:
        # Native exceptions can include paths or untrusted input. Do not expose them.
        sys.exit(2)


if __name__ == "__main__":
    main()
