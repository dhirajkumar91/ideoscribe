"""Specification-only architecture component registry with PyTorch, TensorFlow, and JAX metadata.

Note: Appearance of a component entry in this registry describes architectural
semantics, constraints, and framework support only; it does NOT mean executable
code has been generated or implemented (that belongs to later phases).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

COMPONENT_CATEGORIES = (
    "input",
    "dense",
    "convolution",
    "recurrent",
    "attention",
    "transformer_block",
    "normalization",
    "activation",
    "pooling",
    "embedding",
    "feature_extraction",
    "feature_fusion",
    "classification_head",
    "regression_head",
    "output",
)


class ComponentDefinition(BaseModel):
    key: str
    category: str
    display_name: str
    description: str
    supported_frameworks: list[str] = Field(default_factory=lambda: ["pytorch", "tensorflow", "jax"])
    framework_mappings: dict[str, str] = Field(default_factory=dict)
    required_config_keys: list[str] = Field(default_factory=list)
    config_schema: dict[str, Any] = Field(default_factory=dict)
    input_rank_constraints: list[int] = Field(default_factory=list)
    output_rank_constraints: list[int] = Field(default_factory=list)
    specification_only: bool = True
    implemented_in_runtime: bool = False


class ArchitectureComponentRegistry:
    """In-memory catalog of reusable architecture component building blocks."""

    def __init__(self, entries: list[ComponentDefinition] | None = None) -> None:
        self._entries: dict[str, ComponentDefinition] = {}
        for item in entries or []:
            self.register(item)

    def register(self, entry: ComponentDefinition) -> None:
        self._entries[entry.key.strip().lower()] = entry

    def get(self, key: str) -> ComponentDefinition | None:
        return self._entries.get(str(key or "").strip().lower())

    def list_all(self, *, category: str | None = None) -> list[dict[str, Any]]:
        items = self._entries.values()
        if category:
            cat = category.strip().lower()
            items = [e for e in items if e.category == cat]
        return [item.model_dump(mode="json") for item in items]

    def categories(self) -> list[str]:
        return list(COMPONENT_CATEGORIES)


def create_default_component_registry() -> ArchitectureComponentRegistry:
    entries = [
        ComponentDefinition(
            key="input_tensor",
            category="input",
            display_name="Input Tensor Spec",
            description="Defines expected tensor rank, feature/channel dims, and dtype contract.",
            framework_mappings={"pytorch": "InputSpec", "tensorflow": "tf.keras.Input", "jax": "ArraySpec"},
            required_config_keys=[],
            config_schema={"shape": {"type": "array"}, "dtype": {"type": "string"}},
        ),
        ComponentDefinition(
            key="linear_dense",
            category="dense",
            display_name="Dense Linear Projection",
            description="Fully connected affine layer mapping in_features to out_features.",
            framework_mappings={"pytorch": "torch.nn.Linear", "tensorflow": "tf.keras.layers.Dense", "jax": "flax.linen.Dense"},
            required_config_keys=["in_features", "out_features"],
            config_schema={"in_features": {"type": "integer", "min": 1}, "out_features": {"type": "integer", "min": 1}, "bias": {"type": "boolean"}},
        ),
        ComponentDefinition(
            key="conv1d",
            category="convolution",
            display_name="1D Convolution",
            description="Temporal or sequence 1D convolution layer.",
            framework_mappings={"pytorch": "torch.nn.Conv1d", "tensorflow": "tf.keras.layers.Conv1D", "jax": "flax.linen.Conv"},
            required_config_keys=["in_channels", "out_channels", "kernel_size"],
            config_schema={"in_channels": {"type": "integer", "min": 1}, "out_channels": {"type": "integer", "min": 1}, "kernel_size": {"type": "integer", "min": 1}, "stride": {"type": "integer", "min": 1}},
            input_rank_constraints=[3],
            output_rank_constraints=[3],
        ),
        ComponentDefinition(
            key="conv2d",
            category="convolution",
            display_name="2D Spatial Convolution",
            description="Spatial 2D convolution over image/spectrogram grids.",
            framework_mappings={"pytorch": "torch.nn.Conv2d", "tensorflow": "tf.keras.layers.Conv2D", "jax": "flax.linen.Conv"},
            required_config_keys=["in_channels", "out_channels", "kernel_size"],
            config_schema={"in_channels": {"type": "integer", "min": 1}, "out_channels": {"type": "integer", "min": 1}, "kernel_size": {"type": "integer", "min": 1}},
            input_rank_constraints=[4],
            output_rank_constraints=[4],
        ),
        ComponentDefinition(
            key="recurrent_gru",
            category="recurrent",
            display_name="Recurrent GRU / LSTM Block",
            description="Gated recurrent sequence encoder supporting bidirectional passes.",
            framework_mappings={"pytorch": "torch.nn.GRU", "tensorflow": "tf.keras.layers.GRU", "jax": "flax.linen.GRUCell"},
            required_config_keys=["input_size", "hidden_size"],
            config_schema={"input_size": {"type": "integer", "min": 1}, "hidden_size": {"type": "integer", "min": 1}, "num_layers": {"type": "integer", "min": 1}, "bidirectional": {"type": "boolean"}},
            input_rank_constraints=[3],
        ),
        ComponentDefinition(
            key="multihead_attention",
            category="attention",
            display_name="Multi-Head Self/Cross Attention",
            description="Scaled dot-product multi-head attention across sequence positions.",
            framework_mappings={"pytorch": "torch.nn.MultiheadAttention", "tensorflow": "tf.keras.layers.MultiHeadAttention", "jax": "flax.linen.MultiHeadDotProductAttention"},
            required_config_keys=["embed_dim", "num_heads"],
            config_schema={"embed_dim": {"type": "integer", "min": 1}, "num_heads": {"type": "integer", "min": 1}, "dropout": {"type": "number", "min": 0.0, "max": 0.9}},
            input_rank_constraints=[3],
            output_rank_constraints=[3],
        ),
        ComponentDefinition(
            key="transformer_encoder_block",
            category="transformer_block",
            display_name="Transformer Encoder Block",
            description="Pre-norm/post-norm attention + feed-forward residual encoder layer.",
            framework_mappings={"pytorch": "torch.nn.TransformerEncoderLayer", "tensorflow": "keras_nlp.layers.TransformerEncoder", "jax": "CustomFlaxTransformerBlock"},
            required_config_keys=["d_model", "num_heads"],
            config_schema={"d_model": {"type": "integer", "min": 1}, "num_heads": {"type": "integer", "min": 1}, "dim_feedforward": {"type": "integer", "min": 1}, "num_layers": {"type": "integer", "min": 1}},
            input_rank_constraints=[3],
            output_rank_constraints=[3],
        ),
        ComponentDefinition(
            key="layer_norm",
            category="normalization",
            display_name="Layer / Batch Normalization",
            description="Feature normalization across hidden or channel dimensions.",
            framework_mappings={"pytorch": "torch.nn.LayerNorm", "tensorflow": "tf.keras.layers.LayerNormalization", "jax": "flax.linen.LayerNorm"},
            required_config_keys=["normalized_shape"],
            config_schema={"normalized_shape": {"type": "integer_or_int_list", "min": 1}},
        ),
        ComponentDefinition(
            key="activation_gelu",
            category="activation",
            display_name="Non-Linear Activation",
            description="Elementwise activation function (GELU, SiLU, ReLU, Tanh).",
            framework_mappings={"pytorch": "torch.nn.GELU", "tensorflow": "tf.keras.activations.gelu", "jax": "jax.nn.gelu"},
            required_config_keys=[],
            config_schema={"fn": {"type": "string"}},
        ),
        ComponentDefinition(
            key="global_pooling",
            category="pooling",
            display_name="Global / Adaptive Pooling",
            description="Aggregates spatial or temporal dimension into a fixed-width representation.",
            framework_mappings={"pytorch": "torch.nn.AdaptiveAvgPool1d", "tensorflow": "tf.keras.layers.GlobalAveragePooling1D", "jax": "jnp.mean"},
            required_config_keys=[],
            config_schema={"mode": {"type": "string"}},
        ),
        ComponentDefinition(
            key="token_or_entity_embedding",
            category="embedding",
            display_name="Discrete / Entity Embedding",
            description="Maps discrete token or categorical indices into dense vectors.",
            framework_mappings={"pytorch": "torch.nn.Embedding", "tensorflow": "tf.keras.layers.Embedding", "jax": "flax.linen.Embed"},
            required_config_keys=["num_embeddings", "embedding_dim"],
            config_schema={"num_embeddings": {"type": "integer", "min": 1}, "embedding_dim": {"type": "integer", "min": 1}},
        ),
        ComponentDefinition(
            key="custom_feature_extractor",
            category="feature_extraction",
            display_name="Domain Feature Extractor",
            description="Modality-specific front-end block (spectral, patch, or continuous-time encoder).",
            framework_mappings={"pytorch": "CustomModule", "tensorflow": "tf.keras.layers.Layer", "jax": "flax.linen.Module"},
            required_config_keys=["out_features"],
            config_schema={"in_features": {"type": "integer", "min": 1}, "out_features": {"type": "integer", "min": 1}},
        ),
        ComponentDefinition(
            key="gated_feature_fusion",
            category="feature_fusion",
            display_name="Multi-Branch Feature Fusion",
            description="Concatenation, cross-attention, or gated fusion across parallel branches.",
            framework_mappings={"pytorch": "CustomFusionModule", "tensorflow": "tf.keras.layers.Concatenate", "jax": "CustomFlaxFusion"},
            required_config_keys=["out_features"],
            config_schema={"fusion_mode": {"type": "string"}, "out_features": {"type": "integer", "min": 1}},
        ),
        ComponentDefinition(
            key="classification_head",
            category="classification_head",
            display_name="Classification Head",
            description="Projects hidden representations to class logits.",
            framework_mappings={"pytorch": "torch.nn.Linear", "tensorflow": "tf.keras.layers.Dense", "jax": "flax.linen.Dense"},
            required_config_keys=["in_features", "num_classes"],
            config_schema={"in_features": {"type": "integer", "min": 1}, "num_classes": {"type": "integer", "min": 2}},
        ),
        ComponentDefinition(
            key="regression_head",
            category="regression_head",
            display_name="Regression / Continuous Head",
            description="Projects hidden representations to continuous target outputs.",
            framework_mappings={"pytorch": "torch.nn.Linear", "tensorflow": "tf.keras.layers.Dense", "jax": "flax.linen.Dense"},
            required_config_keys=["in_features", "output_dim"],
            config_schema={"in_features": {"type": "integer", "min": 1}, "output_dim": {"type": "integer", "min": 1}},
        ),
        ComponentDefinition(
            key="output_layer",
            category="output",
            display_name="Model Output Contract",
            description="Specifies final logits/predictions shape and task loss linkage.",
            framework_mappings={"pytorch": "OutputSpec", "tensorflow": "OutputSpec", "jax": "OutputSpec"},
            required_config_keys=[],
            config_schema={"shape": {"type": "array"}},
        ),
    ]
    return ArchitectureComponentRegistry(entries)
