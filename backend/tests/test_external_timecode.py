"""外部时码导入与字幕对齐领取链路测试。

覆盖题面全部验收点：
- 25fps、节目第 10 秒原点时，第 25 帧换算为节目第 11 秒
- 同供应商同段重报不新增记录
- 负偏移换算后须仍在节目内，否则给出超界原因
- 越过片尾在对齐前显示超界原因，无效区间不能交给字幕
- 首段已对齐后供片方更正原点到 10.5 秒，编辑从字幕对齐页领取后半段并提交请求，
  能看见本次采用批次及首段是否需要重审
- 另一供应商的同编号分段与既有对齐不受影响
"""
from __future__ import annotations

import pytest

from app.pipeline.external_timecode_importer import (
    DEFAULT_PROGRAM_DURATION_MS,
    ExternalTimecodeImporter,
    format_program_timecode,
    frame_to_program_seconds,
    parse_timecode,
)


def make_records() -> list[dict[str, object]]:
    return [
        # 供应商时码 00:00:00:00 起、00:00:01:00 止（第 0~25 帧）
        {"segment_code": "SPCH-1001", "start_timecode": "00:00:00:00",
         "end_timecode": "00:00:01:00", "offset_ms": 0},
        # 负偏移 -400ms：换算后起点 10s + 1s - 0.4s = 10.6s，仍在节目内
        {"segment_code": "SPCH-1002", "start_timecode": "00:00:01:00",
         "end_timecode": "00:00:01:12", "offset_ms": -400},
        # 负偏移过大：起点换算为负，必须判无效
        {"segment_code": "SPCH-1003", "start_timecode": "00:00:00:00",
         "end_timecode": "00:00:01:00", "offset_ms": -11_000},
        # 越过片尾：原点 10s + 2.5s = 12.5s > 12s 节目时长
        {"segment_code": "SPCH-1004", "start_timecode": "00:00:02:00",
         "end_timecode": "00:00:02:12", "offset_ms": 0},
    ]


class TestFrameConversion:
    def test_parse_timecode_formats(self):
        assert parse_timecode("00:00:01:00", 25) == 25
        # MM:SS:FF 形式：1 分 0 秒 0 帧
        assert parse_timecode("01:00:00", 25) == 25 * 60
        # MM:SS:FF 形式：0 分 1 秒 0 帧
        assert parse_timecode("00:01:00", 25) == 25
        assert parse_timecode("60", 25) == 60

    def test_frame_position_beyond_origin_is_eleventh_second(self):
        # 25fps：第 25 帧（帧号 25，即第 26 个帧位）相对节目原点是第 1 秒
        assert frame_to_program_seconds(25, 25) == 1.0
        importer = ExternalTimecodeImporter()
        preview = importer.preview(
            source_ref="SRC-A", supplier="供应方甲", fps=25,
            origin_seconds=10,
            records=[{"segment_code": "S1", "start_timecode": "00:00:01:00",
                      "end_timecode": "00:00:02:00"}],
        )
        row = preview["rows"][0]
        # 原点第 10 秒 + 第 25 帧 = 节目第 11 秒
        assert row["节目起始秒"] == 11.0
        assert row["节目起始毫秒"] == 11_000
        assert row["节目起始时码"] == "00:00:11:00"

    def test_format_program_timecode_roundtrip(self):
        assert format_program_timecode(11_000, 25) == "00:00:11:00"
        assert format_program_timecode(10_500, 25) == "00:00:10:12"

    def test_frame_exceeding_fps_rejected(self):
        with pytest.raises(ValueError):
            parse_timecode("00:00:00:25", 25)


class TestPreviewValidation:
    def setup_method(self):
        self.importer = ExternalTimecodeImporter()

    def test_negative_offset_inside_program_stays_valid(self):
        preview = self.importer.preview(
            source_ref="SRC-A", supplier="供应方甲", fps=25,
            origin_seconds=10, records=make_records(),
        )
        rows = {row["分段编号"]: row for row in preview["rows"]}
        assert rows["SPCH-1002"]["是否有效"] is True
        # 10s 原点 + 25 帧（1000ms）- 400ms 偏移
        assert rows["SPCH-1002"]["节目起始毫秒"] == 10_600
        assert preview["有效条数"] == 2

    def test_negative_offset_before_program_marked_invalid(self):
        preview = self.importer.preview(
            source_ref="SRC-A", supplier="供应方甲", fps=25,
            origin_seconds=10, records=make_records(),
        )
        row = next(item for item in preview["rows"] if item["分段编号"] == "SPCH-1003")
        assert row["是否有效"] is False
        assert "节目开始之前" in row["超界原因"]

    def test_end_over_program_tail_shows_overshoot_reason(self):
        preview = self.importer.preview(
            source_ref="SRC-A", supplier="供应方甲", fps=25,
            origin_seconds=10, records=make_records(),
        )
        row = next(item for item in preview["rows"] if item["分段编号"] == "SPCH-1004")
        assert row["是否有效"] is False
        assert "越过片尾" in row["超界原因"]
        assert row["节目结束毫秒"] > DEFAULT_PROGRAM_DURATION_MS


