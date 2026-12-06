"""PyTorch 없이 계산한 정적 임베딩이 sentence-transformers 결과와 같은지 확인한다.

기준값(tests/fixtures/static_embedding)은 sentence-transformers로 미리 계산해 저장했다
(build_reference.py). 질문·검색어 184개와 금융용어 문서 20개다.
모델 파일이 로컬 Hugging Face 캐시에 없으면 비교 테스트는 건너뛴다.
sentence-transformers가 설치된 환경(requirements-embedding-reference.txt)에서는
저장된 기준값이 아니라 그 자리에서 계산한 값과도 비교한다.

CI는 건너뛰면 "통과"로 보이는 것을 막기 위해 다음 환경 변수를 켠다.
- FINFLOW_REQUIRE_EMBEDDING_MODEL=1: 모델이 없으면 건너뛰지 않고 실패한다.
- FINFLOW_REQUIRE_SENTENCE_TRANSFORMERS=1: sentence-transformers가 없으면 실패한다.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from src import static_embedding

PROJECT = Path(__file__).resolve().parents[1]
FIXTURE = PROJECT / "tests" / "fixtures" / "static_embedding"
REFERENCE = json.loads((FIXTURE / "reference.json").read_text(encoding="utf-8"))


def required(name: str) -> bool:
    return os.environ.get(name, "").strip() == "1"


def skip_or_fail(reason: str, required_by: str) -> None:
    """평소에는 건너뛰지만, CI처럼 필수로 지정하면 실패로 처리한다."""
    if required(required_by):
        pytest.fail(f"{reason} ({required_by}=1이라 건너뛰지 않고 실패로 처리합니다.)")
    pytest.skip(reason)


@pytest.fixture(scope="module")
def model_dir() -> Path:
    from huggingface_hub import snapshot_download

    try:
        path = Path(snapshot_download(
            repo_id=REFERENCE["model"],
            revision=REFERENCE["model_revision"],
            allow_patterns=list(static_embedding.MODEL_FILES),
            local_files_only=True,
        ))
    except Exception:
        skip_or_fail(
            "임베딩 모델이 로컬 캐시에 없어 기준값 비교를 건너뜁니다.",
            "FINFLOW_REQUIRE_EMBEDDING_MODEL",
        )
    return path


def test_matches_sentence_transformers_reference(model_dir):
    model = static_embedding.StaticEmbeddingModel(model_dir)
    expected = np.load(FIXTURE / "reference_embeddings.npy")

    actual = model.encode(REFERENCE["sentences"], normalize_embeddings=True)

    assert actual.shape == expected.shape == (len(REFERENCE["sentences"]), 128)
    assert float(np.abs(actual - expected).max()) < 1e-6
    # 검색은 코사인 유사도 순위로 하므로, 문장마다 가장 가까운 기준 벡터가 자기 자신인지도 본다.
    nearest = (actual @ expected.T).argmax(axis=1)
    distinct = [i for i, row in enumerate(expected) if np.linalg.norm(row) > 0]
    duplicates = {i for i in distinct for j in distinct if i != j and np.allclose(expected[i], expected[j])}
    assert all(nearest[i] == i for i in distinct if i not in duplicates)


def test_matches_sentence_transformers_live(model_dir):
    try:
        import sentence_transformers
    except ImportError:
        skip_or_fail(
            "sentence-transformers가 없어 실시간 비교를 건너뜁니다.",
            "FINFLOW_REQUIRE_SENTENCE_TRANSFORMERS",
        )
    reference_model = sentence_transformers.SentenceTransformer(str(model_dir), device="cpu")
    model = static_embedding.StaticEmbeddingModel(model_dir)

    expected = reference_model.encode(
        REFERENCE["sentences"], convert_to_numpy=True, normalize_embeddings=True
    )
    actual = model.encode(REFERENCE["sentences"], normalize_embeddings=True)

    assert float(np.abs(actual - expected).max()) < 1e-6


def test_empty_sentence_gives_zero_vector_without_nan(model_dir):
    model = static_embedding.StaticEmbeddingModel(model_dir)

    vectors = model.encode(["", "기준금리"])

    assert not np.isnan(vectors).any()
    assert float(np.linalg.norm(vectors[0])) == 0.0
    assert abs(float(np.linalg.norm(vectors[1])) - 1.0) < 1e-6


def test_rejects_non_static_model(tmp_path):
    (tmp_path / "modules.json").write_text(json.dumps([
        {"idx": 0, "type": "sentence_transformers.models.Transformer"},
        {"idx": 1, "type": "sentence_transformers.models.Pooling"},
    ]), encoding="utf-8")

    with pytest.raises(static_embedding.UnsupportedEmbeddingModel):
        static_embedding.StaticEmbeddingModel(tmp_path)


def test_app_search_path_does_not_import_pytorch():
    """앱 검색 경로를 불러와도 PyTorch·sentence-transformers가 로드되지 않는다."""
    code = (
        "import sys; import src.rag, src.news_snapshot, src.retriever, src.news_retriever; "
        "print(sorted(m for m in ('torch', 'sentence_transformers', 'transformers') if m in sys.modules))"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code], cwd=PROJECT, capture_output=True, text=True, check=True,
    )

    assert completed.stdout.strip().splitlines()[-1] == "[]"


@pytest.mark.parametrize(
    "script",
    ["scripts/embeddings/create_news_embeddings.py", "scripts/terms/embed_terms.py"],
)
def test_embedding_scripts_do_not_import_pytorch(script):
    """뉴스 Job·금융용어 파이프라인의 임베딩 스크립트도 같은 계산을 쓰고 PyTorch를 불러오지 않는다."""
    code = (
        "import importlib.util, sys; "
        f"spec = importlib.util.spec_from_file_location('target', {script!r}); "
        "module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); "
        "assert module.StaticEmbeddingModel is sys.modules['src.static_embedding'].StaticEmbeddingModel; "
        "print(sorted(m for m in ('torch', 'sentence_transformers', 'transformers') if m in sys.modules))"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=PROJECT,
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONPATH": str(PROJECT / "scripts" / "terms")},
    )

    assert completed.stdout.strip().splitlines()[-1] == "[]"


def test_reference_uses_pinned_model_revision():
    """앱이 내려받는 모델 revision과 기준값을 계산한 revision이 같다."""
    assert static_embedding.PINNED_REVISIONS[REFERENCE["model"]] == REFERENCE["model_revision"]


def test_app_image_bakes_model_and_runs_offline():
    """앱 이미지는 모델을 빌드 때 받아 두고, 실행 중에는 Hugging Face에 접속하지 않는다."""
    dockerfile = (PROJECT / "Dockerfile.app").read_text(encoding="utf-8")

    download = dockerfile.index("download_model(")
    offline = dockerfile.index("ENV HF_HUB_OFFLINE=1")
    command = dockerfile.index("CMD [")
    assert download < offline < command


def test_required_model_fails_instead_of_skipping(monkeypatch):
    """필수로 지정하면 skip이 아니라 실패가 난다(CI에서 '통과'로 보이지 않게)."""
    monkeypatch.setenv("FINFLOW_REQUIRE_EMBEDDING_MODEL", "1")
    with pytest.raises(pytest.fail.Exception):
        skip_or_fail("모델 없음", "FINFLOW_REQUIRE_EMBEDDING_MODEL")

    monkeypatch.delenv("FINFLOW_REQUIRE_EMBEDDING_MODEL")
    with pytest.raises(pytest.skip.Exception):
        skip_or_fail("모델 없음", "FINFLOW_REQUIRE_EMBEDDING_MODEL")
