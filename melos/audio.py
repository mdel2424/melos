"""Frozen music encoders, deterministic multi-segment preprocessing and caching."""

from dataclasses import dataclass, asdict
from functools import wraps
import fcntl
import hashlib
import json
import os
from pathlib import Path
import time
import weakref
from threading import RLock

import av
import numpy as np
import sqlalchemy as sa

from .catalog import assets, features, feature_sets, now, stable_id

MODELS = {"clap": ("lukewys/laion_clap", 48000),
          "muq-mulan": ("OpenMuQ/MuQ-MuLan-large", 24000)}


def unit(vectors):
    vectors = np.asarray(vectors, dtype=np.float32)
    return vectors / np.maximum(np.linalg.norm(vectors, axis=-1, keepdims=True), 1e-12)


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def open_audio(path):
    # Highly periodic PCM plus ID3 artwork can confuse FFmpeg's automatic
    # probe. The RIFF/WAVE header identifies its actual container unambiguously.
    with Path(path).open("rb") as handle:
        header = handle.read(12)
    format_name = "wav" if header[:4] in {b"RIFF",b"RF64"} and header[8:12] == b"WAVE" else None
    return av.open(str(path),format=format_name)


def decode(path, sample_rate):
    resampler = None
    chunks = []
    with open_audio(path) as container:
        # Resample planar float channels before taking their arithmetic mean.
        # Default power-preserving stereo downmix would increase amplitude.
        for frame in container.decode(audio=0):
            if resampler is None:
                resampler = av.AudioResampler(format="fltp", layout=frame.layout, rate=sample_rate)
            chunks.extend(frame.to_ndarray().mean(axis=0) for frame in resampler.resample(frame))
        if resampler is None:
            raise ValueError("No decoded audio")
        chunks.extend(frame.to_ndarray().mean(axis=0) for frame in resampler.resample(None))
    if not chunks:
        raise ValueError("No decoded audio")
    waveform = np.concatenate(chunks).astype(np.float32)
    if not np.isfinite(waveform).all():
        raise ValueError("Non-finite decoded samples")
    return waveform


def decode_windows(path, sample_rate, config):
    """Seek to deterministic excerpts rather than decoding every full recording."""
    with open_audio(path) as container:
        if not container.streams.audio:
            raise ValueError("No audio stream")
        stream = container.streams.audio[0]
        duration = float(stream.duration * stream.time_base) if stream.duration is not None else (
            container.duration / av.time_base if container.duration else None)
        if not duration or duration < config.seconds:
            return segments(decode(path, sample_rate), sample_rate, config)
        starts = sorted(set(float(v) for v in np.linspace(0, max(duration - config.seconds, 0), config.count)))
        windows = []
        for start in starts:
            # Start one second earlier to warm the codec and resampler. This also
            # retains deterministic alignment when MP3 seeks land on a frame.
            seek = max(0., start - 1.)
            container.seek(int(seek / float(stream.time_base)), stream=stream, backward=True)
            resampler, chunks, origin = None, [], None
            for frame in container.decode(stream):
                stamp = float(frame.pts * frame.time_base) if frame.pts is not None else None
                if stamp is None:
                    return segments(decode(path, sample_rate), sample_rate, config)
                if resampler is None:
                    origin = stamp
                    resampler = av.AudioResampler(format="fltp", layout=frame.layout, rate=sample_rate)
                chunks.extend(f.to_ndarray().mean(axis=0) for f in resampler.resample(frame))
                if stamp >= start + config.seconds + .1:
                    break
            if resampler is None:
                raise ValueError("No decoded audio at requested passage")
            chunks.extend(f.to_ndarray().mean(axis=0) for f in resampler.resample(None))
            waveform = np.concatenate(chunks).astype(np.float32)
            offset = round((start - origin) * sample_rate)
            if offset < 0:
                waveform = np.pad(waveform, (-offset, 0)); offset = 0
            width = round(config.seconds * sample_rate)
            window = waveform[offset:offset + width]
            window = np.pad(window, (0, max(0, width - len(window))))
            if not np.isfinite(window).all():
                raise ValueError("Non-finite decoded samples")
            windows.append(window)
        return windows, starts