class TestConfirmDedup:
    def setup_method(self):
        self.importer = ExternalTimecodeImporter()

    def _confirm(self):
        return self.importer.confirm(
            source_ref="SRC-A", supplier="供应方甲", fps=25,
            origin_seconds=10, records=make_records(),
        )

    def test_confirm_registers_only_valid_rows(self):
        result = self._confirm()
        assert result["登记条数"] == 2
        assert result["跳过条数"] == 2
        assert {row["分段编号"] for row in result["accepted"]} == {"SPCH-1001", "SPCH-1002"}
        assert len(self.importer.snapshot()["confirmed"]) == 2

    def test_resubmit_same_supplier_same_segment_no_new_record(self):
        first = self._confirm()
        assert first["登记条数"] == 2
        second = self.importer.confirm(
            source_ref="SRC-A", supplier="供应方甲", fps=25,
            origin_seconds=10,
            records=[{"segment_code": "SPCH-1001",
                      "start_timecode": "00:00:00:00",
                      "end_timecode": "00:00:01:00"}],
        )
        assert second["登记条数"] == 0
        skipped = second["skipped"][0]
        assert skipped["重复标记"] is True
        assert "重报不新增" in skipped["超界原因"]
        # 确认键仍只有首批两条
        assert len(self.importer.snapshot()["confirmed"]) == 2

    def test_other_supplier_same_code_is_independent(self):
        self._confirm()
        other = self.importer.confirm(
            source_ref="SRC-B", supplier="供应方乙", fps=25,
            origin_seconds=10,
            records=[{"segment_code": "SPCH-1001",
                      "start_timecode": "00:00:00:00",
                      "end_timecode": "00:00:01:00"}],
        )
        assert other["登记条数"] == 1
        confirmed = self.importer.snapshot()["confirmed"]
        keys = {(item["供应商"], item["分段编号"]) for item in confirmed}
        assert ("供应方甲", "SPCH-1001") in keys
        assert ("供应方乙", "SPCH-1001") in keys


