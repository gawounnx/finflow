"""한글(HWP 5.x) 파일의 본문 문단 텍스트를 읽는다.

한국은행 결정문 보도자료(국문보도자료 HWP)에서 문단 단위 텍스트를 얻는 데 쓴다.
PDF는 줄바꿈 자리에 공백이 생겨 단어가 끊기지만(예: "가 계부채"), HWP는 문단이 그대로 나온다.

HWP 5.x는 OLE 복합 문서다. 본문은 BodyText/SectionN 스트림에 레코드로 들어 있고,
문서 설정에 따라 raw deflate로 압축돼 있다. 문단 글자는 HWPTAG_PARA_TEXT(67) 레코드에 UTF-16LE로 있다.
HWP 3.0(2000~2003년 결정문)은 형식이 달라 읽지 못한다(#109).
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import olefile

HWPTAG_PARA_TEXT = 67
# 제어 문자 중 글자 1칸짜리. 나머지 제어 문자(inline/extended)는 8칸(16바이트)을 차지한다.
CHAR_CONTROLS = {0, 10, 13, 24, 25, 26, 27, 28, 29, 30, 31}
# 묶음 빈칸(30)·고정폭 빈칸(31)은 공백, 하이픈(24)은 '-'로 바꾼다.
CONTROL_REPLACEMENTS = {24: "-", 30: " ", 31: " "}


class UnsupportedHwpError(ValueError):
    """HWP 5.x 형식이 아니다(예: HWP 3.0)."""


def _records(data: bytes):
    i = 0
    while i + 4 <= len(data):
        header = struct.unpack("<I", data[i:i + 4])[0]
        i += 4
        tag, size = header & 0x3FF, (header >> 20) & 0xFFF
        if size == 0xFFF:
            size = struct.unpack("<I", data[i:i + 4])[0]
            i += 4
        yield tag, data[i:i + size]
        i += size


def _para_text(record: bytes) -> str:
    """UTF-16LE 코드 단위를 모아 한 번에 디코딩한다(BMP 밖 글자의 대리 쌍을 살리려고)."""
    units: list[int] = []
    pieces: list[str] = []

    def flush() -> None:
        if units:
            pieces.append(struct.pack(f"<{len(units)}H", *units).decode("utf-16-le", errors="replace"))
            units.clear()

    j = 0
    while j + 1 < len(record):
        code = struct.unpack("<H", record[j:j + 2])[0]
        if code < 32:
            flush()
            if code in CHAR_CONTROLS:
                pieces.append(CONTROL_REPLACEMENTS.get(code, ""))
                j += 2
            else:
                j += 16
            continue
        units.append(code)
        j += 2
    flush()
    return "".join(pieces)


def paragraphs(path: Path) -> list[str]:
    """본문 문단을 순서대로. 빈 문단은 뺀다."""
    if not olefile.isOleFile(str(path)):
        raise UnsupportedHwpError(f"HWP 5.x(OLE) 파일이 아닙니다: {path}")
    with olefile.OleFileIO(str(path)) as ole:
        flags = struct.unpack("<I", ole.openstream("FileHeader").read()[36:40])[0]
        compressed = bool(flags & 1)
        sections = sorted(
            (entry for entry in ole.listdir() if entry[0] == "BodyText"),
            key=lambda entry: int(entry[1].removeprefix("Section")),
        )
        out: list[str] = []
        for section in sections:
            data = ole.openstream(section).read()
            if compressed:
                data = zlib.decompress(data, -15)
            for tag, record in _records(data):
                if tag == HWPTAG_PARA_TEXT:
                    text = " ".join(_para_text(record).split())
                    if text:
                        out.append(text)
    return out
