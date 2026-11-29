import hashlib
import re
from pathlib import Path

import numpy as np
from PIL import ImageOps

from .core import ROOT, config
from .sampling import cached, open_frame

SMART_VERSION = 1


class SmartModel:
    def __init__(self, options):
        from onnxruntime import InferenceSession, SessionOptions
        model = ROOT / Path(options.get("smart_model") or "").expanduser()
        if not model.is_file():
            raise ValueError("Set smart_model in config.json to a local ONNX model.")
        with model.open("rb") as source:
            self.version = (SMART_VERSION, hashlib.file_digest(source, "sha256").hexdigest())
        settings = SessionOptions()
        settings.intra_op_num_threads = 2
        settings.inter_op_num_threads = 1
        self.session = InferenceSession(str(model), sess_options=settings, providers=["CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0]
        shape = self.input.shape
        if len(shape) != 4 or shape[1] != 3 or self.input.type != "tensor(float)":
            raise ValueError("Smart Mode requires a float32 NCHW RGB vision model.")
        if isinstance(shape[0], int) and shape[0] != 1:
            raise ValueError("Use a model with a dynamic batch dimension or a fixed batch of one.")
        self.batch = 1 if shape[0] == 1 else max(1, min(16, int(options.get("smart_batch_size", 1))))
        self.width, self.height = (value if isinstance(value, int) and value > 0 else 224 for value in shape[2:][::-1])
        if max(self.width, self.height) > 1024:
            raise ValueError("Choose a lightweight model that accepts images up to 1024 pixels.")
        self.labels = options.get("smart_labels") or []
        if not self.labels and options.get("smart_labels_file"):
            path = ROOT / Path(options["smart_labels_file"]).expanduser()
            self.labels = [re.sub(r"^n\d{8}\s+", "", line.strip()) for line in path.read_text(
                encoding="utf-8-sig").splitlines() if line.strip()]
        self.names = [output.name for output in self.session.get_outputs()]
        self.feature_output = options.get("smart_embedding_output") or self.names[0]
        self.label_output = options.get("smart_classification_output") or self.names[0]
        self.version += (self.feature_output, self.label_output, tuple(self.labels))

    def frame(self, item):
        image = open_frame(item["path"], item["kind"], item["analysis"].get("frame_ms", 0))
        return ImageOps.fit(image, (self.width, self.height))

    def infer(self, images):
        rgb = np.asarray([np.asarray(image) for image in images],
                         dtype=np.float32) / 255
        inputs = (rgb - np.array([.485, .456, .406], dtype=np.float32)) / np.array([.229, .224, .225], dtype=np.float32)
        outputs = self.session.run(None, {self.input.name: inputs.transpose(0, 3, 1, 2).copy()})
        output = dict(zip(self.names, outputs))
        vectors = np.asarray(output[self.feature_output]).reshape(len(images), -1)
        if not 2 <= vectors.shape[1] <= 8192 or not np.all(np.isfinite(vectors)):
            raise ValueError("The configured embedding output must contain 2–8192 finite features per image.")
        norms = np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-8)
        scores = np.asarray(output[self.label_output]).reshape(len(images), -1)
        for vector, row in zip(vectors / norms, scores):
            labels = []
            if len(self.labels) == len(row) and np.all(np.isfinite(row)):
                probabilities = np.exp(row - row.max())
                probabilities /= probabilities.sum()
                labels = [{"label": self.labels[index], "score": float(probabilities[index])}
                          for index in np.argsort(probabilities)[-3:][::-1]]
            yield {"embedding": vector.tolist(), "labels": labels}


def enhance(store, items, force=False, report=lambda *args: None):
    try:
        model = SmartModel(config())
    except Exception as error:
        return items, [f"Smart Mode fell back to Fast Mode. {error}"]
    groups, warnings = [], []
    for start in range(0, len(items), model.batch):
        report(start, len(items), "Computing local image embeddings")
        group = items[start:start + model.batch]
        deferred = None
        def compute(index):
            nonlocal deferred
            if deferred is None:
                frames = [model.frame(item) for item in group]
                deferred = list(model.infer(frames))
            return deferred[index]
        try:
            results = [cached(store, item, "smart", model.version, lambda: compute(index), force)
                       for index, item in enumerate(group)]
            groups.extend({**item, "smart": result} for item, result in zip(group, results))
        except Exception as error:
            warnings.append(f"Smart Mode skipped a batch. {error}")
            groups.extend(group)
    try:
        associate(groups)
    except ValueError as error:
        warnings.append(f"Smart Mode could not match event embeddings. {error}")
    return groups, warnings


def associate(items):
    known = [item for item in items if item.get("day") and "smart" in item]
    if not known:
        return
    matrix = np.asarray([item["smart"]["embedding"] for item in known], dtype=np.float32)
    for item in items:
        if item.get("day") or item["kind"] != "video" or "smart" not in item:
            continue
        scores = matrix @ item["smart"]["embedding"]
        index = int(scores.argmax())
        if scores[index] >= .55:
            item["suggestion"] = {"day": known[index]["day"], "event": known[index]["event"],
                                  "similarity": round(float(scores[index]), 3)}


def semantic_duplicate(a, b):
    if "smart" not in a or "smart" not in b:
        return False
    return float(np.dot(a["smart"]["embedding"], b["smart"]["embedding"])) > .96
