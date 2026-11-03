"""The v2 data version (legacy inputs + A9c entitlement corrections) on real data."""
import pytest

from bam import cli, legacy_repro as lr

pytestmark = pytest.mark.golden


@pytest.fixture(scope="module")
def v2_results(ported_signals):  # ported_signals skips the module when data/raw/legacy is absent
    return cli.compute(data_version="v2")


def test_v2_passes_its_31_protected_checks(v2_results):
    checks = cli.protected_checks(v2_results)
    assert len(checks) == 31
    assert [c for c in checks if c["result"] != "PASS"] == []


def test_v2_differs_from_v1_only_in_the_four_early_numbers():
    v1 = {(p, c): x for p, c, x in cli.PROTECTED_EARLY_BY_VERSION["v1"]}
    v2 = {(p, c): x for p, c, x in cli.PROTECTED_EARLY_BY_VERSION["v2"]}
    assert v1 == {(p, c): x for p, c, x in lr.PROTECTED_EARLY} and v1.keys() == v2.keys()
    assert all(0 < v2[k] - v1[k] < 0.2 for k in v1)


def test_v2_changes_one_review(v2_results, ported_signals):
    a = ported_signals.signals.set_index("signal_date").target.fillna("")
    b = v2_results["signals"].signals.set_index("signal_date").target.fillna("")
    changed = a.index[a != b]
    assert [d.strftime("%Y-%m-%d") for d in changed] == ["2017-02-15"]
    assert "HINDALCO" in a[changed[0]] and "HINDALCO" not in b[changed[0]]
