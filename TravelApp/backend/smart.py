import hashlib
import re
from json import JSONDecodeError
from subprocess import SubprocessError
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from .core import FOCUS_LABELS, ROOT, config
from .sampling import ANALYSIS_VERSION, cached, metrics, open_frame, thumbnail

SMART_VERSION = 1
FOCUS_VERSION = 1

# Each subject is scored independently against general and subject-specific negatives.
FOCUS_PROMPTS = {
    "landscape": ("a photo of a mountain landscape", "a wide natural landscape with sea, forests or lakes",
                  "an indoor still life photograph"),
    "human": ("a photo of a woman or a man, including a person in uniform", "a photo of people, a person, or a human face",
              "a still life, an animal, or a landscape"),
    "animal": ("a photo of a cat, dog, or pet", "a wildlife photograph of an animal or bird",
               "a photograph of a building or a street"),
    "city": ("a photo of a city street or downtown street scene", "a photo of a city skyline, buildings and traffic",
             "a landscape in the countryside"),
    "architecture": ("a photo of a building or landmark", "architectural photography of a church, temple, or building",
                     "a nature and wildlife photograph"),
    "food": ("a close-up photo of food or a drink", "a meal or a cup of coffee",
             "an outdoor photo of scenery or buildings"),
}
CLIP_MEAN = np.array([.48145466, .4578275, .40821073], dtype=np.float32)
CLIP_STD = np.array([.26862954, .26130258, .27577711], dtype=np.float32)


class FocusModel:
    def __init__(self, options):
        model = ROOT / Path(options.get("focus_model") or "data/models/focus-clip.onnx").expanduser()
        tokenizer = ROOT / Path(options.get("focus_tokenizer") or "data/models/focus-tokenizer.json").expanduser()
        for key, path in (("focus_model", model), ("focus_tokenizer", tokenizer)):
            if not path.is_file():
                raise ValueError(f"Missing {key}: {path.name}. Install the local CLIP files or choose Auto.")
        self.paths = model, tokenizer
        self.session = None
        self.text_embeddings = None
        digests = []
        for path in (model, tokenizer):
            with path.open("rb") as source:
                digests.append(hashlib.file_digest(source, "sha256").hexdigest())
        self.version = (FOCUS_VERSION, ANALYSIS_VERSION, tuple(digests), tuple(FOCUS_PROMPTS.items()))

    def load(self):
        try:
            from onnxruntime import InferenceSession, RunOptions, SessionOptions
            from tokenizers import Tokenizer
        except ImportError as error:
            raise ValueError(f"Install onnxruntime and tokenizers to use Custom Focus. {error}") from error
        model, tokenizer = self.paths
        settings = SessionOptions()
        settings.intra_op_num_threads = 2
        settings.inter_op_num_threads = 1
        session = InferenceSession(str(model), sess_options=settings, providers=["CPUExecutionProvider"])
        if {entry.name for entry in session.get_inputs()} != {"input_ids", "attention_mask", "pixel_values"} or not (
                {"image_embeds", "text_embeds"} <= {entry.name for entry in session.get_outputs()}):
            raise ValueError("Custom Focus requires the CLIP joint image/text ONNX export.")
        tokens = Tokenizer.from_file(str(tokenizer))
        tokens.enable_truncation(max_length=77)
        tokens.enable_padding(pad_id=tokens.token_to_id("<|endoftext|>"), pad_token="<|endoftext|>")
        prompts = [prompt for label in FOCUS_LABELS for prompt in FOCUS_PROMPTS[label]]
        encodings = tokens.encode_batch(prompts)
        self.text = {"input_ids": np.array([entry.ids for entry in encodings], dtype=np.int64),
                     "attention_mask": np.array([entry.attention_mask for entry in encodings], dtype=np.int64)}
        self.image_run = RunOptions()
        self.image_run.only_execute_path_to_fetches = True
        self.session = session

    def infer(self, image):
        if self.session is None:
            self.load()
        pixels = np.asarray(ImageOps.fit(image, (224, 224), Image.Resampling.BICUBIC), dtype=np.float32) / 255
        pixels = ((pixels - CLIP_MEAN) / CLIP_STD).transpose(2, 0, 1)[None].copy()
        inputs = {**self.text, "pixel_values": pixels}
        if self.text_embeddings is None:
            image_embeds, self.text_embeddings = self.session.run(["image_embeds", "text_embeds"], inputs)
        else:
            image_embeds, = self.session.run(["image_embeds"], inputs, self.image_run)
        return focus_scores(image_embeds, self.text_embeddings)


