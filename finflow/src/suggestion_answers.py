"""Read and publish precomputed suggestion answers for one snapshot."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from . import llm, news_retriever, news_snapshot
from .suggestions import SUGGESTIONS, Suggestion

CACHE_SCHEMA_VERSION = 1
BUNDLED_FILENAME = "suggestion_answers.json"
DEFAULT_PATH = news_snapshot.PROJECT_ROOT / "data" / BUNDLED_FILENAME
PIPELINE_SOURCE_FILES: tuple[str, ...] = (
    "src/llm.py",
    "src/news_retriever.py",
    "src/news_source_tiers.json",
    "src/prompt.py",
    "src/query_analyzer.py",
    "src/rag.py",
    "src/reranker.py",
    "src/retriever.py",
    "src/stock_entities.py",
)


@dataclass(frozen=True)
class SavedAnswer:
    result: dict[str, Any]
    generated_at: datetime
    snapshot_updated_at: datetime


def cache_path() -> Path:
    configured = os.getenv("FINFLOW_SUGGESTION_CACHE_PATH", "").strip()
    return Path(configured).expanduser() if configured else DEFAULT_PATH


def bundled_cache_path(chroma_path: Path | None = None) -> Path:
    """스냅샷(chroma/) 내부에 함께 묶이는 예시 답변 캐시 파일 경로."""
    base = chroma_path if chroma_path is not None else news_snapshot.active_chroma_path()
    return base / BUNDLED_FILENAME


def chroma_content_digest(chroma_path: Path) -> str | None:
    """ChromaDB SQLite의 논리 상태(컬렉션·메타데이터·세그먼트별 건수/ID 범위) 해시.

    스냅샷 압축·해제 후에도 파일시스템 mtime/inode와 무관하게 같은 값을 유지하며,
    컬렉션 교체나 기사·용어 변경 시 즉시 바뀐다. 읽기 전용으로 열어 DB를 수정하지 않는다.
    """
    database = chroma_path / news_snapshot.CHROMA_DB_FILENAME
    if not database.exists():
        return None
    try:
        connection = sqlite3.connect(f"file:{database.resolve()}?mode=ro", uri=True)
        try:
            collections = connection.execute(
                "SELECT id, name FROM collections ORDER BY name, id"
            ).fetchall()
            metadata = connection.execute(
                "SELECT collection_id, key, str_value, int_value, float_value, bool_value "
                "FROM collection_metadata ORDER BY collection_id, key"
            ).fetchall()
            segments = connection.execute(
                "SELECT segment_id, COUNT(*), MIN(embedding_id), MAX(embedding_id) "
                "FROM embeddings GROUP BY segment_id ORDER BY segment_id"
            ).fetchall()
        finally:
            connection.close()
    except (sqlite3.Error, OSError):
        return None
    payload = json.dumps(
        {"collections": collections, "metadata": metadata, "segments": segments},
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def bundle_generation(chroma_path: Path) -> str | None:
    """스냅샷 내부에 함께 묶는 캐시의 세대 식별자를 반환한다."""
    digest = chroma_content_digest(chroma_path)
    return f"bundle:{digest}" if digest else None


def snapshot_generation(status: news_snapshot.NewsSnapshotStatus) -> str | None:
    if not status.data_ready or not status.generation:
        return None
    if status.source != "local":
        return status.generation

    # 로컬 모드의 "local"은 세대가 아니다. DB 교체와 변경을 캐시 키에 반영한다.
    database = news_snapshot.LOCAL_CHROMA_PATH / news_snapshot.CHROMA_DB_FILENAME
    try:
        current = database.stat()
        try:
            wal = database.with_name(f"{database.name}-wal").stat()
        except FileNotFoundError:
            wal_version = ""
        else:
            wal_version = f":{wal.st_ino}:{wal.st_size}:{wal.st_mtime_ns}"
    except OSError:
        return None
    return f"local:{current.st_dev}:{current.st_ino}:{current.st_size}:{current.st_mtime_ns}{wal_version}"


def suggestion_list_hash(suggestions: Sequence[Suggestion]) -> str:
    # 문구만 편집할 때는 ID를 유지하고 질문의 의미가 바뀌면 새 ID를 부여한다.
    ids = json.dumps(sorted(suggestion.question_id for suggestion in suggestions))
    return hashlib.sha256(ids.encode("utf-8")).hexdigest()


@lru_cache(maxsize=1)
def _pipeline_code_digest() -> str:
    digest = hashlib.sha256()
    for relative_path in PIPELINE_SOURCE_FILES:
        file_path = news_snapshot.PROJECT_ROOT / relative_path
        digest.update(relative_path.encode("utf-8"))
        digest.update(b"\0")
        digest.update(file_path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def pipeline_version() -> str:
    """검색·프롬프트·리랭킹 코드와 모델 설정을 묶은 버전 해시.

    스냅샷이 같더라도 프롬프트·검색 로직·모델 설정이 바뀌면 이전 캐시를 쓰지 않는다.
    """
    payload = json.dumps(
        {
            "code_digest": _pipeline_code_digest(),
            "model_name": llm.get_model_name(),
            "api_version": llm.get_api_version(),
            "news_retention_days": news_retriever.get_news_retention_days(),
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def valid_result(result: Any) -> bool:
    if not isinstance(result, dict):
        return False
    answer = result.get("answer")
    return isinstance(answer, str) and bool(answer.strip()) and all(
        isinstance(result.get(key), list) and all(isinstance(item, dict) for item in result[key])
        for key in ("sources", "news_sources")
    )


def _read_saved_answer(
    candidate: Path,
    question_id: str,
    allowed_generations: set[str],
    expected_list_hash: str,
    expected_pipeline_version: str,
) -> SavedAnswer | None:
    try:
        cache = json.loads(candidate.read_text(encoding="utf-8"))
        if (
            cache["schema_version"] != CACHE_SCHEMA_VERSION
            or cache["snapshot_generation"] not in allowed_generations
            or cache["suggestion_list_hash"] != expected_list_hash
            or cache["pipeline_version"] != expected_pipeline_version
        ):
            return None
        entry = cache["answers"][question_id]
        if not valid_result(entry["result"]):
            return None
        generated = datetime.fromisoformat(entry["generated_at"])
        updated = datetime.fromisoformat(cache["snapshot_updated_at"])
        if generated.utcoffset() is None or updated.utcoffset() is None:
            return None
        return SavedAnswer(entry["result"], generated, updated)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def lookup_answer(
    question_id: str,
    generation: str | None,
    *,
    path: Path | None = None,
    chroma_path: Path | None = None,
) -> SavedAnswer | None:
    """누락되거나 현재 세대와 다르거나 읽을 수 없는 답변은 캐시 미스로 처리한다."""
    if not generation:
        return None

    expected_list_hash = suggestion_list_hash(SUGGESTIONS)
    expected_pipeline_version = pipeline_version()

    if path is not None:
        return _read_saved_answer(
            path, question_id, {generation}, expected_list_hash, expected_pipeline_version
        )

    configured = os.getenv("FINFLOW_SUGGESTION_CACHE_PATH", "").strip()
    if configured:
        return _read_saved_answer(
            Path(configured).expanduser(),
            question_id,
            {generation},
            expected_list_hash,
            expected_pipeline_version,
        )

    active_chroma = chroma_path if chroma_path is not None else news_snapshot.active_chroma_path()
    bundled_path = bundled_cache_path(active_chroma)
    bundled_gen = bundle_generation(active_chroma)
    if bundled_gen is not None:
        saved = _read_saved_answer(
            bundled_path,
            question_id,
            {bundled_gen, generation},
            expected_list_hash,
            expected_pipeline_version,
        )
        if saved is not None:
            return saved

    return _read_saved_answer(
        DEFAULT_PATH, question_id, {generation}, expected_list_hash, expected_pipeline_version
    )


def write_cache(path: Path, payload: dict[str, Any]) -> None:
    """독자가 이전 파일이나 완성된 새 파일만 볼 수 있도록 교체한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temporary_path = Path(stream.name)
            json.dump(payload, stream, ensure_ascii=False, allow_nan=False)
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
