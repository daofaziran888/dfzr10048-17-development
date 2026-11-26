"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class TimecodeImportPayload(BaseModel):
    """外部时码导入：支持结构化 records 或直接粘贴 CSV 文本。"""

    source_ref: str = ""
    supplier: str
    fps: int = 25
    origin_seconds: float = 0
    records: list[dict[str, Any]] = Field(default_factory=list)
    raw_csv: str = ""


class OriginCorrectionPayload(BaseModel):
    supplier: str
    source_ref: str = ""
    new_origin_seconds: float


class AlignmentRequestPayload(BaseModel):
    supplier: str
    segment_code: str
