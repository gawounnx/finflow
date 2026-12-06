"""정적 임베딩 비교 테스트의 기준값을 sentence-transformers로 다시 만든다.

sentence-transformers는 이 스크립트와 비교 테스트에서만 쓴다.

    pip install -r requirements-embedding-reference.txt
    python tests/fixtures/static_embedding/build_reference.py

reference.json의 문장 목록은 그대로 두고, 그 문장들의 임베딩(reference_embeddings.npy)과
계산 환경 기록(computed_with)만 다시 쓴다. 모델 revision은 reference.json에 고정된 값을 쓴다.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

FIXTURE = Path(__file__).resolve().parent


def main() -> None:
    import sentence_transformers
    from sentence_transformers import SentenceTransformer

    reference_path = FIXTURE / "reference.json"
    reference = json.loads(reference_path.read_text(encoding="utf-8"))

    model = SentenceTransformer(
        reference["model"], revision=reference["model_revision"], device="cpu"
    )
    embeddings = model.encode(
        reference["sentences"], convert_to_numpy=True, normalize_embeddings=True
    ).astype(np.float32)

    np.save(FIXTURE / "reference_embeddings.npy", embeddings)
    reference["computed_with"] = (
        f"sentence-transformers {sentence_transformers.__version__}, normalize_embeddings=True"
    )
    reference_path.write_text(
        json.dumps(reference, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(f"기준값 {embeddings.shape[0]}개 문장, {embeddings.shape[1]}차원 저장")


if __name__ == "__main__":
    main()
