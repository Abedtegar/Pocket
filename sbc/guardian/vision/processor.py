"""Olah satu frame: decode -> preprocess -> YOLO -> anotasi + encode (bila perlu).

Dipakai oleh proses vision terpisah (worker.py) atau langsung di thread pipeline (vision.process: false).
"""
from __future__ import annotations

import time

import cv2
import numpy as np

from .detector import draw_detections
from .preprocess import PreprocessConfig, Preprocessor


class FrameProcessor:
    def __init__(self, detector=None):
        self.detector = detector
        self.pre = Preprocessor()

    def process(self, jpeg: bytes, pre_cfg: PreprocessConfig, opts: dict) -> dict | None:
        """opts: detect, conf, wake_conf, iou, targets, view, given. Hasil None bila JPEG rusak.

        dets = deteksi >= conf (koordinat frame hasil preprocess); candidate = ada kelas target >= wake_conf.
        JPEG hasil hanya dibuat bila ada penonton atau ada deteksi (hemat CPU).
        given = deteksi dari HP (vision/assist.py): YOLO dilewati, di sini tinggal digambar.
        """
        t0 = time.perf_counter()
        img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return None
        t1 = time.perf_counter()
        self.pre.set_config(pre_cfg)
        proc = self.pre.apply(img)
        t2 = time.perf_counter()
        lat = {"decode": (t1 - t0) * 1000, "preprocess": (t2 - t1) * 1000}
        targets = set(opts["targets"])
        dets: list[dict] = []
        candidate = False
        given = opts.get("given")
        if given is not None or (self.detector is not None and opts["detect"]):
            if given is None:
                found, t = self.detector.detect(proc, min(opts["conf"], opts["wake_conf"]), opts["iou"])
                lat.update(t)
            else:
                found = given
            candidate = any(not targets or d["label"] in targets for d in found)
            dets = [d for d in found if d["conf"] >= opts["conf"]]
        lat["total"] = (time.perf_counter() - t0) * 1000
        out = None
        if opts["view"] or dets:
            vis = draw_detections(proc.copy(), dets, targets) if dets else proc
            ok, buf = cv2.imencode(".jpg", vis, [cv2.IMWRITE_JPEG_QUALITY, 80])
            out = buf.tobytes() if ok else None
        h, w = img.shape[:2]
        return {"w": w, "h": h, "lat": lat, "dets": dets, "candidate": candidate, "jpeg": out}
