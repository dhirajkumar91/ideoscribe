"""Self-contained pure wave/numpy/torch audio preprocessing & distinct speech task templates.

Supports two strictly separate research pipelines inside network-disabled Docker containers
with ZERO extra binary dependencies (no ffmpeg/libsndfile/torchaudio required):
  1. `audio_classification` — Pathological/command-word classification (Log-Mel CNN + class-weighted CrossEntropy).
  2. `speech_recognition`   — Sequence-to-sequence acoustic modeling (Log-Mel BiGRU + CTCLoss + greedy decode).
"""

from __future__ import annotations

from typing import Any


def generate_audio_features_source() -> str:
    """Generate `src/data/audio_features.py` using stdlib `wave` + `numpy` only (sandbox-safe)."""
    return '''"""Sandbox-safe WAV loading, resampling, normalization, segmentation, Log-Mel & MFCC extraction."""

from __future__ import annotations

import csv
import io
import math
from pathlib import Path
from typing import Any
import wave
import zipfile

import numpy as np

DEFAULT_SAMPLE_RATE = 16000


def _pcm_bytes_to_float(raw: bytes, sample_width: int) -> np.ndarray:
    if sample_width == 1:
        arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sample_width == 2:
        arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sample_width == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        ints = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16))
        ints = np.where(ints & 0x800000, ints - 0x1000000, ints)
        arr = ints.astype(np.float32) / 8388608.0
    elif sample_width == 4:
        arr = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"Unsupported WAV PCM sample width: {sample_width} bytes.")
    return arr


def resample_waveform(waveform: np.ndarray, orig_sr: int, target_sr: int) -> np.ndarray:
    """Deterministic linear resampling to target_sr."""
    if orig_sr <= 0 or target_sr <= 0:
        raise ValueError(f"Invalid sampling rates: orig_sr={orig_sr}, target_sr={target_sr}.")
    if orig_sr == target_sr or waveform.size == 0:
        return waveform.astype(np.float32, copy=False)
    target_len = max(1, int(round(waveform.shape[0] * (float(target_sr) / float(orig_sr)))))
    src_idx = np.linspace(0.0, float(waveform.shape[0] - 1), num=waveform.shape[0], dtype=np.float64)
    dst_idx = np.linspace(0.0, float(waveform.shape[0] - 1), num=target_len, dtype=np.float64)
    return np.interp(dst_idx, src_idx, waveform).astype(np.float32)


def normalize_waveform(waveform: np.ndarray, *, eps: float = 1e-6) -> np.ndarray:
    """Zero-mean peak-safe normalization into [-1, 1]."""
    if waveform.size == 0:
        raise ValueError("Cannot normalize an empty waveform.")
    centered = waveform.astype(np.float32) - float(np.mean(waveform))
    peak = float(np.max(np.abs(centered)))
    if peak > eps:
        centered = centered / peak
    return np.clip(centered, -1.0, 1.0).astype(np.float32)


def load_wav_mono(
    source: bytes | str | Path,
    *,
    target_sr: int = DEFAULT_SAMPLE_RATE,
    min_duration_s: float = 0.05,
    max_duration_s: float = 30.0,
    normalize: bool = True,
) -> tuple[np.ndarray, int, dict[str, Any]]:
    """Read PCM WAV, validate duration, downmix stereo/multi-channel to mono, resample & normalize."""
    bio = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else open(Path(source), "rb")
    with bio:
        with wave.open(bio, "rb") as wf:
            channels = wf.getnchannels()
            samp_width = wf.getsampwidth()
            orig_sr = wf.getframerate()
            n_frames = wf.getnframes()
            if orig_sr <= 0 or n_frames <= 0 or channels <= 0:
                raise ValueError("WAV file contains zero frames or invalid header metadata.")
            duration_s = float(n_frames) / float(orig_sr)
            if duration_s < min_duration_s:
                raise ValueError(f"Audio duration {duration_s:.3f}s is shorter than minimum {min_duration_s:.3f}s.")
            if duration_s > max_duration_s:
                raise ValueError(f"Audio duration {duration_s:.3f}s exceeds maximum {max_duration_s:.3f}s.")
            raw = wf.readframes(n_frames)

    pcm = _pcm_bytes_to_float(raw, samp_width)
    if channels > 1:
        pcm = pcm.reshape(-1, channels).mean(axis=1)
    if not np.isfinite(pcm).all():
        raise ValueError("Decoded WAV contains non-finite samples.")
    resampled = resample_waveform(pcm, orig_sr, target_sr)
    if normalize:
        resampled = normalize_waveform(resampled)
    meta = {
        "orig_sample_rate": int(orig_sr),
        "sample_rate": int(target_sr),
        "channels": int(channels),
        "sample_width_bytes": int(samp_width),
        "duration_seconds": round(duration_s, 4),
        "num_samples": int(resampled.shape[0]),
    }
    return resampled, int(target_sr), meta


def pad_or_truncate(waveform: np.ndarray, target_samples: int) -> np.ndarray:
    """Right-pad with zeros or truncate to exact target_samples."""
    if target_samples <= 0:
        raise ValueError("target_samples must be positive.")
    n = waveform.shape[0]
    if n == target_samples:
        return waveform.astype(np.float32, copy=False)
    if n > target_samples:
        return waveform[:target_samples].astype(np.float32, copy=False)
    out = np.zeros(target_samples, dtype=np.float32)
    out[:n] = waveform
    return out


def segment_waveform(waveform: np.ndarray, segment_samples: int, hop_samples: int) -> list[np.ndarray]:
    """Slice waveform into fixed-length overlapping segments (pads final short segment)."""
    if segment_samples <= 0 or hop_samples <= 0:
        raise ValueError("segment_samples and hop_samples must be positive.")
    if waveform.shape[0] <= segment_samples:
        return [pad_or_truncate(waveform, segment_samples)]
    segments: list[np.ndarray] = []
    for start in range(0, waveform.shape[0], hop_samples):
        chunk = waveform[start:start + segment_samples]
        segments.append(pad_or_truncate(chunk, segment_samples))
        if start + segment_samples >= waveform.shape[0]:
            break
    return segments


def _hz_to_mel(hz: np.ndarray) -> np.ndarray:
    return 2595.0 * np.log10(1.0 + hz / 700.0)


def _mel_to_hz(mel: np.ndarray) -> np.ndarray:
    return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)


def mel_filterbank(
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    n_fft: int = 512,
    n_mels: int = 80,
    f_min: float = 0.0,
    f_max: float | None = None,
) -> np.ndarray:
    """Build deterministic HTK Mel filterbank matrix of shape [n_mels, n_fft // 2 + 1]."""
    high = float(f_max if f_max is not None else sample_rate / 2.0)
    low = max(0.0, float(f_min))
    mels = np.linspace(_hz_to_mel(np.array([low]))[0], _hz_to_mel(np.array([high]))[0], num=n_mels + 2)
    hz = _mel_to_hz(mels)
    bins = np.floor((n_fft + 1) * hz / float(sample_rate)).astype(int)
    n_freqs = n_fft // 2 + 1
    fb = np.zeros((n_mels, n_freqs), dtype=np.float32)
    for m in range(1, n_mels + 1):
        left, center, right = int(bins[m - 1]), int(bins[m]), int(bins[m + 1])
        center = max(center, left + 1)
        right = max(right, center + 1)
        for k in range(max(0, left), min(n_freqs, center)):
            fb[m - 1, k] = float(k - left) / float(center - left)
        for k in range(max(0, center), min(n_freqs, right)):
            fb[m - 1, k] = float(right - k) / float(right - center)
    return fb


def extract_log_mel(
    waveform: np.ndarray,
    *,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    n_fft: int = 512,
    hop_length: int = 160,
    win_length: int = 400,
    n_mels: int = 80,
    cmvn: bool = True,
) -> np.ndarray:
    """Compute Log-Mel spectrogram of shape [n_mels, frames] using Hann-windowed STFT."""
    if waveform.size == 0:
        raise ValueError("Cannot extract Log-Mel from empty waveform.")
    if waveform.shape[0] < win_length:
        waveform = pad_or_truncate(waveform, win_length)
    window = np.hanning(win_length).astype(np.float32)
    n_frames = 1 + (waveform.shape[0] - win_length) // hop_length
    frames = np.lib.stride_tricks.as_strided(
        waveform,
        shape=(n_frames, win_length),
        strides=(waveform.strides[0] * hop_length, waveform.strides[0]),
    ).copy()
    windowed = frames * window[None, :]
    spec = np.fft.rfft(windowed, n=n_fft, axis=1)
    power = (spec.real ** 2 + spec.imag ** 2).astype(np.float32)
    fb = mel_filterbank(sample_rate=sample_rate, n_fft=n_fft, n_mels=n_mels)
    mel_spec = np.matmul(power, fb.T)
    log_mel = np.log(np.maximum(mel_spec, 1e-6)).T.astype(np.float32)  # [n_mels, frames]
    if cmvn:
        mean = float(np.mean(log_mel))
        std = max(float(np.std(log_mel)), 1e-6)
        log_mel = (log_mel - mean) / std
    return log_mel.astype(np.float32)


def extract_mfcc(
    waveform: np.ndarray,
    *,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    n_mels: int = 80,
    n_mfcc: int = 40,
    n_fft: int = 512,
    hop_length: int = 160,
    win_length: int = 400,
) -> np.ndarray:
    """Compute MFCC features of shape [n_mfcc, frames] via orthonormal Type-II DCT."""
    log_mel = extract_log_mel(
        waveform,
        sample_rate=sample_rate,
        n_fft=n_fft,
        hop_length=hop_length,
        win_length=win_length,
        n_mels=n_mels,
        cmvn=True,
    )
    k = np.arange(n_mfcc, dtype=np.float32)[:, None]
    n = np.arange(n_mels, dtype=np.float32)[None, :]
    dct = np.cos(math.pi * (n + 0.5) * k / float(n_mels))
    dct *= math.sqrt(2.0 / float(n_mels))
    dct[0, :] *= 1.0 / math.sqrt(2.0)
    return np.matmul(dct, log_mel).astype(np.float32)


def load_audio_dataset_from_zip(
    zip_path: str | Path,
    *,
    target_sr: int = DEFAULT_SAMPLE_RATE,
    max_duration_s: float = 10.0,
) -> list[dict[str, Any]]:
    """Safely load metadata.csv + PCM WAV bytes from a ZIP archive (rejects path traversal)."""
    records: list[dict[str, Any]] = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        safe_members: dict[str, str] = {}
        meta_member: str | None = None
        for member in sorted(zf.namelist()):
            norm = member.replace("\\\\", "/")
            parts = norm.split("/")
            if norm.startswith("/") or ".." in parts:
                raise ValueError(f"Unsafe archive member path rejected: {member}")
            safe_members[norm] = member
            if Path(norm).name.lower() == "metadata.csv":
                meta_member = member
        if meta_member is None:
            raise ValueError("Audio ZIP archive is missing metadata.csv.")
        meta_text = zf.read(meta_member).decode("utf-8-sig")
        for idx, row in enumerate(csv.DictReader(meta_text.splitlines())):
            rid = str(row.get("id") or row.get("sample_id") or idx).strip()
            rel = str(row.get("filename") or row.get("path") or "").replace("\\\\", "/").strip()
            wav_member = safe_members.get(rel)
            if wav_member is None:
                raise ValueError(f"Metadata references missing WAV file '{rel}' on sample '{rid}'.")
            wav_bytes = zf.read(wav_member)
            waveform, sr, meta = load_wav_mono(wav_bytes, target_sr=target_sr, max_duration_s=max_duration_s)
            records.append({
                "sample_id": rid,
                "filename": rel,
                "speaker_id": str(row.get("speaker_id") or row.get("group_id") or "unspecified").strip(),
                "label": str(row.get("label") or row.get("transcript") or row.get("text") or "").strip(),
                "waveform": waveform,
                "sample_rate": sr,
                "audio_meta": meta,
            })
    return records
'''


