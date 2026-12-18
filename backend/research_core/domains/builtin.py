"""Built-in domain plugins for TopicDoc Finder across scientific and ML domains."""

from __future__ import annotations

from typing import Any

from research_core.domains.base import (
    DomainDatasetSpec,
    DomainGapDimension,
    DomainMetricSpec,
    DomainPluginRegistry,
    ResearchDomainPlugin,
)
from research_core.schemas.research_gap import RESEARCH_DIMENSIONS


def _default_dimensions() -> list[DomainGapDimension]:
    return [DomainGapDimension(key=key, label=label) for key, label in RESEARCH_DIMENSIONS.items()]


class GeneralResearchDomainPlugin(ResearchDomainPlugin):
    """Domain-agnostic research plugin supporting labeled and unlabeled scientific datasets."""

    @property
    def domain_id(self) -> str:
        return "general"

    @property
    def display_name(self) -> str:
        return "General Research"

    @property
    def description(self) -> str:
        return "Domain-agnostic scientific literature, hypothesis, dataset, and experimentation workflow."

    def gap_dimensions(self) -> list[DomainGapDimension]:
        return _default_dimensions()

    def supported_dataset_formats(self) -> list[DomainDatasetSpec]:
        return [
            DomainDatasetSpec(format_name="csv", file_extensions=[".csv"], description="Tabular comma-separated data"),
            DomainDatasetSpec(format_name="tsv", file_extensions=[".tsv"], description="Tab-separated tabular data"),
            DomainDatasetSpec(format_name="json", file_extensions=[".json"], description="Structured JSON records"),
            DomainDatasetSpec(format_name="jsonl", file_extensions=[".jsonl"], description="Line-delimited JSON records"),
            DomainDatasetSpec(format_name="txt", file_extensions=[".txt"], description="Plain-text documents"),
            DomainDatasetSpec(format_name="parquet", file_extensions=[".parquet"], description="Columnar analytical datasets"),
            DomainDatasetSpec(format_name="npz", file_extensions=[".npz", ".npy"], description="Numerical array datasets"),
            DomainDatasetSpec(format_name="zip", file_extensions=[".zip"], description="Multi-file dataset archive"),
        ]

    def evaluation_metrics(self) -> list[DomainMetricSpec]:
        return [
            DomainMetricSpec(name="primary_metric", higher_is_better=True, description="Task-defined primary evaluation metric"),
            DomainMetricSpec(name="execution_latency_ms", higher_is_better=False, description="Wall-clock runtime in milliseconds"),
            DomainMetricSpec(name="reproducibility_pass_rate", higher_is_better=True, description="Repeated-seed consistency rate"),
        ]

    def preprocessing_recommendations(self, profile: dict[str, Any]) -> list[str]:
        recs: list[str] = []
        facts = profile.get("measured_facts") or {}
        if int(facts.get("duplicate_rows") or 0) > 0:
            recs.append("Audit duplicate records before splitting to prevent train/evaluation leakage.")
        return recs


class MachineLearningDomainPlugin(ResearchDomainPlugin):
    """Reference ML/AI experimentation plugin supporting scratch, hybrid, and pretrained models."""

    @property
    def domain_id(self) -> str:
        return "ml_research"

    @property
    def display_name(self) -> str:
        return "Machine Learning & AI"

    @property
    def description(self) -> str:
        return "Empirical ML/AI experimentation with custom, hybrid, and justified pretrained models."

    def gap_dimensions(self) -> list[DomainGapDimension]:
        return _default_dimensions()

    def supported_dataset_formats(self) -> list[DomainDatasetSpec]:
        return [
            DomainDatasetSpec(format_name="csv", file_extensions=[".csv"], description="Tabular ML benchmarks"),
            DomainDatasetSpec(format_name="tsv", file_extensions=[".tsv"], description="Tab-separated ML datasets"),
            DomainDatasetSpec(format_name="parquet", file_extensions=[".parquet"], description="Large-scale structured splits"),
            DomainDatasetSpec(format_name="json", file_extensions=[".json"], description="Structured JSON records"),
            DomainDatasetSpec(format_name="jsonl", file_extensions=[".jsonl"], description="Text/instruction corpora"),
            DomainDatasetSpec(format_name="safetensors", file_extensions=[".safetensors"], description="Tensor/feature caches"),
            DomainDatasetSpec(format_name="hdf5", file_extensions=[".h5", ".hdf5"], description="Multidimensional scientific arrays"),
            DomainDatasetSpec(format_name="zip", file_extensions=[".zip"], description="Archived dataset bundle"),
        ]

    def evaluation_metrics(self) -> list[DomainMetricSpec]:
        return [
            DomainMetricSpec(name="accuracy", higher_is_better=True, description="Classification accuracy"),
            DomainMetricSpec(name="f1_macro", higher_is_better=True, description="Macro-averaged F1 score"),
            DomainMetricSpec(name="validation_loss", higher_is_better=False, description="Held-out validation loss"),
            DomainMetricSpec(name="inference_latency_ms", higher_is_better=False, description="Per-sample inference latency"),
        ]