@dataclass(frozen=True)
class SegmentConfig:
    count: int = 3
    seconds: float = 10.0
    preprocessing: str = "pyav-seek-planar-float-arithmetic-mono-v3"

    def __post_init__(self):
        if not 1 <= self.count <= 12 or not 1 <= self.seconds <= 30:
            raise ValueError("Use 1–12 segments of 1–30 seconds")


def segments(waveform, sample_rate, config):
    width = round(sample_rate * config.seconds)
    starts = sorted(set(np.linspace(0, max(len(waveform) - width, 0), config.count).astype(int)))
    # Zero padding is explicit; no random cropping or augmentation at inference.
    windows = [np.pad(waveform[start:start + width], (0, max(0, width - len(waveform[start:start + width])))) for start in starts]
    return windows, [int(start) / sample_rate for start in starts]


class AudioBackend:
    def __init__(self, name, cache, revision=None, threads=4):
        if name not in MODELS:
            raise ValueError("Unknown audio backend")
        self.name = name
        self.repo, self.sample_rate = MODELS[name]
        self.cache = Path(cache)
        self.cache.mkdir(parents=True, exist_ok=True)
        # MuQ's nested model/tokenizer also respect the project-local cache.
        os.environ.setdefault("HF_HOME", str(self.cache))
        os.environ.setdefault("HF_HUB_CACHE", str(self.cache / "hub"))
        import torch
        from huggingface_hub import HfApi
        torch.set_num_threads(threads)
        revision_file = self.cache / f"{name}-checkpoint.json"
        pinned = json.loads(revision_file.read_text()).get("revision") if revision_file.exists() else None
        self.revision = revision or pinned or HfApi().model_info(self.repo).sha
        revision_file.write_text(json.dumps({"repo": self.repo, "revision": self.revision}))
        self.dependencies = {}
        if name == "clap":
            import laion_clap
            from transformers import RobertaTokenizer
            from huggingface_hub import hf_hub_download
            checkpoint = hf_hub_download(self.repo,"music_audioset_epoch_15_esc_90.14.pt",
                                         revision=self.revision,cache_dir=str(self.cache / "hub"))
            self.model = laion_clap.CLAP_Module(enable_fusion=False, amodel="HTSAT-base", device="cpu")
            # The official loader initializes RoBERTa before overwriting its
            # weights from the music checkpoint. Record its actual architecture
            # revision, and refuse silent drift on subsequent loads.
            dependency = self.model.model.text_branch.config._commit_hash
            lock_path = self.cache / f"clap-original-{self.revision}.json"
            if lock_path.exists() and json.loads(lock_path.read_text()).get("roberta-base") != dependency:
                raise ValueError("Official CLAP's RoBERTa architecture changed; review the dependency revision before re-encoding")
            self.dependencies = {"roberta-base":dependency}
            self.model.tokenize = RobertaTokenizer.from_pretrained("roberta-base",revision=dependency,cache_dir=str(self.cache / "hub"))
            self.model.load_ckpt(checkpoint,verbose=False)
            lock_path.write_text(json.dumps(self.dependencies,indent=2))
        else:
            from muq import MuQMuLan
            from huggingface_hub import hf_hub_download, snapshot_download
            config = json.loads(Path(hf_hub_download(self.repo, "config.json", revision=self.revision, cache_dir=str(self.cache / "hub"))).read_text())
            lock_path = self.cache / f"{name}-{self.revision}.json"
            locked = json.loads(lock_path.read_text()) if lock_path.exists() else {}
            for key in ("audio_model", "text_model"):
                repo = config[key]["name"]
                dep_revision = locked.get(repo) or HfApi().model_info(repo).sha
                info = HfApi().model_info(repo, revision=dep_revision)
                filenames = {item.rfilename for item in info.siblings}
                weights = ["model.safetensors", "model-*.safetensors", "model.safetensors.index.json"] if "model.safetensors" in filenames or "model.safetensors.index.json" in filenames else ["pytorch_model.bin"]
                local = snapshot_download(repo, revision=dep_revision, cache_dir=str(self.cache / "hub"),
                    allow_patterns=["config.json", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "sentencepiece.bpe.model", *weights])
                config[key]["name"] = local
                self.dependencies[repo] = dep_revision
            lock_path.write_text(json.dumps(self.dependencies, indent=2))
            self.model = MuQMuLan.from_pretrained(self.repo, revision=self.revision, config=config, cache_dir=str(self.cache / "hub"))
        self.model.eval().requires_grad_(False)

    def audio(self, windows):
        import torch
        result = []
        with torch.inference_mode():
            for waveform in windows:
                if self.name == "clap":
                    # Official inference path includes clipping and int16
                    # quantization; preserve it rather than substituting fbank code.
                    output = self.model.get_audio_embedding_from_data(waveform[None,:],use_tensor=False)
                else:
                    output = self.model(wavs=torch.from_numpy(waveform).unsqueeze(0))
                result.append((output if isinstance(output,np.ndarray) else output.detach().cpu().numpy()).reshape(-1))
        return unit(result)

    def text(self, text):
        import torch
        with torch.inference_mode():
            if self.name == "clap":
                output = self.model.get_text_embedding([text],use_tensor=True)
            else:
                output = self.model(texts=[text])
        return unit(output.detach().cpu().numpy())[0]


