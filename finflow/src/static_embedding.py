"""정적 임베딩 모델을 PyTorch 없이 계산한다.

검색에 쓰는 kekeappa/kor-static-embedding-128은 sentence-transformers의
StaticEmbedding 모듈 하나로 된 모델이다. 문장을 토큰으로 나눈 뒤(특수 토큰 없음)
토큰 임베딩을 평균하는 것이 전부라, tokenizers와 numpy만으로 같은 값을 만들 수 있다.
이렇게 하면 앱이 처음 화면을 그릴 때 PyTorch·sentence-transformers를 불러오지 않는다.

문서 임베딩을 만드는 스크립트(scripts/embeddings, scripts/terms)는 지금처럼
sentence-transformers를 쓴다. 두 계산이 같다는 것은 tests/test_static_embedding.py가
저장된 기준값(sentence-transformers 결과)과 비교해 확인한다.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path

import numpy as np

STATIC_EMBEDDING_MODULE = (
    "sentence_transformers.sentence_transformer.modules.static_embedding.StaticEmbedding"
)
MODEL_FILES = ("modules.json", "tokenizer.json", "model.safetensors")
# 모델 저장소가 바뀌어도 같은 벡터를 만들도록 revision을 고정한다.
# tests/fixtures/static_embedding/reference.json의 기준값도 이 revision으로 계산했다.
PINNED_REVISIONS = {
    "kekeappa/kor-static-embedding-128": "8e3db42ad24d54cb4125558033fd89be2b8cd232",
}
WEIGHT_KEY = "embedding.weight"


class UnsupportedEmbeddingModel(ValueError):
    """StaticEmbedding 하나로 된 모델이 아니라 이 방식으로 계산할 수 없다."""


class StaticEmbeddingModel:
    """토큰 임베딩 평균으로 문장 임베딩을 만든다."""

    def __init__(self, model_dir: Path) -> None:
        from safetensors.numpy import load_file
        from tokenizers import Tokenizer

        modules = json.loads((model_dir / "modules.json").read_text(encoding="utf-8"))
        module_types = [module.get("type", "") for module in modules]
        # 모델이 트랜스포머 계열로 바뀌면 같은 값을 만들 수 없으므로 바로 멈춘다.
        if not (
            len(module_types) == 1
            and module_types[0].endswith("StaticEmbedding")
        ):
            raise UnsupportedEmbeddingModel(
                f"StaticEmbedding 하나로 된 모델만 지원합니다: {module_types}"
            )

        weights = load_file(str(model_dir / "model.safetensors"))
        if WEIGHT_KEY not in weights:
            raise UnsupportedEmbeddingModel(
                f"임베딩 가중치({WEIGHT_KEY})가 없습니다: {list(weights)}"
            )

        self.weights = weights[WEIGHT_KEY]
        self.tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tokenizer.no_padding()

    @property
    def dimension(self) -> int:
        return int(self.weights.shape[1])

    def encode(
        self,
        sentences: Sequence[str],
        *,
        normalize_embeddings: bool = True,
        **_: object,
    ) -> np.ndarray:
        """문장마다 임베딩을 만든다.

        sentence-transformers의 encode와 같은 형태(행 = 문장)의 numpy 배열을 돌려준다.
        batch_size, show_progress_bar, convert_to_numpy 같은 인자는 받아서 무시한다.
        """
        encodings = self.tokenizer.encode_batch(list(sentences), add_special_tokens=False)
        rows = []
        for encoding in encodings:
            if encoding.ids:
                row = self.weights[encoding.ids].mean(axis=0)
            else:
                row = np.zeros(self.dimension, dtype=self.weights.dtype)
            if normalize_embeddings:
                # sentence-transformers의 normalize와 같은 방식(0으로 나누지 않음).
                row = row / max(float(np.linalg.norm(row)), 1e-12)
            rows.append(row)
        return np.stack(rows) if rows else np.zeros((0, self.dimension), dtype=self.weights.dtype)


def download_model(model_name: str) -> Path:
    """Hugging Face 캐시에서 모델 파일 경로를 찾고, 없으면 내려받는다.

    앱 이미지는 빌드할 때 이 함수로 모델을 미리 받아 두고 HF_HUB_OFFLINE=1로 실행한다.
    그래서 새 인스턴스의 첫 질문도 네트워크 없이 캐시에서 바로 읽는다(Dockerfile.app).
    """
    from huggingface_hub import snapshot_download

    return Path(snapshot_download(
        repo_id=model_name,
        revision=PINNED_REVISIONS.get(model_name),
        allow_patterns=list(MODEL_FILES),
    ))


@lru_cache(maxsize=2)
def load_static_embedding(model_name: str) -> StaticEmbeddingModel:
    """모델을 한 번만 불러와 금융용어·뉴스 검색이 함께 쓴다."""
    print("[정보] 임베딩 모델을 불러오는 중입니다.")
    print(f"- 모델: {model_name}")
    return StaticEmbeddingModel(download_model(model_name))