class TabularMLDomainPlugin(ResearchDomainPlugin):
    @property
    def domain_id(self) -> str:
        return "tabular_ml"

    @property
    def display_name(self) -> str:
        return "Tabular Machine Learning"

    @property
    def description(self) -> str:
        return "Structured relational and tabular scientific benchmarks with missingness and imbalance checks."

    def gap_dimensions(self) -> list[DomainGapDimension]:
        return _default_dimensions()

    def supported_dataset_formats(self) -> list[DomainDatasetSpec]:
        return [
            DomainDatasetSpec(format_name="csv", file_extensions=[".csv"], description="CSV table"),
            DomainDatasetSpec(format_name="tsv", file_extensions=[".tsv"], description="TSV table"),
            DomainDatasetSpec(format_name="parquet", file_extensions=[".parquet"], description="Parquet table"),
            DomainDatasetSpec(format_name="json", file_extensions=[".json"], description="JSON table records"),
        ]

    def evaluation_metrics(self) -> list[DomainMetricSpec]:
        return [
            DomainMetricSpec(name="f1_macro", higher_is_better=True, description="Macro-F1"),
            DomainMetricSpec(name="auroc", higher_is_better=True, description="ROC AUC"),
            DomainMetricSpec(name="rmse", higher_is_better=False, description="Root mean squared error"),
        ]

    def relevant_split_strategies(self) -> list[str]:
        return ["stratified", "group", "time", "random", "custom"]

    def domain_quality_checks(self, profile: dict[str, Any], metadata: dict[str, Any]) -> list[dict[str, Any]]:
        facts = profile.get("measured_facts") or {}
        checks: list[dict[str, Any]] = []
        missing_pct = float(facts.get("overall_missing_percent") or 0.0)
        if missing_pct > 20.0:
            checks.append({
                "code": "high_missingness",
                "severity": "warning",
                "detail": f"Dataset has {missing_pct:.1f}% missing cells; plan explicit imputation on train split only.",
            })
        if int(facts.get("duplicate_rows") or 0) > 0:
            checks.append({
                "code": "duplicate_rows_present",
                "severity": "warning",
                "detail": f"Detected {facts['duplicate_rows']} exact duplicate row(s).",
            })
        return checks

    def preprocessing_recommendations(self, profile: dict[str, Any]) -> list[str]:
        facts = profile.get("measured_facts") or {}
        recs = ["Fit scalers, encoders, and imputers strictly on the training split."]
        if facts.get("numeric_columns"):
            recs.append("Inspect skewed numeric features for robust scaling or log transforms.")
        return recs

    def architecture_design_guidance(self) -> list[str]:
        return [
            "Consider residual/gated tabular blocks or entity embeddings for mixed continuous+categorical features.",
            "Compare custom neural architectures against gradient-boosted baselines on identical splits.",
        ]

    def suitable_component_categories(self) -> list[str]:
        return ["input", "embedding", "dense", "feature_fusion", "normalization", "activation", "classification_head", "regression_head", "output"]

    def architecture_io_conventions(self) -> dict[str, Any]:
        return {"input_shape": ["batch", "num_features"], "output_shape": ["batch", "num_targets"]}