_BACKEND_POOL = {}
_BACKEND_LOCK = RLock()


def load_backend(name, cache, revision=None):
    """Share frozen inference weights between indexing and text queries."""
    cache = Path(cache).resolve()
    pin = cache / f"{name}-checkpoint.json"
    pinned = revision or (json.loads(pin.read_text()).get("revision") if pin.exists() else None)
    key = (str(cache),name,pinned)
    with _BACKEND_LOCK:
        if key not in _BACKEND_POOL:
            backend = AudioBackend(name,cache,revision=pinned)
            key = (str(cache),name,backend.revision)
            _BACKEND_POOL[key] = backend
            while len(_BACKEND_POOL) > 2:
                del _BACKEND_POOL[next(iter(_BACKEND_POOL))]
        return _BACKEND_POOL[key]


def representation_health(backend, musical_window):
    """Catch gross encoder/preprocessing collapse; not a music-quality test."""
    rng = np.random.default_rng(113)
    diagnostic = [musical_window, rng.normal(0,.1,len(musical_window)).astype(np.float32), np.zeros_like(musical_window)]
    vectors = backend.audio(diagnostic)
    cosine = vectors @ vectors.T
    off_diagonal = cosine[~np.eye(3,dtype=bool)]
    healthy = bool(np.isfinite(vectors).all() and np.all(np.linalg.norm(vectors,axis=1)>.9) and off_diagonal.min()<.98)
    report = {"passed":healthy,"probe_order":["local music segment","seeded white noise","silence"],
              "cosines":cosine.tolist(),"test":"gross-collapse-check-v1","quality_conclusion":None}
    return report


def single_encoder(function):
    @wraps(function)
    def run(cat,settings,*args,**kwargs):
        settings.artifacts.mkdir(parents=True,exist_ok=True)
        path = settings.artifacts / "audio-index.lock"
        with path.open("a") as handle:
            try:
                fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("Another process is building this library's sound map. Pause that task before starting another.") from None
            try:
                return function(cat,settings,*args,**kwargs)
            finally:
                fcntl.flock(handle,fcntl.LOCK_UN)
    return run