def focus_scores(image, text):
    if not np.all(np.isfinite(image)) or not np.all(np.isfinite(text)):
        raise ValueError("CLIP returned non-finite embeddings.")
    image_norm = np.linalg.norm(image)
    text_norms = np.linalg.norm(text, axis=1)
    if image_norm <= 0 or np.any(text_norms <= 0):
        raise ValueError("CLIP returned an empty embedding.")
    similarity = (text / text_norms[:, None]) @ (image.reshape(-1) / image_norm)
    scores = {}
    for label, (first, second, negative) in zip(FOCUS_LABELS, similarity.reshape(len(FOCUS_LABELS), 3)):
        margin = float(max(first, second) - negative)
        scores[label] = round(max(0., min(1., (margin - .02) / .055)), 4)
    return scores


def focus_times(item):
    if item["kind"] == "image":
        return [0]
    duration = item["duration_ms"]
    available = max(0, duration - min(550, duration // 3))
    times = {candidate["frame_ms"] for candidate in item["analysis"].get("highlights", [])}
    # Fill gaps in the quality-selected timestamps with at most three probes.
    for position in (.15, .50, .85):
        point = round(available * position)
        if all(abs(point - existing) > min(900, duration // 5) for existing in times):
            times.add(point)
    return sorted(times)


def valid_focus_metrics(values):
    if not isinstance(values, dict):
        return False
    identity = values.get("hash")
    return (isinstance(identity, str) and re.fullmatch(r"[0-9a-f]{16}", identity) is not None and
            all(type(values.get(key)) in (int, float) and 0 <= values[key] <= 1 for key in ("quality", "exposure")))


def focus_valid(entries, times):
    return (isinstance(entries, list) and len(entries) == len(times) and
            all(isinstance(entry, dict) and entry.get("frame_ms") == time and
                isinstance(entry.get("scores"), dict) and set(entry["scores"]) == set(FOCUS_LABELS) and
                all(type(score) in (int, float) and 0 <= score <= 1 for score in entry["scores"].values()) and
                valid_focus_metrics(entry.get("metrics"))
                for entry, time in zip(entries, times)))


def classify_focus(store, items, force=False, report=lambda *args: None):
    if not items:
        return [], {"eligible": 0, "cached": 0, "classified": 0}
    try:
        model = FocusModel(config())
    except Exception as error:
        raise ValueError(f"Custom Focus could not start. {error}") from error
    report(0, len(items), f"Classifying {len(items)} eligible media sources on CPU")
    result, misses = [], 0
    for index, item in enumerate(items):
        times = focus_times(item)
        computed = False

        def compute():
            nonlocal computed
            computed = True
            entries = []
            for time in times:
                report(index, len(items), f"Classifying {Path(item['path']).name} at {time / 1000:.2f}s")
                if item["kind"] == "image":
                    with Image.open(thumbnail(store, item)) as prepared:
                        image = prepared.convert("RGB")
                else:
                    image = open_frame(item["path"], "video", time)
                try:
                    scores = model.infer(image)
                except Exception as error:
                    raise ValueError(str(error)) from error
                entries.append({"frame_ms": time, "scores": scores, "metrics": metrics(image)})
            return entries

        version = (model.version, tuple(times))
        try:
            try:
                entries = cached(store, item, "film-focus", version, compute, force)
            except JSONDecodeError:
                if computed:
                    raise
                entries = None
            if not computed and not focus_valid(entries, times):
                entries = cached(store, item, "film-focus", version, compute, True)
        except (ValueError, OSError, RuntimeError, SubprocessError) as error:
            raise ValueError(f"Custom Focus failed on {Path(item['path']).name}. {error}") from error
        if not focus_valid(entries, times):
            raise ValueError(f"Custom Focus returned invalid classifications for {Path(item['path']).name}.")
        misses += int(computed)
        if not computed:
            report(index, len(items), f"Reused classification for {Path(item['path']).name}")
        result.append({**item, "focus_samples": entries})
    report(len(items), len(items), f"Focus classifications: {len(items) - misses} reused, {misses} computed. Ranking candidates.")
    return result, {"eligible": len(items), "cached": len(items) - misses, "classified": misses}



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
