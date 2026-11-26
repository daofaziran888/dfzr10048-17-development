"""外部时码导入引擎：读取外部时码数据源与供应批次原点，把供应商时码换算成节目时码。

核心行为：
- 按批次帧率（如 25fps）把供应商时码帧换算成节目毫秒/秒，节目原点（如第 10 秒）
  作为换算基准：节目毫秒 = 原点毫秒 + 供应商帧毫秒 + 供应商偏移
- 导入只做预览时不落库；确认后同供应商同段不重复登记
- 负偏移换算后仍须落在节目内；越过片尾的区间标记超界原因，绝不交给字幕对齐
- 供片方更正批次原点后，新换算结果重新生效；已经发生的对齐保留，
  受影响首段返回是否需要重审的结论
- 字幕对齐只能从本批确认过、且节目区间有效的分段领取输入
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# 片尾保护边界：换算结束毫秒不允许超过该值（单位毫秒，示例节目 12 秒）。
DEFAULT_PROGRAM_DURATION_MS = 12_000


def parse_timecode(value: str, fps: int) -> int:
    """把 ``HH:MM:SS:FF`` / ``MM:SS:FF`` / 纯帧数形式的供应商时码解析为帧号。"""
    text = str(value or "").strip()
    if not text:
        raise ValueError("时码为空")
    parts = text.split(":")
    if len(parts) == 1:
        return int(parts[0])
    if len(parts) not in (3, 4):
        raise ValueError(f"时码格式无法识别：{value}")
    if len(parts) == 3:
        parts = ["0", *parts]
    hours, minutes, seconds, frames = (int(part) for part in parts)
    if frames >= fps:
        raise ValueError(f"帧位 {frames} 超出帧率 {fps}fps 范围：{value}")
    return (((hours * 60 + minutes) * 60) + seconds) * fps + frames


def frame_to_program_seconds(frame_index: int, fps: int) -> float:
    """帧号换算为节目相对秒数：25fps 下第 25 帧即第 1 秒（帧号从 0 计数）。"""
    return frame_index / fps


def format_program_timecode(program_ms: int, fps: int) -> str:
    """把节目毫秒渲染成 ``HH:MM:SS:FF`` 节目时码，便于编辑在预览里核对。"""
    frame_ms = 1000 // fps
    total_frames = program_ms // frame_ms if frame_ms else 0
    hours, remainder = divmod(total_frames, 3600 * fps)
    minutes, remainder = divmod(remainder, 60 * fps)
    seconds, frames = divmod(remainder, fps)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}:{frames:02d}"


@dataclass
class TimecodeRow:
    """单条外部时码记录及其换算结论。"""

    segment_code: str
    supplier: str
    start_frame: int
    end_frame: int
    offset_ms: int
    fps: int
    origin_seconds: float
    start_program_ms: int = 0
    end_program_ms: int = 0
    valid: bool = True
    reason: str = ""
    duplicate: bool = False

    @property
    def start_program_seconds(self) -> float:
        return round(self.start_program_ms / 1000, 3)

    @property
    def end_program_seconds(self) -> float:
        return round(self.end_program_ms / 1000, 3)

    def to_dict(self) -> dict[str, Any]:
        return {
            "分段编号": self.segment_code,
            "供应商": self.supplier,
            "起始时码帧": self.start_frame,
            "结束时码帧": self.end_frame,
            "偏移毫秒": self.offset_ms,
            "节目起始毫秒": self.start_program_ms,
            "节目结束毫秒": self.end_program_ms,
            "节目起始秒": self.start_program_seconds,
            "节目结束秒": self.end_program_seconds,
            "节目起始时码": format_program_timecode(self.start_program_ms, self.fps),
            "节目结束时码": format_program_timecode(self.end_program_ms, self.fps),
            "是否有效": self.valid,
            "超界原因": self.reason,
            "重复标记": self.duplicate,
        }


@dataclass
class SupplyBatch:
    """供应批次：承载外部数据源标识、供应商标识与节目原点。"""

    batch_id: str
    source_ref: str
    supplier: str
    fps: int
    origin_seconds: float
    program_duration_ms: int = DEFAULT_PROGRAM_DURATION_MS
    rows: list[TimecodeRow] = field(default_factory=list)
    superseded_by: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "批次编号": self.batch_id,
            "数据源": self.source_ref,
            "供应商": self.supplier,
            "帧率": self.fps,
            "原点秒": self.origin_seconds,
            "节目时长毫秒": self.program_duration_ms,
            "分段数": len(self.rows),
            "有效分段数": sum(1 for row in self.rows if row.valid),
            "被替代批次": self.superseded_by,
        }


class ExternalTimecodeImporter:
    """外部时码导入引擎：预览换算、确认入库、原点更正与字幕对齐领取。"""

    def __init__(self, program_duration_ms: int = DEFAULT_PROGRAM_DURATION_MS) -> None:
        self._batches: dict[str, SupplyBatch] = {}
        # 已确认分段键：(供应商, 分段编号) -> 批次编号
        self._confirmed: dict[tuple[str, str], str] = {}
        self._batch_seq = 0
        self._program_duration_ms = program_duration_ms

    # ------------------------------------------------------------------ 换算
    def _convert(
        self,
        segment_code: str,
        supplier: str,
        start_frame: int,
        end_frame: int,
        offset_ms: int,
        fps: int,
        origin_seconds: float,
    ) -> TimecodeRow:
        origin_ms = round(origin_seconds * 1000)
        # 帧时长按整毫秒向下取整，避免 25fps 半帧四舍五入把第 25 帧算成 1001ms
        start_program_ms = origin_ms + (start_frame * 1000 // fps) + offset_ms
        end_program_ms = origin_ms + (end_frame * 1000 // fps) + offset_ms
        row = TimecodeRow(
            segment_code=segment_code,
            supplier=supplier,
            start_frame=start_frame,
            end_frame=end_frame,
            offset_ms=offset_ms,
            fps=fps,
            origin_seconds=origin_seconds,
            start_program_ms=start_program_ms,
            end_program_ms=end_program_ms,
        )
        reasons: list[str] = []
        if start_program_ms < 0:
            reasons.append(f"负偏移换算后起点 {start_program_ms}ms 落在节目开始之前")
        if end_program_ms > self._program_duration_ms:
            reasons.append(
                f"换算结束 {end_program_ms}ms 越过片尾 {self._program_duration_ms}ms，超界不可对齐"
            )
        if end_program_ms <= start_program_ms:
            reasons.append("换算后区间为空或起止倒置")
        if reasons:
            row.valid = False
            row.reason = "；".join(reasons)
        return row

    def preview(
        self,
        *,
        source_ref: str,
        supplier: str,
        fps: int,
        origin_seconds: float,
        records: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """预览换算：读取数据源与批次原点，逐行换算节目时码并给出校验结论，不落库。"""
        if fps <= 0:
            raise ValueError("帧率必须为正整数")
        rows: list[TimecodeRow] = []
        seen_in_payload: set[str] = set()
        for raw in records:
            segment_code = str(raw.get("segment_code") or raw.get("分段编号") or "").strip()
            if not segment_code:
                continue
            start_frame = parse_timecode(str(raw.get("start_timecode") or raw.get("起始时码") or "0"), fps)
            end_frame = parse_timecode(str(raw.get("end_timecode") or raw.get("结束时码") or "0"), fps)
            offset_ms = int(raw.get("offset_ms") or raw.get("偏移毫秒") or 0)
            row = self._convert(
                segment_code, supplier, start_frame, end_frame,
                offset_ms, fps, origin_seconds,
            )
            key = (supplier, segment_code)
            if segment_code in seen_in_payload or key in self._confirmed:
                row.duplicate = True
                row.valid = False
                row.reason = (
                    "同供应商同段已确认过，重报不新增记录"
                    if key in self._confirmed
                    else "导入数据内同段重复，仅保留首条"
                )
            seen_in_payload.add(segment_code)
            rows.append(row)
        valid_count = sum(1 for row in rows if row.valid)
        return {
            "数据源": source_ref,
            "供应商": supplier,
            "帧率": fps,
            "原点秒": origin_seconds,
            "节目时长毫秒": self._program_duration_ms,
            "总条数": len(rows),
            "有效条数": valid_count,
            "无效条数": len(rows) - valid_count,
            "rows": [row.to_dict() for row in rows],
        }

    # ------------------------------------------------------------------ 确认
    def confirm(
        self,
        *,
        source_ref: str,
        supplier: str,
        fps: int,
        origin_seconds: float,
        records: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """确认导入：复用预览换算，有效分段登记批次；同供应商同段重报不新增记录。"""
        preview = self.preview(
            source_ref=source_ref, supplier=supplier, fps=fps,
            origin_seconds=origin_seconds, records=records,
        )
        self._batch_seq += 1
        batch_id = f"TCB-{self._batch_seq:04d}"
        batch = SupplyBatch(
            batch_id=batch_id,
            source_ref=source_ref,
            supplier=supplier,
            fps=fps,
            origin_seconds=origin_seconds,
            program_duration_ms=self._program_duration_ms,
        )
        accepted: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        for item in preview["rows"]:
            row = TimecodeRow(
                segment_code=item["分段编号"],
                supplier=supplier,
                start_frame=item["起始时码帧"],
                end_frame=item["结束时码帧"],
                offset_ms=item["偏移毫秒"],
                fps=fps,
                origin_seconds=origin_seconds,
                start_program_ms=item["节目起始毫秒"],
                end_program_ms=item["节目结束毫秒"],
                valid=item["是否有效"],
                reason=item["超界原因"],
                duplicate=item["重复标记"],
            )
            batch.rows.append(row)
            if row.valid:
                self._confirmed[(supplier, row.segment_code)] = batch_id
                accepted.append(row.to_dict())
            else:
                skipped.append(row.to_dict())
        self._batches[batch_id] = batch
        return {
            "批次编号": batch_id,
            "数据源": source_ref,
            "供应商": supplier,
            "帧率": fps,
            "原点秒": origin_seconds,
            "登记条数": len(accepted),
            "跳过条数": len(skipped),
            "accepted": accepted,
            "skipped": skipped,
            "batch": batch.to_dict(),
        }

    # -------------------------------------------------------------- 原点更正
    def correct_origin(
        self,
        *,
        supplier: str,
        source_ref: str,
        new_origin_seconds: float,
        aligned_segment_codes: set[str] | None = None,
    ) -> dict[str, Any]:
        """供片方更正原点：对该供应商最近批次按新原点重算，返回受影响首段与重审结论。"""
        supplier_batches = [
            batch for batch in self._batches.values()
            if batch.supplier == supplier
            and any(row.valid for row in batch.rows)
        ]
        if not supplier_batches:
            raise ValueError(f"供应商 {supplier} 尚无已确认批次，无法更正原点")
        previous = supplier_batches[-1]
        self._batch_seq += 1
        new_batch_id = f"TCB-{self._batch_seq:04d}"
        new_batch = SupplyBatch(
            batch_id=new_batch_id,
            source_ref=source_ref or previous.source_ref,
            supplier=supplier,
            fps=previous.fps,
            origin_seconds=new_origin_seconds,
            program_duration_ms=self._program_duration_ms,
        )
        aligned = aligned_segment_codes or set()
        re_review: list[dict[str, Any]] = []
        re_registered: list[dict[str, Any]] = []
        for old_row in previous.rows:
            new_row = self._convert(
                old_row.segment_code, supplier, old_row.start_frame,
                old_row.end_frame, old_row.offset_ms, previous.fps,
                new_origin_seconds,
            )
            new_batch.rows.append(new_row)
            if not new_row.valid:
                continue
            # 原点更正后，有效分段一律指向新批次；已对齐段另挂重审结论，
            # 既有对齐记录由服务层保留，不做静默覆盖。
            self._confirmed[(supplier, new_row.segment_code)] = new_batch_id
            payload = new_row.to_dict()
            payload["批次编号"] = new_batch_id
            if old_row.segment_code in aligned:
                payload["需重审"] = True
                re_review.append(payload)
            else:
                re_registered.append(payload)
        previous.superseded_by = new_batch_id
        self._batches[new_batch_id] = new_batch
        # 首段按供应商分段的固有顺序（批次内行序，即时码先后）判定，
        # 不能按换算后的节目毫秒，否则负偏移会让后一段节目起点更小而抢成首段。
        first_segment = next(
            (row for row in new_batch.rows if row.valid), None,
        )
        first_needs_review = bool(
            first_segment and first_segment.segment_code in aligned
        )
        return {
            "原批次编号": previous.batch_id,
            "新批次编号": new_batch_id,
            "供应商": supplier,
            "新原点秒": new_origin_seconds,
            "重算分段数": len(new_batch.rows),
            "首段编号": first_segment.segment_code if first_segment else None,
            "首段是否需要重审": first_needs_review,
            "需重审分段": re_review,
            "重新可用分段": re_registered,
            "batch": new_batch.to_dict(),
        }

    # ------------------------------------------------------------ 字幕对齐领取
    def _latest_batches_by_supplier(self) -> dict[str, SupplyBatch]:
        """每个供应商取含有效分段的最新批次（重报产生的空批次不会覆盖可用批次）。"""
        latest: dict[str, SupplyBatch] = {}
        for batch in self._batches.values():
            if not any(row.valid for row in batch.rows):
                continue
            current = latest.get(batch.supplier)
            if current is None or batch.batch_id > current.batch_id:
                latest[batch.supplier] = batch
        return latest

    def claim_segments(
        self,
        *,
        supplier: str | None = None,
        aligned_segment_codes: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        """字幕对齐领取输入：只返回已确认且节目区间有效的分段，超界分段不会出现。"""
        aligned = aligned_segment_codes or set()
        claimed: list[dict[str, Any]] = []
        for batch_supplier, batch in self._latest_batches_by_supplier().items():
            if supplier and batch_supplier != supplier:
                continue
            for row in batch.rows:
                if not row.valid:
                    continue
                payload = row.to_dict()
                payload["批次编号"] = batch.batch_id
                payload["数据源"] = batch.source_ref
                payload["已对齐"] = row.segment_code in aligned
                claimed.append(payload)
        claimed.sort(key=lambda item: (item["供应商"], item["节目起始毫秒"]))
        return claimed

    def request_alignment(
        self,
        *,
        supplier: str,
        segment_code: str,
        aligned_segment_codes: set[str] | None = None,
    ) -> dict[str, Any]:
        """字幕对齐页对单个可用分段提交对齐请求，回带采用批次与首段重审结论。"""
        aligned = aligned_segment_codes or set()
        batch_id = self._confirmed.get((supplier, segment_code))
        if not batch_id:
            raise ValueError(f"供应商 {supplier} 的分段 {segment_code} 未确认或区间无效，无法提交对齐")
        batch = self._batches[batch_id]
        row = next((item for item in batch.rows if item.segment_code == segment_code), None)
        if row is None or not row.valid:
            raise ValueError(f"分段 {segment_code} 区间无效，不能交给字幕对齐")
        # 首段取批次内第一个有效分段（供应商时码顺序），与原点更正口径一致。
        first_segment = next(
            (item for item in batch.rows if item.valid), None,
        )
        first_needs_review = bool(
            first_segment and first_segment.segment_code in aligned
        )
        return {
            "ok": True,
            "采用批次编号": batch_id,
            "供应商": supplier,
            "分段编号": segment_code,
            "节目起始毫秒": row.start_program_ms,
            "节目结束毫秒": row.end_program_ms,
            "节目起始秒": row.start_program_seconds,
            "节目结束秒": row.end_program_seconds,
            "首段编号": first_segment.segment_code if first_segment else None,
            "首段是否需要重审": first_needs_review,
            "本分段是否已对齐": segment_code in aligned,
        }

    # ------------------------------------------------------------------ 快照
    def snapshot(self) -> dict[str, Any]:
        return {
            "batches": [batch.to_dict() for batch in self._batches.values()],
            "confirmed": [
                {"供应商": supplier, "分段编号": code, "批次编号": batch_id}
                for (supplier, code), batch_id in sorted(self._confirmed.items())
            ],
        }
