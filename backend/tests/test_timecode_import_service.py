"""外部时码导入服务层测试：验证与内存仓库（语音段/字幕对齐表）的联动。"""
from __future__ import annotations

from app.services.timecode_import import TimecodeImportService


def make_payload(**overrides):
    payload = {
        "source_ref": "SRC-SVC",
        "supplier": "供应方壬",
        "fps": 25,
        "origin_seconds": 10,
        "records": [
            {"segment_code": "SPCH-2001", "start_timecode": "00:00:01:00",
             "end_timecode": "00:00:01:12", "offset_ms": 0},
            {"segment_code": "SPCH-2002", "start_timecode": "00:00:01:00",
             "end_timecode": "00:00:01:12", "offset_ms": -400},
            {"segment_code": "SPCH-2003", "start_timecode": "00:00:02:00",
             "end_timecode": "00:00:02:12", "offset_ms": 0},
        ],
    }
    payload.update(overrides)
    return payload


class TestTimecodeImportService:
    def setup_method(self):
        # 每个用例独立服务与全新内存仓库
        from app import store as store_module
        store_module.store.__init__()
        self.service = TimecodeImportService()

    def test_preview_then_confirm_writes_speech_segments(self):
        preview = self.service.preview_import(make_payload())
        assert preview["有效条数"] == 2
        result = self.service.confirm_import(make_payload())
        assert result["批次编号"]
        from app.store import store
        codes = {row["分段编号"] for row in store.rows("speech_segment")}
        assert {"SPCH-2001", "SPCH-2002"} <= codes
        # 超界分段不进语音段表
        assert "SPCH-2003" not in codes

    def test_full_origin_correction_and_back_half_claim(self):
        from app.store import store
        self.service.confirm_import(make_payload())

        # 首段先对齐：在字幕对齐表写入条目
        first = self.service.request_alignment(
            {"supplier": "供应方壬", "segment_code": "SPCH-2001"})
        assert first["新建对齐条目"] is True
        assert first["首段是否需要重审"] is False

        # 供片方把原点更正到 10.5 秒
        correction = self.service.correct_origin({
            "supplier": "供应方壬", "source_ref": "SRC-SVC",
            "new_origin_seconds": 10.5,
        })
        assert correction["首段编号"] == "SPCH-2001"
        assert correction["首段是否需要重审"] is True

        # 字幕对齐页仍能领取到后半段，且指向更正后的新批次
        claim = self.service.claim_segments("供应方壬")
        rows = {item["分段编号"]: item for item in claim["items"]}
        assert "SPCH-2002" in rows
        assert rows["SPCH-2002"]["批次编号"] == correction["新批次编号"]
        assert rows["SPCH-2002"]["节目起始毫秒"] == 11_100
        # 已对齐首段仍在领取列表，带已对齐标记
        assert rows["SPCH-2001"]["已对齐"] is True

        # 编辑对后半段提交新的对齐请求
        decision = self.service.request_alignment(
            {"supplier": "供应方壬", "segment_code": "SPCH-2002"})
        assert decision["采用批次编号"] == correction["新批次编号"]
        assert decision["首段是否需要重审"] is True
        assert decision["新建对齐条目"] is True

        # 既有首段对齐条目没有被静默覆盖
        first_row = next(
            row for row in store.rows("subtitle_align")
            if row["关联分段"] == "SPCH-2001"
        )
        assert first_row["对齐编号"] == first["对齐编号"]

    def test_seed_alignments_do_not_pollute_review_decision(self):
        from app.store import store
        # 种子字幕对齐表里存在与导入无关的 SPCH-0001，不应被当成首段重审依据
        seeded = {row["关联分段"] for row in store.rows("subtitle_align")}
        assert seeded
        self.service.confirm_import(make_payload())
        correction = self.service.correct_origin({
            "supplier": "供应方壬", "source_ref": "SRC-SVC",
            "new_origin_seconds": 10.5,
        })
        # 没有任何导入分段对齐过，首段不需要重审
        assert correction["首段是否需要重审"] is False
        claim = self.service.claim_segments("供应方壬")
        assert all(item["已对齐"] is False for item in claim["items"])

    def test_invalid_segment_alignment_rejected(self):
        self.service.confirm_import(make_payload())
        try:
            self.service.request_alignment(
                {"supplier": "供应方壬", "segment_code": "SPCH-2003"})
        except ValueError as exc:
            assert "无效" in str(exc)
        else:
            raise AssertionError("超界分段不应允许提交对齐")

    def test_other_supplier_same_code_keeps_own_batch(self):
        self.service.confirm_import(make_payload())
        other = self.service.confirm_import(make_payload(
            supplier="供应方癸",
            records=[{"segment_code": "SPCH-2001",
                      "start_timecode": "00:00:01:00",
                      "end_timecode": "00:00:01:12"}],
        ))
        assert other["登记条数"] == 1
        decision = self.service.request_alignment(
            {"supplier": "供应方癸", "segment_code": "SPCH-2001"})
        assert decision["采用批次编号"] == other["批次编号"]
        assert decision["节目起始毫秒"] == 11_000
