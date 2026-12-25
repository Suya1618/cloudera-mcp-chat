"""Every sentence this server writes for the person who asked, each under a code.

A client goes by the code and shows the text. Two places carry them:

  a result      "notices": [{"code": ..., "text": ...}], and "notice": the same texts as one string
  a refusal     the error reads `refused[code]: text`

The texts are Korean. A site rewords the sentences of the built-in policies under [messages] in the policy file:

    [messages]
    small_count.detail = "..."

The words in braces are filled in by the server: a rewording may leave one out, but cannot use one the sentence
does not have.
"""
from __future__ import annotations

import re
import string

DEFAULTS = {
    # statements this server does not run, whoever asks
    "query.single_statement": "한 번에 조회문 하나만 실행할 수 있습니다.",
    "query.read_only": "자료를 입력·수정·삭제하거나 구조를 바꾸는 요청은 실행하지 않습니다. 조회만 할 수 있습니다.",
    "query.unreadable": "조회문을 읽을 수 없습니다. 따옴표나 주석이 닫혔는지 확인해 주세요.",
    "query.timeout": "조회 시간이 제한을 넘어 중단했습니다. 조건을 좁혀 다시 요청해 주세요.",
    # what the server itself refuses, whatever the tool
    "server.rate_limited": "요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.",
    # small_count
    "small_count.below_minimum": "고객 수가 {n}명 미만으로 좁혀지는 결과는 제공할 수 없습니다.",
    "small_count.suppressed": "고객 수가 {n}명 미만으로 좁혀지는 결과는 제공할 수 없습니다. 해당하는 {rows}개 항목은 표시하지 않았습니다.",
    "small_count.detail": "이 계정은 고객 단위 상세를 조회할 수 없고, 고객 {n}명 이상이 포함된 집계 결과만 조회할 수 있습니다.",
    "small_count.unverifiable": "이 계정은 집계 결과만 조회할 수 있으며, 결과마다 해당 고객 수를 확인할 수 있어야 합니다. "
                                "요청하신 형태는 고객 수를 확인할 수 없어 조회하지 않았습니다. 집계 기준을 단순하게 바꿔 다시 요청해 주세요.",
    "small_count.difference": "앞선 조회 결과와 비교하면 고객 {n}명 미만 집단의 값을 계산할 수 있게 되어 이 조회는 제공할 수 없습니다.",
    "small_count.whole": "고객 {n}명 미만인 묶음이 있어 표시할 수 없는데, 이 조회에는 전체 합계나 비중처럼 그 값을 계산할 수 있게 하는 항목이 "
                         "함께 있어 결과를 제공할 수 없습니다. 합계와 비중 없이 묶음별 값만 다시 요청해 주세요.",
    # what small_count leaves out of a result besides rows
    "small_count.identifier_columns": "이 계정은 집계 결과만 조회할 수 있어, 고객 식별 정보가 담긴 항목({columns})은 표시하지 않았습니다.",
}
REWORDABLE = tuple(code for code in DEFAULTS if not code.startswith(("query.", "server.")))
REFUSED = re.compile(r"refused\[([a-z0-9_.]+)\]: (.+)", re.S)


def refusal(code: str, text: str) -> str:
    """How a refusal reads as an error. `REFUSED` takes it apart again."""
    return f"refused[{code}]: {text}"


def _fields(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name is not None}


class Messages:
    def __init__(self, reworded: dict | None = None):
        reworded = {} if reworded is None else reworded
        if not isinstance(reworded, dict):
            raise ValueError("must be a table of code = sentence")
        for code, text in reworded.items():
            if code not in REWORDABLE:
                raise ValueError(f"{code} is not a sentence that can be reworded (these can: {', '.join(REWORDABLE)})")
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"{code} needs a sentence")
            try:
                extra = _fields(text) - _fields(DEFAULTS[code])
            except ValueError as exc:
                raise ValueError(f"{code}: {exc}") from None
            if extra:
                raise ValueError(f"{code} has no {{{sorted(extra)[0]}}} to fill in")
        self.texts = {**DEFAULTS, **reworded}

    def text(self, code: str, **values) -> str:
        return self.texts[code].format(**values)