class NLPDomainPlugin(ResearchDomainPlugin):
    @property
    def domain_id(self) -> str:
        return "nlp"

    @property
    def display_name(self) -> str:
        return "Natural Language Processing"

    @property
    def description(self) -> str:
        return "Text corpora, document collections, and labeled or unlabeled language datasets."

    def gap_dimensions(self) -> list[DomainGapDimension]:
        return _default_dimensions()

    def supported_dataset_formats(self) -> list[DomainDatasetSpec]:
        return [
            DomainDatasetSpec(format_name="jsonl", file_extensions=[".jsonl"], description="JSON Lines corpus"),
            DomainDatasetSpec(format_name="json", file_extensions=[".json"], description="JSON corpus"),
            DomainDatasetSpec(format_name="txt", file_extensions=[".txt"], description="Plain text corpus"),
            DomainDatasetSpec(format_name="csv", file_extensions=[".csv"], description="CSV text table"),
            DomainDatasetSpec(format_name="tsv", file_extensions=[".tsv"], description="TSV text table"),
            DomainDatasetSpec(format_name="parquet", file_extensions=[".parquet"], description="Parquet text records"),
        ]

    def evaluation_metrics(self) -> list[DomainMetricSpec]:
        return [
            DomainMetricSpec(name="f1_macro", higher_is_better=True, description="Macro-F1"),
            DomainMetricSpec(name="perplexity", higher_is_better=False, description="Token perplexity"),
            DomainMetricSpec(name="exact_match", higher_is_better=True, description="Exact match score"),
        ]

    def relevant_split_strategies(self) -> list[str]:
        return ["group", "stratified", "time", "random", "custom"]

    def domain_quality_checks(self, profile: dict[str, Any], metadata: dict[str, Any]) -> list[dict[str, Any]]:
        facts = profile.get("measured_facts") or {}
        checks: list[dict[str, Any]] = []
        if int(facts.get("empty_documents") or 0) > 0:
            checks.append({
                "code": "empty_text_documents",
                "severity": "warning",
                "detail": f"Found {facts['empty_documents']} empty or whitespace-only text document(s).",
            })
        return checks

    def preprocessing_recommendations(self, profile: dict[str, Any]) -> list[str]:
        return [
            "Normalize Unicode whitespace while preserving domain punctuation when required.",
            "Deduplicate near-identical documents before train/validation/test splitting.",
        ]

    def architecture_design_guidance(self) -> list[str]:
        return [
            "Match positional/attention mechanism range to measured sequence token lengths.",
            "Consider efficient linear/sparse attention or hybrid bi-encoder designs for long sequences.",
        ]

    def suitable_component_categories(self) -> list[str]:
        return ["input", "embedding", "attention", "transformer_block", "recurrent", "pooling", "normalization", "classification_head", "output"]

    def architecture_io_conventions(self) -> dict[str, Any]:
        return {"input_shape": ["batch", "seq_len"], "output_shape": ["batch", "num_classes_or_vocab"]}


