"""운영자 본인의 접속을 방문 집계에서 빼기 위한 '내부 기기' 표시.

비밀 URL 파라미터(`?internal=<키>`)로 한 번 들어오면 그 브라우저에 쿠키를 남긴다.
이후에는 일반 주소로 들어와도 쿠키를 보고 내부 접속으로 판정한다. 판정 결과는
이벤트 로그의 `internal_device`로 남고, 집계 뷰는 이를 internal로 보고 뺀다.

- 키는 환경 변수 `FINFLOW_INTERNAL_KEY`로만 둔다(저장소에 올리지 않는다).
  비어 있으면 이 기능은 꺼진다(파라미터·쿠키를 모두 무시한다).
- 쿠키에는 키 자체가 아니라 키에서 만든 HMAC 값을 넣는다. 쿠키가 보여도 키를 알 수 없다.
- 키를 바꾸면 이전에 표시한 기기는 모두 풀린다. 각 기기에서 새 키로 다시 들어오면 된다.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from collections.abc import Mapping

INTERNAL_KEY_ENV = "FINFLOW_INTERNAL_KEY"
INTERNAL_QUERY_PARAM = "internal"
INTERNAL_COOKIE_NAME = "ff_internal"
# 브라우저가 허용하는 최대 쿠키 기간(400일). Safari는 스크립트로 만든 쿠키를 7일로 줄이므로,
# 내부 기기로 들어올 때마다 쿠키를 다시 써서 기간을 늘린다.
INTERNAL_COOKIE_MAX_AGE_SECONDS = 400 * 24 * 60 * 60

_COOKIE_MESSAGE = b"finflow-internal-device-v1"


def get_internal_key() -> str | None:
    key = (os.getenv(INTERNAL_KEY_ENV) or "").strip()
    return key or None


def cookie_value(key: str) -> str:
    """쿠키에 넣을 값. 키에서 만들지만 키를 되돌려 알 수는 없다."""
    return hmac.new(key.encode("utf-8"), _COOKIE_MESSAGE, hashlib.sha256).hexdigest()


def param_matches(value: str | None, key: str | None) -> bool:
    if not value or not key:
        return False
    return hmac.compare_digest(value.strip().encode("utf-8"), key.encode("utf-8"))


def cookie_matches(cookies: Mapping[str, str] | None, key: str | None) -> bool:
    if not key or not cookies:
        return False
    value = cookies.get(INTERNAL_COOKIE_NAME)
    if not value:
        return False
    return hmac.compare_digest(value.encode("utf-8"), cookie_value(key).encode("utf-8"))


def classify(
    *, param: str | None, cookies: Mapping[str, str] | None, key: str | None
) -> tuple[bool, bool]:
    """(내부 기기인가, 이번에 새로 표시했는가)를 돌려준다."""
    if param_matches(param, key):
        return True, True
    return cookie_matches(cookies, key), False


def set_cookie_script(key: str) -> str:
    """브라우저에 내부 기기 쿠키를 쓰는 스크립트. HTTPS면 Secure를 붙인다."""
    return (
        "<script>(() => {"
        f'const secure = location.protocol === "https:" ? "; Secure" : "";'
        f'document.cookie = "{INTERNAL_COOKIE_NAME}={cookie_value(key)}; '
        f'Max-Age={INTERNAL_COOKIE_MAX_AGE_SECONDS}; Path=/; SameSite=Lax" + secure;'
        "})();</script>"
    )