class TestClaimAndOriginCorrection:
    def setup_method(self):
        self.importer = ExternalTimecodeImporter()
        self.importer.confirm(
            source_ref="SRC-A", supplier="供应方甲", fps=25,
            origin_seconds=10, records=make_records(),
        )

    def test_claim_only_returns_valid_segments(self):
        claimed = self.importer.claim_segments()
        codes = {item["分段编号"] for item in claimed}
        assert codes == {"SPCH-1001", "SPCH-1002"}
        assert all(item["是否有效"] for item in claimed)

    def test_claim_skips_empty_batch_from_duplicate_resubmit(self):
        # 重报产生一个零有效行的新批次，不应覆盖首批可用输入
        self.importer.confirm(
            source_ref="SRC-A", supplier="供应方甲", fps=25,
            origin_seconds=10,
            records=[{"segment_code": "SPCH-1001",
                      "start_timecode": "00:00:00:00",
                      "end_timecode": "00:00:01:00"}],
        )
        claimed = self.importer.claim_segments(supplier="供应方甲")
        assert {item["分段编号"] for item in claimed} == {"SPCH-1001", "SPCH-1002"}
        assert {item["批次编号"] for item in claimed} == {"TCB-0001"}

    def test_alignment_request_reports_batch_and_first_segment_review(self):
        # 模拟首段 SPCH-1001 已对齐
        aligned = {"SPCH-1001"}
        decision = self.importer.request_alignment(
            supplier="供应方甲", segment_code="SPCH-1002",
            aligned_segment_codes=aligned,
        )
        assert decision["采用批次编号"] == "TCB-0001"
        assert decision["首段编号"] == "SPCH-1001"
        assert decision["首段是否需要重审"] is True

    def test_invalid_segment_cannot_request_alignment(self):
        with pytest.raises(ValueError):
            self.importer.request_alignment(
                supplier="供应方甲", segment_code="SPCH-1004",
            )

    def test_correct_origin_to_half_second_and_reclaim_back_half(self):
        # 首段已经对齐
        aligned = {"SPCH-1001"}
        correction = self.importer.correct_origin(
            supplier="供应方甲", source_ref="SRC-A",
            new_origin_seconds=10.5, aligned_segment_codes=aligned,
        )
        assert correction["新批次编号"] == "TCB-0002"
        assert correction["首段编号"] == "SPCH-1001"
        assert correction["首段是否需要重审"] is True
        reviewed = {item["分段编号"] for item in correction["需重审分段"]}
        assert "SPCH-1001" in reviewed

        # 原点 10.5s 后：SPCH-1002 起点 = 10.5 + 1 - 0.4 = 11.1s
        claimed = self.importer.claim_segments(
            supplier="供应方甲", aligned_segment_codes=aligned,
        )
        rows = {item["分段编号"]: item for item in claimed}
        # 已对齐首段仍在领取列表中（带已对齐标记），不会因原点更正消失
        assert "SPCH-1001" in rows and rows["SPCH-1001"]["已对齐"] is True
        assert rows["SPCH-1001"]["批次编号"] == "TCB-0002"
        assert "SPCH-1002" in rows
        assert rows["SPCH-1002"]["节目起始毫秒"] == 11_100
        assert rows["SPCH-1002"]["批次编号"] == "TCB-0002"

        # 编辑从字幕对齐页领取后半段并提交新的对齐请求
        decision = self.importer.request_alignment(
            supplier="供应方甲", segment_code="SPCH-1002",
            aligned_segment_codes=aligned,
        )
        assert decision["采用批次编号"] == "TCB-0002"
        assert decision["首段是否需要重审"] is True

    def test_other_supplier_alignment_unaffected_by_origin_correction(self):
        # 供应方乙也报了同编号分段并已对齐
        self.importer.confirm(
            source_ref="SRC-B", supplier="供应方乙", fps=25,
            origin_seconds=10,
            records=[{"segment_code": "SPCH-1001",
                      "start_timecode": "00:00:00:00",
                      "end_timecode": "00:00:01:00"}],
        )
        aligned = {"SPCH-1001"}
        self.importer.correct_origin(
            supplier="供应方甲", source_ref="SRC-A",
            new_origin_seconds=10.5, aligned_segment_codes=aligned,
        )
        # 供应方乙的确认键仍指向自己的批次，未被甲的原点更正影响
        snapshot = self.importer.snapshot()
        yi = next(
            item for item in snapshot["confirmed"]
            if item["供应商"] == "供应方乙" and item["分段编号"] == "SPCH-1001"
        )
        assert yi["批次编号"] == "TCB-0002"
        jia = next(
            item for item in snapshot["confirmed"]
            if item["供应商"] == "供应方甲" and item["分段编号"] == "SPCH-1001"
        )
        assert jia["批次编号"] == "TCB-0003"

        decision = self.importer.request_alignment(
            supplier="供应方乙", segment_code="SPCH-1001",
            aligned_segment_codes=aligned,
        )
        # 乙沿用自己的批次，节目起点仍是 10s 原点的结果
        assert decision["采用批次编号"] == "TCB-0002"
        assert decision["节目起始毫秒"] == 10_000

    def test_correct_origin_without_batch_rejected(self):
        fresh = ExternalTimecodeImporter()
        with pytest.raises(ValueError):
            fresh.correct_origin(
                supplier="不存在", source_ref="X", new_origin_seconds=11,
            )

    def test_correct_origin_after_duplicate_resubmit_uses_last_usable_batch(self):
        # 先重报同段制造一个零有效行批次，再更正原点，仍须基于首批全量分段
        self.importer.confirm(
            source_ref="SRC-A", supplier="供应方甲", fps=25,
            origin_seconds=10,
            records=[{"segment_code": "SPCH-1001",
                      "start_timecode": "00:00:00:00",
                      "end_timecode": "00:00:01:00"}],
        )
        correction = self.importer.correct_origin(
            supplier="供应方甲", source_ref="SRC-A",
            new_origin_seconds=10.5, aligned_segment_codes={"SPCH-1001"},
        )
        new_batch = self.importer._batches[correction["新批次编号"]]
        assert len(new_batch.rows) >= 2
        claimed = self.importer.claim_segments(supplier="供应方甲")
        codes = {item["分段编号"] for item in claimed}
        assert {"SPCH-1001", "SPCH-1002"} <= codes
        assert all(item["批次编号"] == correction["新批次编号"] for item in claimed)