def generate_audio_classification_trainer_source(
    *,
    class_name: str,
    lr: float,
    epochs: int,
    batch_size: int,
    seed: int,
    unresolved: list[str],
    opt_cfg: dict[str, Any],
) -> str:
    """Task Template A: Pathological/command-word speech classification (Log-Mel CNN + weighted CrossEntropy)."""
    unresolved_comment = "\n".join(f"# UNRESOLVED_DECISION: {flag}" for flag in unresolved)
    return (
        '"""Pathological & Command-Word Speech Classification Trainer (Log-Mel CNN, class-weighted CrossEntropy)."""\n\n'
        "from __future__ import annotations\n\n"
        "from collections import Counter\n"
        "from dataclasses import dataclass, field\n"
        "import hashlib\n"
        "import json\n"
        "import os\n"
        "import random\n"
        "import time\n"
        "from pathlib import Path\n"
        "from typing import Any\n\n"
        "import numpy as np\n"
        "import torch\n"
        "import torch.nn as nn\n\n"
        "from src.data.audio_features import extract_log_mel, load_audio_dataset_from_zip, pad_or_truncate\n"
        "from src.data.pipeline import DatasetPipelineConfig, build_dataloaders, resolve_split_record_ids\n\n"
        f"{unresolved_comment}\n\n\n"
        "def _env_int(name: str, default: int) -> int:\n"
        "    try:\n"
        "        return int(os.environ.get(name, default))\n"
        "    except (TypeError, ValueError):\n"
        "        return default\n\n\n"
        "def _env_float(name: str, default: float) -> float:\n"
        "    try:\n"
        "        val = os.environ.get(name, '').strip()\n"
        "        return float(val) if val else default\n"
        "    except (TypeError, ValueError):\n"
        "        return default\n\n\n"
        "@dataclass\n"
        "class TrainingConfig:\n"
        f"    learning_rate: float = field(default_factory=lambda: _env_float('TOPICDOC_LEARNING_RATE', {lr}))\n"
        f"    epochs: int = field(default_factory=lambda: _env_int('TOPICDOC_EPOCH_LIMIT', {epochs}))\n"
        f"    batch_size: int = field(default_factory=lambda: _env_int('TOPICDOC_BATCH_SIZE', {batch_size}))\n"
        f"    seed: int = field(default_factory=lambda: _env_int('TOPICDOC_SEED', {seed}))\n"
        "    sample_rate: int = 16000\n"
        "    max_duration_s: float = 2.0\n"
        "    n_mels: int = 64\n"
        "    loss_function: str = 'weighted_cross_entropy'\n"
        f"    optimizer_config: dict[str, Any] = field(default_factory=lambda: {repr(opt_cfg)})\n"
        f"    unresolved_hyperparameters: list[str] = field(default_factory=lambda: {repr(unresolved)})\n\n\n"
        "class SpeechLogMelCNN(nn.Module):\n"
        '    """Compact 2D CNN operating directly on [B, 1, n_mels, frames] Log-Mel spectrograms."""\n\n'
        "    def __init__(self, num_classes: int) -> None:\n"
        "        super().__init__()\n"
        "        self.features = nn.Sequential(\n"
        "            nn.Conv2d(1, 16, kernel_size=3, padding=1),\n"
        "            nn.BatchNorm2d(16),\n"
        "            nn.GELU(),\n"
        "            nn.MaxPool2d(2),\n"
        "            nn.Conv2d(16, 32, kernel_size=3, padding=1),\n"
        "            nn.BatchNorm2d(32),\n"
        "            nn.GELU(),\n"
        "            nn.AdaptiveAvgPool2d((1, 1)),\n"
        "        )\n"
        "        self.head = nn.Sequential(nn.Dropout(0.1), nn.Linear(32, num_classes))\n\n"
        "    def forward(self, x: torch.Tensor) -> torch.Tensor:\n"
        "        return self.head(self.features(x).flatten(1))\n\n\n"
        "def set_reproducibility_seed(seed: int) -> None:\n"
        "    random.seed(seed)\n"
        "    np.random.seed(seed % (2**32 - 1))\n"
        "    torch.manual_seed(seed)\n"
        "    if torch.cuda.is_available():\n"
        "        torch.cuda.manual_seed_all(seed)\n\n\n"
        "def _sha256_file(path: Path) -> str:\n"
        "    return hashlib.sha256(path.read_bytes()).hexdigest()\n\n\n"
        "def _find_audio_zip(dataset_dir: Path) -> Path:\n"
        "    for p in sorted(dataset_dir.iterdir()):\n"
        "        if p.is_file() and p.suffix.lower() == '.zip':\n"
        "            return p\n"
        "    raise RuntimeError(f'No audio ZIP dataset found in {dataset_dir}.')\n\n\n"
        "def _build_optimizer(model: nn.Module, cfg: TrainingConfig) -> torch.optim.Optimizer:\n"
        "    opt_name = str(os.environ.get('TOPICDOC_OPTIMIZER') or (cfg.optimizer_config or {}).get('optimizer') or 'AdamW').strip().lower()\n"
        "    if opt_name == 'sgd':\n"
        "        return torch.optim.SGD(model.parameters(), lr=cfg.learning_rate, momentum=0.9)\n"
        "    if opt_name == 'adam':\n"
        "        return torch.optim.Adam(model.parameters(), lr=cfg.learning_rate)\n"
        "    return torch.optim.AdamW(model.parameters(), lr=cfg.learning_rate)\n\n\n"
        "def run_training(\n"
        "    config: TrainingConfig | None = None,\n"
        "    output_dir: str | Path | None = None,\n"
        "    dataset_dir: str | Path | None = None,\n"
        ") -> dict[str, Any]:\n"
        "    started = time.monotonic()\n"
        "    cfg = config or TrainingConfig()\n"
        "    set_reproducibility_seed(cfg.seed)\n"
        "    ds_root = Path(dataset_dir or os.environ.get('TOPICDOC_DATASET_DIR', '/workspace/data'))\n"
        "    out_root = Path(output_dir or os.environ.get('TOPICDOC_OUTPUT_DIR', 'outputs'))\n"
        "    ckpt_dir = out_root / 'checkpoints'\n"
        "    ckpt_dir.mkdir(parents=True, exist_ok=True)\n\n"
        "    # Explicit test holdout rule: do_not_use_test split inside run_training\n"
        "    _ = build_dataloaders(batch_size=cfg.batch_size, allow_test_split=False)\n"
        "    zip_path = _find_audio_zip(ds_root)\n"
        "    all_records = load_audio_dataset_from_zip(zip_path, target_sr=cfg.sample_rate, max_duration_s=10.0)\n"
        "    by_id = {r['sample_id']: r for r in all_records}\n"
        "    train_ids = resolve_split_record_ids('train', ds_root)\n"
        "    val_ids = resolve_split_record_ids('validation', ds_root)\n"
        "    train_recs = [by_id[rid] for rid in train_ids if rid in by_id]\n"
        "    val_recs = [by_id[rid] for rid in val_ids if rid in by_id]\n"
        "    if not train_recs or not val_recs:\n"
        "        raise RuntimeError(f'Audio classification requires non-empty train and validation splits (train={len(train_recs)}, val={len(val_recs)}).')\n\n"
        "    # Verify zero speaker leakage between train and validation\n"
        "    train_spks = {r['speaker_id'] for r in train_recs}\n"
        "    val_spks = {r['speaker_id'] for r in val_recs}\n"
        "    if train_spks & val_spks:\n"
        "        raise RuntimeError(f'Speaker leakage detected between train and validation: {sorted(train_spks & val_spks)}')\n\n"
        "    target_samples = int(cfg.sample_rate * cfg.max_duration_s)\n"
        "    def _featurize(recs: list[dict[str, Any]]) -> np.ndarray:\n"
        "        feats = [\n"
        "            extract_log_mel(pad_or_truncate(r['waveform'], target_samples), sample_rate=cfg.sample_rate, n_mels=cfg.n_mels)\n"
        "            for r in recs\n"
        "        ]\n"
        "        return np.stack(feats, axis=0)[:, None, :, :]\n\n"
        "    x_train = torch.tensor(_featurize(train_recs), dtype=torch.float32)\n"
        "    x_val = torch.tensor(_featurize(val_recs), dtype=torch.float32)\n\n"
        "    classes = sorted({r['label'] for r in train_recs})\n"
        "    label_to_idx = {c: i for i, c in enumerate(classes)}\n"
        "    idx_to_label = {i: c for c, i in label_to_idx.items()}\n"
        "    unseen = sorted({r['label'] for r in val_recs if r['label'] not in label_to_idx})\n"
        "    if unseen:\n"
        "        raise RuntimeError(f'Validation split contains unseen label(s): {unseen}')\n"
        "    y_train = torch.tensor([label_to_idx[r['label']] for r in train_recs], dtype=torch.long)\n"
        "    y_val = torch.tensor([label_to_idx[r['label']] for r in val_recs], dtype=torch.long)\n\n"
        "    counts = Counter(r['label'] for r in train_recs)\n"
        "    total = float(len(train_recs))\n"
        "    class_weights = torch.tensor([total / (len(classes) * max(1, counts[c])) for c in classes], dtype=torch.float32)\n\n"
        "    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')\n"
        "    model = SpeechLogMelCNN(num_classes=len(classes)).to(device)\n"
        "    criterion = nn.CrossEntropyLoss(weight=class_weights.to(device))\n"
        "    optimizer = _build_optimizer(model, cfg)\n"
        "    total_params = sum(p.numel() for p in model.parameters())\n\n"
        "    best_val_loss = float('inf')\n"
        "    best_epoch = 0\n"
        "    best_ckpt = ckpt_dir / 'best_model.pt'\n"
        "    history: list[dict[str, Any]] = []\n"
        "    rng = random.Random(cfg.seed)\n\n"
        "    for epoch in range(1, max(1, cfg.epochs) + 1):\n"
        "        model.train(True)\n"
        "        idxs = list(range(len(x_train)))\n"
        "        rng.shuffle(idxs)\n"
        "        tr_losses: list[float] = []\n"
        "        bs = max(1, cfg.batch_size)\n"
        "        for start in range(0, len(idxs), bs):\n"
        "            sel = idxs[start:start + bs]\n"
        "            optimizer.zero_grad()\n"
        "            out = model(x_train[sel].to(device))\n"
        "            loss = criterion(out, y_train[sel].to(device))\n"
        "            if not torch.isfinite(loss):\n"
        "                raise RuntimeError('Non-finite audio classification loss.')\n"
        "            loss.backward()\n"
        "            optimizer.step()\n"
        "            tr_losses.append(float(loss.detach().cpu().item()))\n"
        "        model.train(False)\n"
        "        with torch.no_grad():\n"
        "            val_logits = model(x_val.to(device))\n"
        "            val_loss = float(criterion(val_logits, y_val.to(device)).detach().cpu().item())\n"
        "        history.append({'epoch': epoch, 'train_loss': round(sum(tr_losses) / max(1, len(tr_losses)), 6), 'validation_loss': round(val_loss, 6)})\n"
        "        if val_loss <= best_val_loss:\n"
        "            best_val_loss = val_loss\n"
        "            best_epoch = epoch\n"
        "            torch.save({'epoch': epoch, 'state_dict': model.state_dict(), 'classes': classes, 'seed': cfg.seed}, best_ckpt)\n\n"
        "    saved = torch.load(best_ckpt, map_location=device, weights_only=True)\n"
        "    model.load_state_dict(saved['state_dict'])\n"
        "    model.train(False)\n"
        "    with torch.no_grad():\n"
        "        val_logits = model(x_val.to(device)).cpu()\n"
        "        probs = torch.softmax(val_logits, dim=-1).numpy()\n"
        "        pred_idxs = probs.argmax(axis=-1).tolist()\n\n"
        "    pred_path = out_root / 'predictions.jsonl'\n"
        "    pred_lines = []\n"
        "    for r, p_idx, p_vec in zip(val_recs, pred_idxs, probs.tolist()):\n"
        "        prob_map = {idx_to_label[i]: round(float(p), 6) for i, p in enumerate(p_vec)}\n"
        "        pred_lines.append(json.dumps({\n"
        "            'sample_id': str(r['sample_id']),\n"
        "            'prediction': idx_to_label[int(p_idx)],\n"
        "            'ground_truth': str(r['label']),\n"
        "            'probability_scores': prob_map,\n"
        "            'confidence': round(float(max(p_vec)), 6),\n"
        "            'group_id': r['speaker_id'],\n"
        "            'speaker_id': r['speaker_id'],\n"
        "            'split_name': 'validation',\n"
        "        }))\n"
        "    pred_path.write_text('\\n'.join(pred_lines) + '\\n', encoding='utf-8')\n\n"
        "    duration = round(time.monotonic() - started, 3)\n"
        "    summary = {\n"
        "        'status': 'succeeded',\n"
        "        'task_type': 'audio_classification',\n"
        "        'model_architecture': 'SpeechLogMelCNN',\n"
        "        'device': str(device),\n"
        "        'seed': cfg.seed,\n"
        "        'classes': classes,\n"
        "        'class_counts_train': dict(counts),\n"
        "        'epochs_completed': len(history),\n"
        "        'best_epoch': best_epoch,\n"
        "        'best_validation_loss': round(best_val_loss, 6),\n"
        "        'parameter_count': int(total_params),\n"
        "        'train_samples': len(train_recs),\n"
        "        'validation_samples': len(val_recs),\n"
        "        'train_speakers': sorted(train_spks),\n"
        "        'validation_speakers': sorted(val_spks),\n"
        "        'duration_seconds': duration,\n"
        "        'history': history,\n"
        "    }\n"
        "    summary_path = out_root / 'training_summary.json'\n"
        "    summary_path.write_text(json.dumps(summary, indent=2), encoding='utf-8')\n"
        "    ds_cfg = DatasetPipelineConfig()\n"
        "    manifest = {\n"
        "        'job_id': os.environ.get('TOPICDOC_JOB_ID'),\n"
        "        'task_type': 'audio_classification',\n"
        "        'framework': 'pytorch',\n"
        "        'dataset_version_id': ds_cfg.dataset_version_id,\n"
        "        'dataset_split_id': ds_cfg.approved_split_id,\n"
        "        'seed': cfg.seed,\n"
        "        'sample_rate': cfg.sample_rate,\n"
        "        'n_mels': cfg.n_mels,\n"
        "        'parameter_count': int(total_params),\n"
        "        'duration_seconds': duration,\n"
        "        'artifact_checksums': {\n"
        "            'checkpoints/best_model.pt': _sha256_file(best_ckpt),\n"
        "            'predictions.jsonl': _sha256_file(pred_path),\n"
        "            'training_summary.json': _sha256_file(summary_path),\n"
        "        },\n"
        "    }\n"
        "    (out_root / 'execution_manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')\n"
        "    return summary\n\n\n"
        "if __name__ == '__main__':\n"
        "    print(json.dumps(run_training()))\n"
    )