class SpeechDomainPlugin(ResearchDomainPlugin):
    @property
    def domain_id(self) -> str:
        return "speech"

    @property
    def display_name(self) -> str:
        return "Speech & Audio"

    @property
    def description(self) -> str:
        return "WAV recordings, acoustic corpora, and speaker-grouped audio benchmarks."

    def gap_dimensions(self) -> list[DomainGapDimension]:
        return _default_dimensions()

    def supported_dataset_formats(self) -> list[DomainDatasetSpec]:
        return [
            DomainDatasetSpec(format_name="wav", file_extensions=[".wav"], description="PCM WAV audio"),
            DomainDatasetSpec(format_name="zip", file_extensions=[".zip"], description="Archive of WAV recordings and metadata"),
            DomainDatasetSpec(format_name="csv", file_extensions=[".csv"], description="Audio metadata manifest"),
            DomainDatasetSpec(format_name="json", file_extensions=[".json"], description="Audio metadata JSON"),
        ]

    def evaluation_metrics(self) -> list[DomainMetricSpec]:
        return [
            DomainMetricSpec(name="wer", higher_is_better=False, description="Word error rate"),
            DomainMetricSpec(name="cer", higher_is_better=False, description="Character error rate"),
            DomainMetricSpec(name="f1_macro", higher_is_better=True, description="Classification F1"),
        ]

    def relevant_split_strategies(self) -> list[str]:
        return ["group", "stratified", "random", "custom"]

    def domain_quality_checks(self, profile: dict[str, Any], metadata: dict[str, Any]) -> list[dict[str, Any]]:
        facts = profile.get("measured_facts") or {}
        checks: list[dict[str, Any]] = []
        sample_rates = facts.get("sample_rate_distribution") or {}
        if len(sample_rates) > 1:
            checks.append({
                "code": "mixed_sample_rates",
                "severity": "warning",
                "detail": f"Detected multiple WAV sample rates: {sample_rates}.",
            })
        if facts.get("corrupted_files"):
            checks.append({
                "code": "corrupted_audio_files",
                "severity": "error",
                "detail": f"Corrupted audio file(s): {facts['corrupted_files']}.",
            })
        return checks

    def preprocessing_recommendations(self, profile: dict[str, Any]) -> list[str]:
        return [
            "Resample audio deterministically to a single sample rate (e.g., 16 kHz) if multiple rates exist.",
            "Always split by speaker_id (group split) when speaker identifiers are present to avoid speaker leakage.",
        ]

    def architecture_design_guidance(self) -> list[str]:
        return [
            "Front-end feature extractors (e.g., spectral/Conv1D) followed by temporal attention or Conformer/RNN encoders suit speech tasks.",
            "Ensure stride downsampling aligns with target frame-level or utterance-level heads.",
        ]

    def suitable_component_categories(self) -> list[str]:
        return ["input", "feature_extraction", "convolution", "recurrent", "attention", "transformer_block", "pooling", "normalization", "classification_head", "output"]

    def architecture_io_conventions(self) -> dict[str, Any]:
        return {"input_shape": ["batch", "channels_or_freq", "time_steps"], "output_shape": ["batch", "num_classes"]}

    def evaluation_protocol(self) -> dict[str, Any]:
        return {
            "domain_id": "speech",
            "default_task_type": "speech_recognition",
            "requires_group_aware_stats": True,
            "preferred_split_strategies": ["group", "stratified"],
            "pseudonymous_group_fields": ["speaker_id", "group_id", "severity_group", "recording_condition"],
        }

    def error_analysis_hooks(self) -> list[str]:
        return [
            "wer_substitution_deletion_insertion",
            "speaker_group_breakdown",
            "severity_group_breakdown",
            "recording_condition_breakdown",
            "confidence_buckets",
        ]

    def robustness_transformations(self) -> list[dict[str, Any]]:
        return [
            {"id": "additive_snr_noise", "label": "Additive Acoustic SNR Noise", "preserves_labels": True},
            {"id": "temporal_masking", "label": "SpecAugment / Time Masking", "preserves_labels": True},
            {"id": "input_length_variation", "label": "Duration / Utterance Length Stress", "preserves_labels": True},
            {"id": "speaker_holdout_shift", "label": "Unseen Speaker Group Shift", "preserves_labels": True},
        ]


