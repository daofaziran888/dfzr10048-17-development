"""外部时码导入路由：语音分段页导入预览/确认/原点更正，字幕对齐页领取/请求对齐。"""
from __future__ import annotations

from fastapi import APIRouter, Query

from app.schemas import (
    AlignmentRequestPayload,
    OriginCorrectionPayload,
    TimecodeImportPayload,
)
from app.services.timecode_import import TimecodeImportService

router = APIRouter(prefix="/api/timecode-import", tags=["外部时码导入"])

service = TimecodeImportService()


@router.post("/preview")
def preview_import(payload: TimecodeImportPayload) -> dict:
    """导入预览：换算节目时码并逐行给出有效性与超界原因，不落库。"""
    return service.preview_import(payload.model_dump())


@router.post("/confirm")
def confirm_import(payload: TimecodeImportPayload) -> dict:
    """确认导入：有效分段登记供应批次并回写语音分段表，重报同供应商同段不新增。"""
    return service.confirm_import(payload.model_dump())


@router.post("/correct-origin")
def correct_origin(payload: OriginCorrectionPayload) -> dict:
    """供片方更正批次原点：按新原点重算，返回首段是否需要重审。"""
    return service.correct_origin(payload.model_dump())


@router.get("/claim")
def claim_segments(supplier: str | None = Query(default=None)) -> dict:
    """字幕对齐领取输入：只返回已确认且节目区间有效的分段。"""
    return service.claim_segments(supplier)


@router.post("/alignment-requests")
def request_alignment(payload: AlignmentRequestPayload) -> dict:
    """提交新的对齐请求：回带本次采用批次及首段是否需要重审。"""
    return service.request_alignment(payload.model_dump())


@router.get("/batches")
def list_batches() -> dict:
    """查看全部供应批次与确认键，供页面追溯。"""
    return service.batches()
