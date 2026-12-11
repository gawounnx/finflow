"""FinFlow 뉴스 클라우드 파이프라인을 순서대로 실행한다."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BUNDLED_SUGGESTION_CACHE = PROJECT_ROOT / "data" / "chroma" / "suggestion_answers.json"

PIPELINE_SCRIPTS = [
    PROJECT_ROOT
    / "scripts"
    / "vectorstores"
    / "download_chroma_snapshot.py",
    PROJECT_ROOT
    / "scripts"
    / "collectors"
    / "collect_naver_news.py",
    PROJECT_ROOT
    / "scripts"
    / "loaders"
    / "upload_news_to_gcs.py",
    PROJECT_ROOT
    / "scripts"
    / "loaders"
    / "load_news_to_bigquery.py",
    PROJECT_ROOT
    / "scripts"
    / "processors"
    / "chunk_financial_news.py",
    PROJECT_ROOT
    / "scripts"
    / "embeddings"
    / "create_news_embeddings.py",
    PROJECT_ROOT
    / "scripts"
    / "vectorstores"
    / "load_news_to_chromadb.py",
    PROJECT_ROOT
    / "scripts"
    / "vectorstores"
    / "upload_chroma_snapshot.py",
    # 업로드 뒤 점검만 한다. 첫 화면 뉴스 예시의 근거 기사가 기준보다 적으면 WARNING 로그.
    PROJECT_ROOT
    / "scripts"
    / "checks"
    / "check_suggestion_evidence.py",
]

UPLOAD_SCRIPT = PROJECT_ROOT / "scripts" / "vectorstores" / "upload_chroma_snapshot.py"


def run_script(script_path: Path) -> None:
    """하나의 파이프라인 스크립트를 실행한다."""
    if not script_path.exists():
        raise FileNotFoundError(
            f"스크립트를 찾을 수 없습니다: {script_path}"
        )

    print(f"\n[실행 시작] {script_path.name}")

    subprocess.run(
        [sys.executable, str(script_path)],
        cwd=PROJECT_ROOT,
        check=True,
    )

    print(f"[실행 완료] {script_path.name}")


def run_precompute_suggestions() -> bool:
    """스냅샷 업로드 직전에 예시 답변을 미리 만들어 스냅샷 폴더에 묶는다.

    예시 답변 생성이 실패해도 뉴스 반영이 우선이므로 WARNING만 남기고 계속 진행한다.
    실패 시 오래된 캐시 파일이 새 스냅샷에 섞이지 않도록 제거한다.
    """
    print("\n[실행 시작] precompute_suggestions --bundle")
    try:
        subprocess.run(
            [sys.executable, "-m", "scripts.rag.precompute_suggestions", "--bundle"],
            cwd=PROJECT_ROOT,
            check=True,
        )
    except Exception as error:
        BUNDLED_SUGGESTION_CACHE.unlink(missing_ok=True)
        print(
            json.dumps(
                {
                    "severity": "WARNING",
                    "message": (
                        "[예시 답변 사전 생성] 실패하여 캐시 없이 스냅샷을 업로드합니다: "
                        f"{type(error).__name__}: {error}"
                    ),
                    "step": "precompute_suggestions",
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        return False

    print("[실행 완료] precompute_suggestions --bundle")
    return True


def main() -> None:
    """뉴스 수집부터 클라우드 적재까지 실행한다."""
    for script_path in PIPELINE_SCRIPTS:
        if script_path == UPLOAD_SCRIPT:
            run_precompute_suggestions()
        run_script(script_path)

    print("\n[FinFlow 뉴스 파이프라인 전체 완료]")


if __name__ == "__main__":
    main()