class ComputerVisionDomainPlugin(ResearchDomainPlugin):
    @property
    def domain_id(self) -> str:
        return "computer_vision"

    @property
    def display_name(self) -> str:
        return "Computer Vision"

    @property
    def description(self) -> str:
        return "Image datasets and archives with resolution, color mode, and corruption verification."

    def gap_dimensions(self) -> list[DomainGapDimension]:
        return _default_dimensions()

    def supported_dataset_formats(self) -> list[DomainDatasetSpec]:
        return [
            DomainDatasetSpec(format_name="png", file_extensions=[".png"], description="PNG image"),
            DomainDatasetSpec(format_name="jpeg", file_extensions=[".jpg", ".jpeg"], description="JPEG image"),
            DomainDatasetSpec(format_name="gif", file_extensions=[".gif"], description="GIF image"),
            DomainDatasetSpec(format_name="bmp", file_extensions=[".bmp"], description="BMP image"),
            DomainDatasetSpec(format_name="webp", file_extensions=[".webp"], description="WebP image"),
            DomainDatasetSpec(format_name="zip", file_extensions=[".zip"], description="Image dataset archive"),
        ]

    def evaluation_metrics(self) -> list[DomainMetricSpec]:
        return [
            DomainMetricSpec(name="accuracy", higher_is_better=True, description="Top-1 accuracy"),
            DomainMetricSpec(name="map", higher_is_better=True, description="Mean average precision"),
            DomainMetricSpec(name="iou", higher_is_better=True, description="Intersection over Union"),
        ]

    def relevant_split_strategies(self) -> list[str]:
        return ["stratified", "group", "random", "custom"]

    def domain_quality_checks(self, profile: dict[str, Any], metadata: dict[str, Any]) -> list[dict[str, Any]]:
        facts = profile.get("measured_facts") or {}
        checks: list[dict[str, Any]] = []
        if facts.get("corrupted_files"):
            checks.append({
                "code": "corrupted_image_files",
                "severity": "error",
                "detail": f"Corrupted image file(s): {facts['corrupted_files']}.",
            })
        color_modes = facts.get("color_modes") or {}
        if len(color_modes) > 1:
            checks.append({
                "code": "mixed_color_modes",
                "severity": "warning",
                "detail": f"Mixed image color modes detected: {color_modes}.",
            })
        return checks

    def preprocessing_recommendations(self, profile: dict[str, Any]) -> list[str]:
        return [
            "Standardize color channels (e.g., convert grayscale/RGBA consistently) during data loading.",
            "Apply augmentations strictly to the training split.",
        ]

    def architecture_design_guidance(self) -> list[str]:
        return [
            "Verify spatial channel dimensions match input image channels (e.g., RGB=3, grayscale=1).",
            "Combine multi-scale convolutions or patch embeddings with explicit spatial pooling before heads.",
        ]

    def suitable_component_categories(self) -> list[str]:
        return ["input", "convolution", "pooling", "normalization", "activation", "attention", "transformer_block", "feature_fusion", "classification_head", "output"]

    def architecture_io_conventions(self) -> dict[str, Any]:
        return {"input_shape": ["batch", "channels", "height", "width"], "output_shape": ["batch", "num_classes"]}

    def evaluation_protocol(self) -> dict[str, Any]:
        return {
            "domain_id": "computer_vision",
            "default_task_type": "vision",
            "requires_group_aware_stats": False,
            "preferred_split_strategies": ["stratified", "group", "random"],
        }

    def robustness_transformations(self) -> list[dict[str, Any]]:
        return [
            {"id": "gaussian_blur_corruption", "label": "Optical Blur / Corruption", "preserves_labels": True},
            {"id": "occlusion_cutout", "label": "Spatial Cutout / Occlusion", "preserves_labels": True},
            {"id": "resolution_scaling", "label": "Input Resolution Shift", "preserves_labels": True},
        ]


class CybersecurityDomainPlugin(ResearchDomainPlugin):
    @property
    def domain_id(self) -> str:
        return "cybersecurity"

    @property
    def display_name(self) -> str:
        return "Cybersecurity & Telemetry"

    @property
    def description(self) -> str:
        return "Network flows, log records, and security telemetry requiring time/session leakage controls."

    def gap_dimensions(self) -> list[DomainGapDimension]:
        return _default_dimensions()

    def supported_dataset_formats(self) -> list[DomainDatasetSpec]:
        return [
            DomainDatasetSpec(format_name="csv", file_extensions=[".csv"], description="CSV flow/log telemetry"),
            DomainDatasetSpec(format_name="tsv", file_extensions=[".tsv"], description="TSV logs"),
            DomainDatasetSpec(format_name="jsonl", file_extensions=[".jsonl"], description="JSONL security events"),
            DomainDatasetSpec(format_name="json", file_extensions=[".json"], description="JSON telemetry records"),
            DomainDatasetSpec(format_name="parquet", file_extensions=[".parquet"], description="Columnar telemetry"),
            DomainDatasetSpec(format_name="txt", file_extensions=[".txt"], description="Plain-text log traces"),
        ]

    def evaluation_metrics(self) -> list[DomainMetricSpec]:
        return [
            DomainMetricSpec(name="f1_macro", higher_is_better=True, description="Macro-F1"),
            DomainMetricSpec(name="pr_auc", higher_is_better=True, description="Precision-Recall AUC"),
            DomainMetricSpec(name="false_positive_rate", higher_is_better=False, description="False positive alert rate"),
        ]

    def relevant_split_strategies(self) -> list[str]:
        return ["time", "group", "stratified", "random", "custom"]

    def preprocessing_recommendations(self, profile: dict[str, Any]) -> list[str]:
        return [
            "Prefer time-based or host/session group splits to avoid temporal look-ahead leakage.",
            "Evaluate rare attack classes using PR-AUC and false-positive rate under severe class imbalance.",
        ]


def create_default_domain_registry() -> DomainPluginRegistry:
    return DomainPluginRegistry([
        GeneralResearchDomainPlugin(),
        MachineLearningDomainPlugin(),
        TabularMLDomainPlugin(),
        NLPDomainPlugin(),
        SpeechDomainPlugin(),
        ComputerVisionDomainPlugin(),
        CybersecurityDomainPlugin(),
    ])
