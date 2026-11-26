"""Embedding 适配层（004）。

P0/P1 的 `StubEmbedder` 仍然是默认降级实现：确定性词法哈希向量，**不是语义模型**。
P2/P3 接入 `Siglip2OnnxEmbedder`：SigLIP 2 的文本/图像编码器共享同一个 768 维空间，
因此文本、图片、视频帧之间可以直接做余弦比较；它**不是** EmbeddingGemma 2，
能力接口与检索响应必须按真实模型声明，不能写成 `omni_v1`。

设计约束：
- 真实权重缺失/ONNX 后端未安装时，构造即失败（`EmbedderUnavailable`），
  不允许静默回退到 stub 后仍对外宣称语义检索。
- 图像预处理与 tokenizer 固定在这里，索引与查询共用同一套，避免"入库/查询漂移"。
"""

from __future__ import annotations

import hashlib
import math
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from .text import normalize_text, tokenize

DIMENSION = 768
MRL_DIMS = (512, 256, 128)
STUB_PROFILE_ID = "stub_text_v1"
SIGLIP_PROFILE_ID = "siglip2_base_patch16_224_int8_v1"
SIGLIP_MODEL_ID = "onnx-community/siglip2-base-patch16-224-ONNX"
SIGLIP_IMAGE_SIZE = 224
SIGLIP_TEXT_MAX_LENGTH = 64

# EmbeddingGemma 2：单一共享空间的 omni profile。权重可放外置盘，
# 但 profile 指纹必须能复现（模型、维度、精度、prompt 版本）。
EG2_PROFILE_ID = "omni_v1"
EG2_MODEL_ID = "google/embeddinggemma-2"
EG2_MAX_TOKENS = 8192
EG2_PROMPT_VERSION = "eg2-query-document-v1"
# 每张图片占 280 个 soft token；一次喂 32 张会让 vision tower 的激活在 f32 下冲到 ~9 GB，
# 任务证据帧（最多 60 张）会直接把 MPS 打爆。固定 8 张/批，与 SigLIP 路径一致。
EG2_IMAGE_BATCH = 8


class EmbedderUnavailable(RuntimeError):
    """真实编码器未配置/未加载。调用方必须如实降级，不得回退成伪语义。"""


class Embedder(Protocol):
    profile_id: str
    model_id: str
    revision: str
    dimension: int
    modalities: tuple[str, ...]
    semantic: bool

    def embed_texts(self, texts: list[str]) -> list[list[float]]: ...


class ImageEmbedder(Protocol):
    """可选的视觉通道；stub 不实现，调用方必须先用 `hasattr` 判断。"""

    def embed_images(self, paths: list[Path]) -> list[list[float]]: ...


def _bucket(token: str) -> tuple[int, float]:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "big")
    return value % DIMENSION, 1.0 if (value >> 63) & 1 else -1.0


def _l2(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector))
    if norm <= 0:
        return vector
    return [x / norm for x in vector]


@dataclass(frozen=True)
class StubEmbedder:
    """确定性词法哈希向量：同文本同向量，不同文本大概率不同。

    只用于管线连通与测试；`semantic=False` 是所有 UI 文案的依据。
    """

    profile_id: str = STUB_PROFILE_ID
    model_id: str = "stub-hash-ngram"
    revision: str = "local-v1"
    dimension: int = DIMENSION
    modalities: tuple[str, ...] = ("text",)
    semantic: bool = False
    reason: str = "stub_embedder_not_semantic"

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for text in texts:
            norm = normalize_text(text)
            vector = [0.0] * self.dimension
            tokens = tokenize(norm)
            # 单字/词 + 双字（tokenize 已含），再加整串的字符三元组，
            # 让短查询与长文本至少有稳定的重叠信号。
            for token in tokens:
                idx, sign = _bucket(token)
                vector[idx] += sign
            compact = norm.replace(" ", "")
            for i in range(max(0, len(compact) - 2)):
                idx, sign = _bucket("3:" + compact[i:i + 3])
                vector[idx] += 0.5 * sign
            out.append(_l2(vector))
        return out

    def profile(self) -> dict:
        return {
            "id": self.profile_id,
            "family": "stub",
            "model_id": self.model_id,
            "revision": self.revision,
            "modalities": list(self.modalities),
            "dimension": self.dimension,
            "mrl_dims": list(MRL_DIMS),
            "dtype": "f32",
            "quantization": "none",
            "semantic": self.semantic,
            "status": "degraded",
            "reason": self.reason,
        }


