"""A9b notice parser on synthetic notice text (no data needed)."""
import pandas as pd

from bam.audit.a9_membership import parse_notice, snapshot_changes

TEXT = (
    "PRESS RELEASE These changes shall become effective from September 28, 2018 (close of September 27, 2018). "
    "12) NIFTY 100 The following company is being excluded: Sr. No. Company Name Symbol 1 Foo Ltd. FOO "
    "13) NIFTY 200 The following companies are being excluded: Sr. No. Company Name Symbol "
    "1 AIA Engineering Ltd. AIAENG 2 MindTree Ltd.* MINDTREE * On account of proposed scheme of arrangement "
    "The following companies are being included: Sr. No. Company Name Symbol 1 Graphite India Ltd. GRAPHITE "
    "2 H.E.G. Ltd. HEG Sr. No. Company Name Symbol 3 Larsen & Toubro Infotech Ltd. LTI "
    "4 360 ONE WAM Ltd. 360ONE 14) NIFTY Financial Services The following company is being excluded: "
    "Sr. No. Company Name Symbol 1 Bar Ltd. BAR"
)


def test_parse_notice_reads_only_the_nifty200_section():
    p = parse_notice(TEXT)
    assert p["effective"] == pd.Timestamp("2018-09-28")
    assert p["excluded"] == ["AIAENG", "MINDTREE"]
    assert p["included"] == ["GRAPHITE", "HEG", "LTI", "360ONE"]


def test_parse_notice_none_without_section():
    assert parse_notice("NIFTY200 Quality 30 The following company is being included: 1 X Ltd. X") is None


def test_snapshot_changes():
    m = pd.DataFrame({"effective_date": pd.to_datetime(["2020-01-01"] * 2 + ["2020-06-01"] * 2),
                      "symbol": ["A", "B", "B", "C"]})
    ch = snapshot_changes(m)[pd.Timestamp("2020-06-01")]
    assert ch["added"] == {"C"} and ch["removed"] == {"A"}
