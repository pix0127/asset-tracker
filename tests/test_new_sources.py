import parsers
from tools.redact import password_candidates


def _names(folder, filename):
    return [m.__name__ for m in parsers.pick(folder, filename)]


def test_dbs_statement_password_candidate():
    candidates = [pw for _, pw in password_candidates("A123456789", "19900102")]
    assert "67890102" in candidates


def test_new_parser_routing():
    assert _names("yuanta", "綜合對帳單.pdf") == ["parsers.yuanta"]
    assert _names("firstbank", "202504123qFswHqw0KJ6SRrfxJbtzQ.pdf") == ["parsers.firstbank"]
    assert _names("firstbank_ileo", "iLEO數位存摺.pdf") == ["parsers.firstbank_ileo"]
    assert _names("firstbank_card", "第一銀行電子對帳單2026年02月.pdf") == ["parsers.firstbank_card"]
    assert _names("firstbank_card", "第一銀行帳單繳款聯2026年10月.pdf") == []
    assert _names("dbs_card", "CBGCC-DAILYSTMT.pdf") == ["parsers.dbs_card"]
    assert _names("cathay_sec", "國泰證券日對帳單.pdf") == ["parsers.cathay_sec_tw"]
    assert _names("cathay_sec", "國泰證券月對帳單.pdf") == ["parsers.cathay_sec_tw"]
    assert _names("cathay_sec", "國泰證券外國有價證券對帳單.pdf") == ["parsers.cathay_sec"]


def test_cathay_card_skips_non_statements():
    assert _names("cathay_bank", "信用卡電子帳單消費明細_11505.pdf") == ["parsers.cathay_card"]
    assert _names("cathay_bank", "國泰世華銀行-電子扣繳憑單.pdf") == []
    assert _names("cathay_bank", "CUBE卡權益手冊及信用卡約定條款.pdf") == []