@single_encoder
def encode_library(cat, settings, name="clap", config=None, limit=None, revision=None, progress=None,
                   cancelled=None, priority_ids=None):
    config = config or SegmentConfig()
    if name=="clap" and config.seconds>10:
        raise ValueError("Original CLAP uses segments up to ten seconds; use more segments instead of random cropping")
    if progress:
        progress({"stage":"model", "backend":name, "message":"Loading the music encoder; first use may download weights"})
    backend = load_backend(name, settings.model_cache, revision=revision)
    import torch
    import transformers
    config_data = {**asdict(config), "sample_rate": backend.sample_rate, "av": av.__version__,
                   "torch": torch.__version__, "transformers": transformers.__version__, "dependencies": backend.dependencies,
                   "numpy": np.__version__, "adapter": "official-laion-clap-1.1.7-int16-v1" if name=="clap" else "muq-0.1.0-v1"}
    config_data["seconds"]=int(config.seconds) if float(config.seconds).is_integer() else float(config.seconds)
    config_hash = stable_id(config_data)
    directory = settings.artifacts / "audio" / name
    directory.mkdir(parents=True, exist_ok=True)
    result = {"backend": name, "checkpoint": backend.repo, "revision": backend.revision,
              "config": config_data, "encoded": [], "cached": [], "failures": [], "started_at": now()}
    # Round-robin raw source credits gives a large library useful initial
    # coverage. It is scheduling only, never a verified performer assignment.
    from collections import defaultdict, deque
    groups = defaultdict(deque)
    for row in sorted(cat.rows(assets), key=lambda row:row["id"]):
        if row["data"].get("availability") == "unavailable":
            continue
        label = tuple(row["data"].get("tags",{}).get("artist",[])) or (row["id"],)
        groups[label].append(row)
    rows = []
    while groups:
        for label in list(groups):
            rows.append(groups[label].popleft())
            if not groups[label]:
                del groups[label]
    priority = set(priority_ids or [])
    rows.sort(key=lambda row: row["recording_id"] not in priority)
    if limit is not None and limit < 1:
        raise ValueError("Audio limit must be positive")
    if rows:
        windows = None
        for probe_row in rows[:8]:
            try:
                if file_hash(probe_row["path"]) != probe_row["sha256"]:
                    continue
                windows,_ = decode_windows(probe_row["path"], backend.sample_rate, config)
                break
            except (OSError,ValueError,RuntimeError,av.error.FFmpegError):
                continue
        if windows is None:
            raise ValueError("No readable, unchanged recordings in the first eight probes. Scan the library again.")
        result["health"] = representation_health(backend, windows[len(windows)//2])
        if not result["health"]["passed"]:
            (directory / "health-failure.json").write_text(json.dumps(result,indent=2))
            cat.execute(feature_sets.update().where((feature_sets.c.model==name) &
                (feature_sets.c.revision==backend.revision) & (feature_sets.c.config_hash==config_hash)).values(active=False))
            raise ValueError("Audio sanity check failed: music/noise/silence embeddings collapsed. No feature set was activated.")
    selected_assets = [row["id"] for row in rows]
    set_id = stable_id(name, backend.revision, config_hash)
    def publish():
        # Every published artifact has completed health + finite-vector checks.
        # Coverage is explicit; a bad file cannot hide thousands of good ones.
        with cat.transaction():
            cat.execute(feature_sets.update().where(feature_sets.c.model == name).values(active=False))
            data = {"source_assets":selected_assets, "health":result.get("health"),
                    "coverage":"incremental", "updated_at":now()}
            cat.add(feature_sets, {"id":set_id, "model":name, "revision":backend.revision,
                    "config_hash":config_hash, "active":True, "data":data, "created_at":now()})
            cat.execute(feature_sets.update().where(feature_sets.c.id == set_id).values(active=True, data=data))
    processed = 0
    run_started = time.monotonic()
    def scheduled():
        pending = {row["recording_id"]:row for row in rows}
        order = deque(pending)
        priority_file = settings.artifacts / f"priority-{name}.json"
        while pending:
            requested = []
            if priority_file.is_file():
                try:
                    requested = json.loads(priority_file.read_text())
                except (OSError,ValueError):
                    pass
            selected = next((key for key in requested if key in pending),None)
            if selected is None:
                while order and order[0] not in pending:
                    order.popleft()
                selected = order.popleft()
            yield pending.pop(selected)
    for asset in scheduled():
        if cancelled and cancelled():
            result["cancelled"] = True
            break
        item_id = stable_id(asset["sha256"], name, backend.revision, config_hash)
        existing = cat.get(features, item_id)
        if existing and Path(existing["path"]).is_file():
            result["cached"].append(asset["id"])
            continue
        if limit is not None and processed >= limit:
            break
        processed += 1
        started = time.monotonic()
        try:
            if file_hash(asset["path"]) != asset["sha256"]:
                raise ValueError("Source hash changed since inventory; re-inventory before encoding")
            windows, starts = decode_windows(asset["path"], backend.sample_rate, config)
            vectors = backend.audio(windows)
            if not np.isfinite(vectors).all() or vectors.ndim != 2:
                raise ValueError("Invalid encoder vectors")
            path = directory / f"{item_id}.npz"
            temporary = path.with_suffix(".tmp.npz")
            np.savez_compressed(temporary, segments=vectors, pooled=unit(vectors.mean(axis=0)), starts=np.array(starts))
            temporary.replace(path)
            cat.add(features, {"id": item_id, "entity_id": asset["recording_id"], "branch": "audio", "model": name,
                               "revision": backend.revision, "config_hash": config_hash, "path": str(path),
                               "data": {"asset_id": asset["id"], "checkpoint": backend.repo, "config": config_data,
                                        "source_hash": asset["sha256"], "starts": starts, "dimension": vectors.shape[1],
                                        "seconds": round(time.monotonic() - started, 3)}})
            result["encoded"].append(asset["id"])
        except (OSError, ValueError, RuntimeError, av.error.FFmpegError) as exc:
            result["failures"].append({"asset_id": asset["id"], "error": type(exc).__name__, "message": str(exc)[:300]})
        if len(result["encoded"]) == 1 or processed % 16 == 0:
            publish()
        if progress:
            elapsed = time.monotonic() - started
            remaining = max(0,len(rows)-len(result["encoded"])-len(result["cached"]))
            eta = round((time.monotonic()-run_started)/len(result["encoded"])*remaining) if result["encoded"] else None
            progress({"stage":"encode", "backend": name, "completed": len(result["encoded"]) + len(result["cached"]),
                      "encoded":len(result["encoded"]), "cached":len(result["cached"]),
                      "failures": len(result["failures"]), "total": len(rows), "last_seconds":round(elapsed,2),
                      "remaining_seconds":eta})
    result["finished_at"] = now()
    (directory / "latest-run.json").write_text(json.dumps(result, indent=2))
    if result["encoded"] or result["cached"]:
        publish()
    return result


_MATRIX_CACHE = weakref.WeakKeyDictionary()
_MATRIX_LOCK = RLock()


def feature_matrix(cat, model):
    unavailable = sa.select(assets.c.recording_id).where(assets.c.data["availability"].as_string()=="unavailable")
    rows = cat.execute(sa.select(features).where(features.c.branch=="audio",features.c.model==model,
                       features.c.entity_id.not_in(unavailable)).order_by(features.c.id))
    selected = cat.rows(feature_sets, model=model, active=True)
    if len(selected) > 1:
        raise ValueError("Conflicting active audio feature sets")
    if selected:
        rows = [row for row in rows if row["revision"] == selected[0]["revision"] and row["config_hash"] == selected[0]["config_hash"]]
    # Reject mixed revisions/preprocessing instead of silently mixing vector spaces.
    signatures = {(row["revision"], row["config_hash"]) for row in rows}
    if len(signatures) > 1:
        raise ValueError("Multiple audio feature versions: select a clean feature set before retrieval")
    signature = tuple((r["id"],r["path"]) for r in rows)
    with _MATRIX_LOCK:
        cache = _MATRIX_CACHE.setdefault(cat.engine,{})
        previous = cache.get(model)
        if previous and previous[0] == signature:
            return previous[1]
        # Indexing publishes small batches. Load only new immutable artifacts,
        # rather than reopening tens of thousands of npz files per request.
        loaded = previous[2] if previous else {}
        current = {}
        pooled, multivectors = [], []
        for row in rows:
            key = (row["id"],row["path"])
            if key not in loaded:
                with np.load(row["path"],allow_pickle=False) as data:
                    value = (data["pooled"].astype(np.float32),data["segments"].astype(np.float32))
            else:
                value = loaded[key]
            current[key] = value
            pooled.append(value[0]); multivectors.append(value[1])
        output = (rows,np.array(pooled,dtype=np.float32),multivectors)
        cache[model] = (signature,output,current)
        return output
