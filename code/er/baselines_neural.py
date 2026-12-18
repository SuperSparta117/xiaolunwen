"""神经基线：BGE-M3 稠密检索。

只使用名称/地址/区县/街道/类型字段，不使用 POI 外部资产。
名称被遮蔽时名称字段置空；BGE-M3 不训练、只对遮蔽文本重新编码。
针对 8GB 共享显存做了内存优化：fp16 推理。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping

import numpy as np

from .normalize import normalize_address, normalize_name, street_key

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

_BGE_CACHE: dict[str, object] = {}
MODEL_ROOT = Path(".audit_work/models")


def _local_or_default(name: str, default: str) -> str:
    candidate = MODEL_ROOT / name
    return str(candidate) if candidate.exists() else default


def _device() -> str:
    import torch

    return "cuda" if torch.cuda.is_available() else "cpu"


def _fields(record: Mapping[str, object], masked: bool) -> list[tuple[str, str]]:
    values = [
        ("name", "" if masked else normalize_name(record.get("name"))),
        ("address", normalize_address(record.get("address"))),
        ("area", normalize_name(record.get("area"))),
        ("street", street_key(record.get("street"))),
        ("type", normalize_name(record.get("type"))),
    ]
    return [(key, value) for key, value in values if value]


def serialize_bge(record: Mapping[str, object], masked: bool) -> str:
    fields = _fields(record, masked)
    return "；".join(f"{key}：{value}" for key, value in fields) if fields else "[EMPTY]"


class BgeM3Scorer:
    name = "BGE-M3 dense bi-encoder"
    use_external_geo = False

    def __init__(self, model_name: str | None = None, batch_size: int = 16) -> None:
        self.model_name = model_name or _local_or_default("bge-m3", "BAAI/bge-m3")
        self.batch_size = batch_size
        self.candidate_vectors: np.ndarray | None = None

    def _load(self):
        import torch
        from transformers import AutoModel, AutoTokenizer

        if self.model_name not in _BGE_CACHE:
            tokenizer = AutoTokenizer.from_pretrained(self.model_name)
            model = AutoModel.from_pretrained(self.model_name)
            model.eval()
            model.to(_device())
            if _device() == "cuda":
                model.half()
            _BGE_CACHE[self.model_name] = (tokenizer, model)
        return _BGE_CACHE[self.model_name]

    def _encode(self, texts: list[str]) -> np.ndarray:
        import torch

        tokenizer, model = self._load()
        device = _device()
        vectors = []
        with torch.no_grad():
            for start in range(0, len(texts), self.batch_size):
                batch = texts[start:start + self.batch_size]
                inputs = tokenizer(batch, padding=True, truncation=True, max_length=256, return_tensors="pt")
                inputs = {key: value.to(device) for key, value in inputs.items()}
                output = model(**inputs).last_hidden_state[:, 0]
                output = torch.nn.functional.normalize(output.float(), p=2, dim=1)
                vectors.append(output.cpu().numpy())
        return np.vstack(vectors) if vectors else np.zeros((0, 1), dtype=np.float32)

    def fit(self, pairs, queries, candidates, *, masked_queries, masked_candidates) -> None:
        texts = [serialize_bge(candidate, masked_candidates[index]) for index, candidate in enumerate(candidates)]
        self.candidate_vectors = self._encode(texts)

    def score_query(self, query, candidates, masked_query: bool, masked_candidates: list[bool], indices: list[int] | None = None) -> np.ndarray:
        query_vector = self._encode([serialize_bge(query, masked_query)])[0]
        vectors = self.candidate_vectors if indices is None else self.candidate_vectors[list(indices)]
        return (vectors @ query_vector).astype(np.float64)
