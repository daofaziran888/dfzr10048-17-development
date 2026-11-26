"""外部时码导入领域服务：编排导入引擎与内存仓库，向语音分段页与字幕对齐页提供入口。

职责边界（状态流转只允许出现在服务层）：
- 语音分段页：外部时码数据源导入预览、确认入库、供应批次原点更正
- 字幕对齐页：从本批确认且节目区间有效的分段领取输入、提交新的对齐请求
- 越过片尾/负偏移出界的无效区间只保留超界原因，绝不写入字幕对齐表
- 同供应商同段重报不新增记录；另一供应商的同编号分段与既有对齐互不影响
"""
from __future__ import annotations

import csv
import io
from typing import Any

from app.pipeline.external_timecode_importer import ExternalTimecodeImporter
from app.services.base import BaseModuleService
from app.store import store


class TimecodeImportService(BaseModuleService):
    """不注册进通用资源路由的专用服务，挂载在 /api/timecode-import 下。"""

    MODULE = "timecode_import"
    ENTITY = "外部时码导入"

    def __init__(self) -> None:
        self.importer = ExternalTimecodeImporter()

    # ------------------------------------------------------------- 通用工具
    def parse_records(self, raw_text: str) -> list[dict[str, str]]:
        """解析编辑上传的 CSV 文本：表头需含 分段编号/起始时码/结束时码，偏移毫秒可选。"""
        reader = csv.DictReader(io.StringIO(raw_text.strip()))
        records: list[dict[str, str]] = []
        for row in reader:
            clean = {str(key).strip(): str(value or "").strip() for key, value in row.items() if key}
            if clean.get("分段编号"):
                records.append(clean)
        return records

    def _aligned_codes(self) -> set[str]:
        """读取字幕对齐表，已存在对齐条目的分段编号视为已对齐。"""
        return {
            str(row.get("关联分段"))
            for row in store.rows("subtitle_align")
        }

    # ------------------------------------------------------------- 预览/确认
    def preview_import(self, payload: dict[str, Any]) -> dict[str, Any]:
        records = payload.get("records") or self.parse_records(str(payload.get("raw_csv") or ""))
        return self.importer.preview(
            source_ref=str(payload.get("source_ref") or ""),
            supplier=str(payload.get("supplier") or ""),
            fps=int(payload.get("fps", 25)),
            origin_seconds=float(payload.get("origin_seconds", 0)),
            records=records,
        )

    def confirm_import(self, payload: dict[str, Any]) -> dict[str, Any]:
        records = payload.get("records") or self.parse_records(str(payload.get("raw_csv") or ""))
        result = self.importer.confirm(
            source_ref=str(payload.get("source_ref") or ""),
            supplier=str(payload.get("supplier") or ""),
            fps=int(payload.get("fps", 25)),
            origin_seconds=float(payload.get("origin_seconds", 0)),
            records=records,
        )
        # 有效分段回写语音分段表：同供应商同段已由引擎去重，这里仅补齐缺失分段，
        # 让字幕对齐页可以通过统一资源表检索到这批可用输入。
        speech_rows = store.rows("speech_segment")
        existing_codes = {str(row.get("分段编号")) for row in speech_rows}
        next_id = max((int(row.get("id", 0)) for row in speech_rows), default=0)
        for item in result["accepted"]:
            code = str(item["分段编号"])
            if code in existing_codes:
                continue
            next_id += 1
            speech_rows.append({
                "id": next_id,
                "status": "待对齐",
                "pending": True,
                "abnormal": False,
                "分段编号": code,
                "关联任务": f"IMPORT-{result['批次编号']}",
                "起始毫秒": str(item["节目起始毫秒"]),
                "结束毫秒": str(item["节目结束毫秒"]),
                "段内文本": f"外部时码导入（{result['供应商']}）",
                "段置信度": "1.0",
                "静音前毫秒": "0",
                "重叠标记": "无",
            })
            existing_codes.add(code)
        return result

    # ------------------------------------------------------------- 原点更正
    def correct_origin(self, payload: dict[str, Any]) -> dict[str, Any]:
        # 已对齐集合只取与本供应商导入分段有交集的编号，避免字幕对齐表里
        # 其他模块/其他供应商的分段干扰首段重审判定。
        imported = {
            str(item["分段编号"])
            for item in self.importer.snapshot()["confirmed"]
            if item["供应商"] == str(payload.get("supplier") or "")
        }
        aligned = self._aligned_codes() & imported
        result = self.importer.correct_origin(
            supplier=str(payload.get("supplier") or ""),
            source_ref=str(payload.get("source_ref") or ""),
            new_origin_seconds=float(payload["new_origin_seconds"]),
            aligned_segment_codes=aligned,
        )
        # 重算后的节目毫秒回写到语音段表；已对齐分段（需重审）保留既有边界，
        # 由重审结论驱动，不做静默覆盖。
        speech_rows = store.rows("speech_segment")
        for item in result["重新可用分段"]:
            code = str(item["分段编号"])
            for row in speech_rows:
                if str(row.get("分段编号")) == code:
                    row["起始毫秒"] = str(item["节目起始毫秒"])
                    row["结束毫秒"] = str(item["节目结束毫秒"])
                    break
        return result

    # ------------------------------------------------------------- 字幕对齐
    def _imported_codes(self) -> set[str]:
        """所有已确认导入的分段编号，用于把字幕对齐表过滤到本链路范围。"""
        return {
            str(item["分段编号"])
            for item in self.importer.snapshot()["confirmed"]
        }

    def claim_segments(self, supplier: str | None = None) -> dict[str, Any]:
        aligned = self._aligned_codes() & self._imported_codes()
        items = self.importer.claim_segments(
            supplier=supplier or None,
            aligned_segment_codes=aligned,
        )
        return {
            "items": items,
            "total": len(items),
            "available": sum(1 for item in items if not item["已对齐"]),
        }

    def request_alignment(self, payload: dict[str, Any]) -> dict[str, Any]:
        supplier = str(payload.get("supplier") or "")
        segment_code = str(payload.get("segment_code") or "")
        aligned = self._aligned_codes() & self._imported_codes()
        decision = self.importer.request_alignment(
            supplier=supplier,
            segment_code=segment_code,
            aligned_segment_codes=aligned,
        )
        # 仅当该分段尚无对齐条目时新增字幕对齐记录；既有对齐不受原点更正影响。
        align_rows = store.rows("subtitle_align")
        existing = next(
            (row for row in align_rows if str(row.get("关联分段")) == segment_code),
            None,
        )
        if existing is None:
            next_id = max((int(row.get("id", 0)) for row in align_rows), default=0) + 1
            line_no = max((int(row.get("字幕行号", 0)) for row in align_rows), default=0) + 1
            align_rows.append({
                "id": next_id,
                "status": "对齐中",
                "pending": True,
                "abnormal": False,
                "对齐编号": f"SALN-{next_id:04d}",
                "关联分段": segment_code,
                "字幕行号": str(line_no),
                "对齐起始毫秒": str(decision["节目起始毫秒"]),
                "对齐结束毫秒": str(decision["节目结束毫秒"]),
                "偏移毫秒": "0",
                "对齐方式": f"外部时码批次 {decision['采用批次编号']}",
                "对齐行数": "1",
            })
            decision["对齐编号"] = f"SALN-{next_id:04d}"
            decision["新建对齐条目"] = True
        else:
            decision["对齐编号"] = str(existing.get("对齐编号"))
            decision["新建对齐条目"] = False
        return decision

    def batches(self) -> dict[str, Any]:
        return self.importer.snapshot()