class Siglip2OnnxEmbedder:
    """SigLIP 2 base（224px）的 ONNX Runtime 双塔编码器。

    文本与图像各自一个 ONNX 文件，取 `pooler_output`（投影后的 embedding）后 L2 归一化。
    权重是 int8 动态量化版本：CPU 可跑，但**不是** fp32 精度；响应里会如实写
    `model_id` / `quantization=int8`，不冒充 EmbeddingGemma 2。
    """

    profile_id = SIGLIP_PROFILE_ID
    model_id = SIGLIP_MODEL_ID
    dimension = DIMENSION
    modalities: tuple[str, ...] = ("text", "image", "video")
    semantic = True

    def __init__(self, model_dir: str | Path, *, revision: str = "main"):
        path = Path(model_dir)
        if not path.is_absolute():
            path = Path.cwd() / path
        self.model_dir = path
        self.revision = revision or "main"
        text_path = path / "onnx" / "text_model_int8.onnx"
        vision_path = path / "onnx" / "vision_model_int8.onnx"
        tokenizer_path = path / "tokenizer.json"
        missing = [str(p) for p in (text_path, vision_path, tokenizer_path) if not p.is_file()]
        if missing:
            raise EmbedderUnavailable(
                "retrieval_model_missing:" + ",".join(Path(p).name for p in missing)
            )
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError as exc:  # pragma: no cover - 依赖缺失时明确报错
            raise EmbedderUnavailable("retrieval_backend_missing:onnxruntime/tokenizers") from exc

        options = ort.SessionOptions()
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        options.intra_op_num_threads = max(1, min(4, threading.active_count() or 1))
        self._np = np
        self._text_session = ort.InferenceSession(
            str(text_path), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self._vision_session = ort.InferenceSession(
            str(vision_path), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self._text_input = self._text_session.get_inputs()[0].name
        self._vision_input = self._vision_session.get_inputs()[0].name
        self._text_output = self._pick_output(self._text_session, "pooler_output")
        self._vision_output = self._pick_output(self._vision_session, "pooler_output")
        tokenizer = Tokenizer.from_file(str(tokenizer_path))
        tokenizer.enable_truncation(max_length=SIGLIP_TEXT_MAX_LENGTH)
        tokenizer.enable_padding(
            length=SIGLIP_TEXT_MAX_LENGTH, pad_id=0, pad_token="<pad>"
        )
        self._tokenizer = tokenizer
        self._lock = threading.Lock()

    @staticmethod
    def _pick_output(session, preferred: str) -> str:
        names = [item.name for item in session.get_outputs()]
        if preferred in names:
            return preferred
        if len(names) >= 2:
            return names[1]
        return names[0]

    def profile(self) -> dict:
        return {
            "id": self.profile_id,
            "family": "siglip2",
            "model_id": self.model_id,
            "revision": self.revision,
            "modalities": list(self.modalities),
            "dimension": self.dimension,
            # SigLIP 2 没有 MRL；声明空而不是套用 768 模型的 512/256/128，
            # 否则能力接口会把不存在的截断能力标成可用（FR-033/SC-012）。
            "mrl_dims": [],
            "max_tokens": SIGLIP_TEXT_MAX_LENGTH,
            "dtype": "int8",
            "quantization": "int8",
            "semantic": True,
            "status": "ok",
            "reason": None,
            "image_size": SIGLIP_IMAGE_SIZE,
            "text_max_length": SIGLIP_TEXT_MAX_LENGTH,
            "note": "SigLIP 2 base 224 (int8 ONNX); not EmbeddingGemma 2",
        }

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        with self._lock:
            encoded = self._tokenizer.encode_batch([str(t or "") for t in texts])
            ids = self._np.asarray([item.ids for item in encoded], dtype=self._np.int64)
            output = self._text_session.run(
                [self._text_output], {self._text_input: ids}
            )[0]
        return [_l2([float(x) for x in row]) for row in output]

    def embed_images(self, paths: list[Path]) -> list[list[float]]:
        if not paths:
            return []
        out: list[list[float]] = []
        # 批大小固定为 8：int8 视觉塔在 CPU 上单批 8 张 224px 约 0.2–0.8s。
        for start in range(0, len(paths), 8):
            batch = [self._preprocess(path) for path in paths[start:start + 8]]
            tensor = self._np.stack(batch)
            with self._lock:
                output = self._vision_session.run(
                    [self._vision_output], {self._vision_input: tensor}
                )[0]
            out.extend(_l2([float(x) for x in row]) for row in output)
        return out

    def embed_image_bytes(self, data: bytes) -> list[float]:
        from io import BytesIO

        from PIL import Image, ImageOps

        image = Image.open(BytesIO(data))
        image = ImageOps.exif_transpose(image).convert("RGB")
        return self._embed_pil(image)

    def _embed_pil(self, image) -> list[float]:
        image = image.convert("RGB").resize(
            (SIGLIP_IMAGE_SIZE, SIGLIP_IMAGE_SIZE), _pil_bilinear()
        )
        tensor = self._to_tensor(image)
        with self._lock:
            output = self._vision_session.run(
                [self._vision_output], {self._vision_input: tensor[None]}
            )[0]
        return _l2([float(x) for x in output[0]])

    def _preprocess(self, path: Path):
        from PIL import Image, ImageOps

        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source).convert("RGB").resize(
                (SIGLIP_IMAGE_SIZE, SIGLIP_IMAGE_SIZE), _pil_bilinear()
            )
        return self._to_tensor(image)

    def _to_tensor(self, image):
        array = self._np.asarray(image, dtype=self._np.float32) / 255.0
        array = (array - 0.5) / 0.5
        return array.transpose(2, 0, 1)


def _pil_bilinear():
    from PIL import Image

    return getattr(Image, "Resampling", Image).BILINEAR


class EmbeddingGemma2Embedder:
    """EmbeddingGemma 2（740M，多模态）的 sentence-transformers 后端。

    与 SigLIP 2 的三处关键差异，漏一条都会掉点：
    1. 查询与文档必须用不同 prompt（`encode_query` / `encode_document`）——非对称检索
       靠它区分「找什么」和「被找的内容」，裸文本编码会让命中率明显下降；
    2. 池化由模型自带的 Pooling 模块完成（mean + 512→768 投影），这里不手工池化；
    3. 文本、图片、视频帧共享同一 768 维空间，图片走 `{"image": ...}` 多模态输入。

    音频塔不加载、也不声明：v1 音频不进入验收门禁。权重可放外置盘；
    目录缺失或不可读时构造即失败，不允许静默回退到 stub 后仍宣称语义检索。
    """

    profile_id = EG2_PROFILE_ID
    model_id = EG2_MODEL_ID
    semantic = True
    modalities: tuple[str, ...] = ("text", "image", "video")

    def __init__(self, model_dir: str | Path, *, device: str = "auto",
                 dtype: str = "float32", revision: str = "main",
                 truncate_dim: int = DIMENSION):
        path = Path(model_dir)
        if not path.is_absolute():
            path = Path.cwd() / path
        if not path.is_dir():
            raise EmbedderUnavailable(f"retrieval_model_missing:{path}")
        weights = [*path.glob("*.safetensors"), *path.glob("pytorch_model.bin")]
        if not weights:
            raise EmbedderUnavailable(f"retrieval_model_missing:{path.name}/model.safetensors")
        try:
            import torch
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise EmbedderUnavailable(
                "retrieval_backend_missing:torch/sentence-transformers"
            ) from exc

        self._torch = torch
        want = str(dtype or "float32").strip().lower()
        if want in ("fp16", "float16", "half"):
            # 官方明确 fp16 会 NaN 或静默劣化（spec FR-037）；这里直接拒绝而不是悄悄改成 f32。
            raise EmbedderUnavailable("retrieval_dtype_forbidden:fp16")
        torch_dtype = torch.bfloat16 if want in ("bf16", "bfloat16") else torch.float32
        self._torch_dtype = "bfloat16" if torch_dtype is torch.bfloat16 else "float32"
        self._device = _resolve_device(torch, device)
        self.revision = revision or "main"
        self._truncate_dim = int(truncate_dim or DIMENSION)
        try:
            self._model = SentenceTransformer(
                str(path), device=self._device, truncate_dim=self._truncate_dim,
                model_kwargs={"torch_dtype": torch_dtype},
            )
        except Exception as exc:  # noqa: BLE001 - 加载失败必须显式降级
            raise EmbedderUnavailable(
                f"retrieval_model_load_failed:{type(exc).__name__}:{str(exc)[:160]}"
            ) from exc
        dim_of = getattr(self._model, "get_embedding_dimension", None) \
            or self._model.get_sentence_embedding_dimension
        self.dimension = min(self._truncate_dim, int(dim_of() or DIMENSION))
        self._lock = threading.Lock()

    def profile(self) -> dict:
        # MRL 只在不超过当前维度时成立；截断到 512 后不能把 768 写进候选维度。
        mrl = [dim for dim in MRL_DIMS if dim <= self.dimension]
        return {
            "id": self.profile_id,
            "family": "embeddinggemma2",
            "model_id": self.model_id,
            "revision": self.revision,
            "modalities": list(self.modalities),
            "dimension": self.dimension,
            "mrl_dims": mrl,
            "max_tokens": EG2_MAX_TOKENS,
            "dtype": self._torch_dtype,
            "quantization": "none",
            "device": self._device,
            "prompt_version": EG2_PROMPT_VERSION,
            "license": "Apache-2.0",
            "semantic": True,
            "status": "ok",
            "reason": None,
            # 校准值跟着模型走；search 在配置为 0（自动）时读这里。
            # 初值来自 2026-10-23 实测（330 段库视频、4,630 帧、24 条中英查询）：
            # 正确视频得分 0.46–0.67（均值 0.60），无匹配查询最高 0.65。
            # 两者重叠，单靠绝对阈值无法既保召回又压噪声，因此这里取偏保守的一档：
            # 宁可返回「未命中」，也不把无关片段标成弱命中（宪法 Principle V）。
            # 真正的解法是 caption 索引或均值中心化后再标定，见 T113/T116。
            "thresholds": {
                "text_weak": 0.55,
                "text_strong": 0.63,
                "media_weak": 0.70,
                "media_strong": 0.90,
            },
            "note": "EmbeddingGemma 2 (text/image/video) via sentence-transformers; audio tower not loaded",
        }

    def _run(self, inputs, mode: str, batch_size: int | None = None):
        import numpy as np

        kwargs = {"normalize_embeddings": True, "convert_to_numpy": True}
        if batch_size:
            kwargs["batch_size"] = batch_size
        try:
            with self._lock:
                if mode == "query":
                    out = self._model.encode_query(inputs, **kwargs)
                elif mode == "document":
                    out = self._model.encode_document(inputs, **kwargs)
                else:
                    out = self._model.encode(inputs, **kwargs)
            return [[float(x) for x in row] for row in np.asarray(out, dtype=np.float32)]
        finally:
            # MPS 的缓存分配器会把上一批的显存留着复用；批量入库时它会一路涨到 OOM
            # （实测 330 段视频后 60 张证据帧的任务必定失败）。每批之后主动归还。
            if self._device == "mps":
                self._torch.mps.empty_cache()

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """索引侧文本（事件描述、报告块、摘要）——document prompt。"""
        if not texts:
            return []
        return self._run([str(text or "") for text in texts], "document")

    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        """查询侧文本——query prompt；与文档侧不对称是模型训练方式决定的。"""
        if not texts:
            return []
        return self._run([str(text or "") for text in texts], "query")

    def embed_images(self, paths: list[Path]) -> list[list[float]]:
        if not paths:
            return []
        out: list[list[float]] = []
        for start in range(0, len(paths), EG2_IMAGE_BATCH):
            chunk = paths[start:start + EG2_IMAGE_BATCH]
            out.extend(self._run(
                [{"image": str(path)} for path in chunk], "media", batch_size=len(chunk)
            ))
        return out

    def embed_image_bytes(self, data: bytes) -> list[float]:
        from io import BytesIO

        from PIL import Image, ImageOps

        with Image.open(BytesIO(data)) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
        return self._run([{"image": image}], "media")[0]


def _resolve_device(torch, requested: str) -> str:
    want = str(requested or "auto").strip().lower()
    if want and want != "auto":
        return want
    if getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
        return "mps"
    if torch.cuda.is_available():
        return "cuda"
    return "cpu"


@lru_cache(maxsize=4)
def _cached_embedder(backend: str, model_dir: str, device: str = "auto",
                     dtype: str = "float32", truncate_dim: int = DIMENSION) -> Embedder:
    if backend == "siglip2":
        return Siglip2OnnxEmbedder(model_dir)
    if backend == "embeddinggemma2":
        return EmbeddingGemma2Embedder(
            model_dir, device=device, dtype=dtype, truncate_dim=truncate_dim
        )
    if backend == "auto" and not model_dir:
        return StubEmbedder(reason="retrieval_model_missing")
    raise EmbedderUnavailable(f"unknown_embedder_backend:{backend}")


def get_embedder(settings=None) -> Embedder:
    """按配置返回编码器。

    - `stub/hash/lexical`：显式词法降级；
    - `siglip2`：SigLIP 2 ONNX（legacy 代际，需要 `PANOPTES_RETRIEVAL_MODEL_DIR`）；
    - `embeddinggemma2`（别名 `embeddinggemma`/`gemma2`/`eg2`）：EmbeddingGemma 2，
      走 PyTorch/sentence-transformers，权重目录可在外部盘；
    - `auto`（默认）：配置了模型目录就用 SigLIP 2，否则如实降级到 stub。
      换型必须显式指定，`auto` 不做模型推断——否则会在旧向量上静默换空间。
    """
    backend = str(getattr(settings, "retrieval_embedder", "auto") or "auto").lower()
    model_dir = str(getattr(settings, "retrieval_model_dir", "") or "").strip()
    device = str(getattr(settings, "retrieval_model_device", "auto") or "auto")
    dtype = str(getattr(settings, "retrieval_model_dtype", "float32") or "float32")
    mrl_dim = int(getattr(settings, "retrieval_mrl_dim", DIMENSION) or DIMENSION)
    if backend in ("", "stub", "hash", "lexical"):
        return StubEmbedder()
    if backend == "auto":
        if not model_dir:
            return StubEmbedder(reason="retrieval_model_missing")
        return _cached_embedder("siglip2", model_dir)
    if backend == "siglip2":
        if not model_dir:
            raise EmbedderUnavailable("retrieval_model_missing")
        return _cached_embedder("siglip2", model_dir)
    if backend in ("embeddinggemma2", "embeddinggemma", "gemma2", "eg2"):
        if not model_dir:
            raise EmbedderUnavailable("retrieval_model_missing")
        return _cached_embedder("embeddinggemma2", model_dir, device, dtype, mrl_dim)
    if backend == "onnx":
        # 官方仓库只有 PyTorch 权重，没有 ONNX 导出；不假装有这条后端。
        raise EmbedderUnavailable("retrieval_onnx_backend_not_implemented")
    raise EmbedderUnavailable(f"unknown_embedder_backend:{backend}")


def is_semantic(embedder: Embedder | None) -> bool:
    return bool(getattr(embedder, "semantic", False))


def supports_images(embedder: Embedder | None) -> bool:
    return callable(getattr(embedder, "embed_images", None))


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 0 or nb <= 0:
        return 0.0
    return max(-1.0, min(1.0, dot / (na * nb)))