def generate_speech_recognition_trainer_source(
    *,
    class_name: str,
    lr: float,
    epochs: int,
    batch_size: int,
    seed: int,
    unresolved: list[str],
    opt_cfg: dict[str, Any],
) -> str:
    """Task Template B: Sequence-based Speech Recognition (Log-Mel BiGRU + CTCLoss + greedy decode)."""
    unresolved_comment = "\n".join(f"# UNRESOLVED_DECISION: {flag}" for flag in unresolved)
    return (
        '"""Speech Recognition Acoustic Trainer (Log-Mel BiGRU + CTCLoss + greedy CTC decoding)."""\n\n'
        "from __future__ import annotations\n\n"
        "from dataclasses import dataclass, field\n"
        "import hashlib\n"
        "import json\n"
        "import os\n"
        "import random\n"
        "import time\n"
        "from pathlib import Path\n"
        "from typing import Any\n\n"
        "import numpy as np\n"
        "import torch\n"
        "import torch.nn as nn\n"
        "import torch.nn.functional as F\n\n"
        "from src.data.audio_features import extract_log_mel, load_audio_dataset_from_zip, pad_or_truncate\n"
        "from src.data.pipeline import DatasetPipelineConfig, build_dataloaders, resolve_split_record_ids\n\n"
        f"{unresolved_comment}\n\n\n"
        "def _env_int(name: str, default: int) -> int:\n"
        "    try:\n"
        "        return int(os.environ.get(name, default))\n"
        "    except (TypeError, ValueError):\n"
        "        return default\n\n\n"
        "def _env_float(name: str, default: float) -> float:\n"
        "    try:\n"
        "        val = os.environ.get(name, '').strip()\n"
        "        return float(val) if val else default\n"
        "    except (TypeError, ValueError):\n"
        "        return default\n\n\n"
        "@dataclass\n"
        "class TrainingConfig:\n"
        f"    learning_rate: float = field(default_factory=lambda: _env_float('TOPICDOC_LEARNING_RATE', {lr}))\n"
        f"    epochs: int = field(default_factory=lambda: _env_int('TOPICDOC_EPOCH_LIMIT', {epochs}))\n"
        f"    batch_size: int = field(default_factory=lambda: _env_int('TOPICDOC_BATCH_SIZE', {batch_size}))\n"
        f"    seed: int = field(default_factory=lambda: _env_int('TOPICDOC_SEED', {seed}))\n"
        "    sample_rate: int = 16000\n"
        "    max_duration_s: float = 2.0\n"
        "    n_mels: int = 80\n"
        "    hidden_size: int = 64\n"
        "    loss_function: str = 'ctc_loss'\n"
        f"    optimizer_config: dict[str, Any] = field(default_factory=lambda: {repr(opt_cfg)})\n"
        f"    unresolved_hyperparameters: list[str] = field(default_factory=lambda: {repr(unresolved)})\n\n\n"
        "class CharTokenizer:\n"
        '    """Character-level tokenizer with index 0 strictly reserved for CTC <blank>."""\n\n'
        "    def __init__(self, texts: list[str]) -> None:\n"
        "        chars = sorted({ch for t in texts for ch in t.lower()})\n"
        "        self.itos: list[str] = ['<blank>'] + chars\n"
        "        self.stoi: dict[str, int] = {ch: i for i, ch in enumerate(self.itos)}\n\n"
        "    def encode(self, text: str) -> list[int]:\n"
        "        return [self.stoi[ch] for ch in text.lower() if ch in self.stoi and ch != '<blank>']\n\n"
        "    def greedy_decode(self, token_ids: list[int]) -> str:\n"
        "        out: list[str] = []\n"
        "        prev = -1\n"
        "        for tid in token_ids:\n"
        "            if tid != 0 and tid != prev and 0 <= tid < len(self.itos):\n"
        "                out.append(self.itos[tid])\n"
        "            prev = tid\n"
        "        return ''.join(out).strip()\n\n\n"
        "class SpeechCTCBiGRU(nn.Module):\n"
        '    """Sequence-based acoustic encoder: [B, n_mels, T] -> [T, B, vocab_size] log-probs."""\n\n'
        "    def __init__(self, n_mels: int, hidden_size: int, vocab_size: int) -> None:\n"
        "        super().__init__()\n"
        "        self.subsample = nn.Conv1d(n_mels, hidden_size, kernel_size=3, stride=2, padding=1)\n"
        "        self.norm = nn.LayerNorm(hidden_size)\n"
        "        self.encoder = nn.GRU(hidden_size, hidden_size, num_layers=2, batch_first=True, bidirectional=True)\n"
        "        self.ctc_head = nn.Linear(hidden_size * 2, vocab_size)\n\n"
        "    def forward(self, x: torch.Tensor) -> torch.Tensor:\n"
        "        h = F.gelu(self.subsample(x)).transpose(1, 2)  # [B, T', H]\n"
        "        h = self.norm(h)\n"
        "        h, _ = self.encoder(h)\n"
        "        logits = self.ctc_head(h)  # [B, T', V]\n"
        "        return F.log_softmax(logits, dim=-1).transpose(0, 1)  # [T', B, V]\n\n\n"
        "def set_reproducibility_seed(seed: int) -> None:\n"
        "    random.seed(seed)\n"
        "    np.random.seed(seed % (2**32 - 1))\n"
        "    torch.manual_seed(seed)\n\n\n"
        "def _sha256_file(path: Path) -> str:\n"
        "    return hashlib.sha256(path.read_bytes()).hexdigest()\n\n\n"
        "def _find_audio_zip(dataset_dir: Path) -> Path:\n"
        "    for p in sorted(dataset_dir.iterdir()):\n"
        "        if p.is_file() and p.suffix.lower() == '.zip':\n"
        "            return p\n"
        "    raise RuntimeError(f'No audio ZIP dataset found in {dataset_dir}.')\n\n\n"
        "def run_training(\n"
        "    config: TrainingConfig | None = None,\n"
        "    output_dir: str | Path | None = None,\n"
        "    dataset_dir: str | Path | None = None,\n"
        ") -> dict[str, Any]:\n"
        "    started = time.monotonic()\n"
        "    cfg = config or TrainingConfig()\n"
        "    set_reproducibility_seed(cfg.seed)\n"
        "    ds_root = Path(dataset_dir or os.environ.get('TOPICDOC_DATASET_DIR', '/workspace/data'))\n"
        "    out_root = Path(output_dir or os.environ.get('TOPICDOC_OUTPUT_DIR', 'outputs'))\n"
        "    ckpt_dir = out_root / 'checkpoints'\n"
        "    ckpt_dir.mkdir(parents=True, exist_ok=True)\n\n"
        "    # Explicit test holdout rule: do_not_use_test split inside run_training\n"
        "    _ = build_dataloaders(batch_size=cfg.batch_size, allow_test_split=False)\n"
        "    zip_path = _find_audio_zip(ds_root)\n"
        "    all_records = load_audio_dataset_from_zip(zip_path, target_sr=cfg.sample_rate, max_duration_s=10.0)\n"
        "    by_id = {r['sample_id']: r for r in all_records}\n"
        "    train_recs = [by_id[rid] for rid in resolve_split_record_ids('train', ds_root) if rid in by_id]\n"
        "    val_recs = [by_id[rid] for rid in resolve_split_record_ids('validation', ds_root) if rid in by_id]\n"
        "    if not train_recs or not val_recs:\n"
        "        raise RuntimeError(f'Speech recognition requires non-empty train/validation splits (train={len(train_recs)}, val={len(val_recs)}).')\n"
        "    train_spks = {r['speaker_id'] for r in train_recs}\n"
        "    val_spks = {r['speaker_id'] for r in val_recs}\n"
        "    if train_spks & val_spks:\n"
        "        raise RuntimeError(f'Speaker leakage detected between train and validation: {sorted(train_spks & val_spks)}')\n\n"
        "    tokenizer = CharTokenizer([r['label'] for r in train_recs])\n"
        "    target_samples = int(cfg.sample_rate * cfg.max_duration_s)\n"
        "    def _featurize(recs: list[dict[str, Any]]) -> np.ndarray:\n"
        "        return np.stack(\n"
        "            [extract_log_mel(pad_or_truncate(r['waveform'], target_samples), sample_rate=cfg.sample_rate, n_mels=cfg.n_mels) for r in recs],\n"
        "            axis=0,\n"
        "        )\n\n"
        "    x_train = torch.tensor(_featurize(train_recs), dtype=torch.float32)\n"
        "    x_val = torch.tensor(_featurize(val_recs), dtype=torch.float32)\n"
        "    y_train_seqs = [tokenizer.encode(r['label']) for r in train_recs]\n"
        "    y_val_seqs = [tokenizer.encode(r['label']) for r in val_recs]\n\n"
        "    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')\n"
        "    model = SpeechCTCBiGRU(cfg.n_mels, cfg.hidden_size, len(tokenizer.itos)).to(device)\n"
        "    criterion = nn.CTCLoss(blank=0, zero_infinity=True)\n"
        "    optimizer = torch.optim.AdamW(model.parameters(), lr=cfg.learning_rate)\n"
        "    total_params = sum(p.numel() for p in model.parameters())\n\n"
        "    best_val_loss = float('inf')\n"
        "    best_epoch = 0\n"
        "    best_ckpt = ckpt_dir / 'best_model.pt'\n"
        "    history: list[dict[str, Any]] = []\n"
        "    rng = random.Random(cfg.seed)\n\n"
        "    def _ctc_batch_loss(bx: torch.Tensor, seqs: list[list[int]]) -> tuple[torch.Tensor, torch.Tensor]:\n"
        "        log_probs = model(bx.to(device))  # [T', B, V]\n"
        "        t_steps = log_probs.shape[0]\n"
        "        in_lens = torch.full((len(seqs),), t_steps, dtype=torch.long, device=device)\n"
        "        tgt_lens = torch.tensor([len(s) for s in seqs], dtype=torch.long, device=device)\n"
        "        flat_tgts = torch.tensor([tok for s in seqs for tok in s], dtype=torch.long, device=device)\n"
        "        return criterion(log_probs, flat_tgts, in_lens, tgt_lens), log_probs\n\n"
        "    for epoch in range(1, max(1, cfg.epochs) + 1):\n"
        "        model.train(True)\n"
        "        idxs = list(range(len(x_train)))\n"
        "        rng.shuffle(idxs)\n"
        "        tr_losses: list[float] = []\n"
        "        bs = max(1, cfg.batch_size)\n"
        "        for start in range(0, len(idxs), bs):\n"
        "            sel = idxs[start:start + bs]\n"
        "            optimizer.zero_grad()\n"
        "            loss, _ = _ctc_batch_loss(x_train[sel], [y_train_seqs[i] for i in sel])\n"
        "            if not torch.isfinite(loss):\n"
        "                raise RuntimeError('Non-finite CTC loss encountered.')\n"
        "            loss.backward()\n"
        "            optimizer.step()\n"
        "            tr_losses.append(float(loss.detach().cpu().item()))\n"
        "        model.train(False)\n"
        "        with torch.no_grad():\n"
        "            val_loss_t, _ = _ctc_batch_loss(x_val, y_val_seqs)\n"
        "            val_loss = float(val_loss_t.detach().cpu().item())\n"
        "        history.append({'epoch': epoch, 'train_loss': round(sum(tr_losses) / max(1, len(tr_losses)), 6), 'validation_loss': round(val_loss, 6)})\n"
        "        if val_loss <= best_val_loss:\n"
        "            best_val_loss = val_loss\n"
        "            best_epoch = epoch\n"
        "            torch.save({'epoch': epoch, 'state_dict': model.state_dict(), 'vocab': tokenizer.itos, 'seed': cfg.seed}, best_ckpt)\n\n"
        "    saved = torch.load(best_ckpt, map_location=device, weights_only=True)\n"
        "    model.load_state_dict(saved['state_dict'])\n"
        "    model.train(False)\n"
        "    with torch.no_grad():\n"
        "        val_log_probs = model(x_val.to(device)).cpu()  # [T', B, V]\n"
        "        pred_ids = val_log_probs.argmax(dim=-1).transpose(0, 1).tolist()  # [B, T']\n\n"
        "    pred_path = out_root / 'predictions.jsonl'\n"
        "    pred_lines = []\n"
        "    for r, tok_seq in zip(val_recs, pred_ids):\n"
        "        decoded = tokenizer.greedy_decode(tok_seq)\n"
        "        pred_lines.append(json.dumps({\n"
        "            'sample_id': str(r['sample_id']),\n"
        "            'prediction': decoded,\n"
        "            'ground_truth': str(r['label']).lower().strip(),\n"
        "            'group_id': r['speaker_id'],\n"
        "            'speaker_id': r['speaker_id'],\n"
        "            'split_name': 'validation',\n"
        "        }))\n"
        "    pred_path.write_text('\\n'.join(pred_lines) + '\\n', encoding='utf-8')\n\n"
        "    duration = round(time.monotonic() - started, 3)\n"
        "    summary = {\n"
        "        'status': 'succeeded',\n"
        "        'task_type': 'speech_recognition',\n"
        "        'model_architecture': 'SpeechCTCBiGRU',\n"
        "        'vocab_size': len(tokenizer.itos),\n"
        "        'device': str(device),\n"
        "        'seed': cfg.seed,\n"
        "        'epochs_completed': len(history),\n"
        "        'best_epoch': best_epoch,\n"
        "        'best_validation_loss': round(best_val_loss, 6),\n"
        "        'parameter_count': int(total_params),\n"
        "        'train_samples': len(train_recs),\n"
        "        'validation_samples': len(val_recs),\n"
        "        'train_speakers': sorted(train_spks),\n"
        "        'validation_speakers': sorted(val_spks),\n"
        "        'duration_seconds': duration,\n"
        "        'history': history,\n"
        "    }\n"
        "    summary_path = out_root / 'training_summary.json'\n"
        "    summary_path.write_text(json.dumps(summary, indent=2), encoding='utf-8')\n"
        "    ds_cfg = DatasetPipelineConfig()\n"
        "    manifest = {\n"
        "        'job_id': os.environ.get('TOPICDOC_JOB_ID'),\n"
        "        'task_type': 'speech_recognition',\n"
        "        'framework': 'pytorch',\n"
        "        'dataset_version_id': ds_cfg.dataset_version_id,\n"
        "        'dataset_split_id': ds_cfg.approved_split_id,\n"
        "        'seed': cfg.seed,\n"
        "        'sample_rate': cfg.sample_rate,\n"
        "        'n_mels': cfg.n_mels,\n"
        "        'parameter_count': int(total_params),\n"
        "        'duration_seconds': duration,\n"
        "        'artifact_checksums': {\n"
        "            'checkpoints/best_model.pt': _sha256_file(best_ckpt),\n"
        "            'predictions.jsonl': _sha256_file(pred_path),\n"
        "            'training_summary.json': _sha256_file(summary_path),\n"
        "        },\n"
        "    }\n"
        "    (out_root / 'execution_manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')\n"
        "    return summary\n\n\n"
        "if __name__ == '__main__':\n"
        "    print(json.dumps(run_training()))\n"
    )
