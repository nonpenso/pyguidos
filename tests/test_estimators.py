"""Tests for pyguidos.estimators and the hardware detection in pyguidos.utils."""
import warnings

import pytest

from pyguidos import estimators, utils

TOOLS = ["mspa", "spa", "frag", "frag_gray", "frag_change", "landmos",
         "acc", "rss"]
GIB = 1024 ** 3


def fake_hw(cpus=16, ram=32.0, swap=32.0):
    """Hardware dictionary with the same keys as utils.get_hardware_info()."""
    return {"cpus": cpus, "available_cpus": cpus, "total_ram_gb": ram,
            "available_ram_gb": ram, "available_swap_gb": swap}


@pytest.fixture
def hw(monkeypatch):
    """Replace the hardware detection with a controllable machine."""
    state = {"hw": fake_hw()}
    monkeypatch.setattr(estimators.utils, "get_hardware_info",
                        lambda: state["hw"])
    return state


# =============================================================================
# estimate()
# =============================================================================

class TestEstimate:

    @pytest.mark.parametrize("tool", TOOLS)
    def test_every_tool_is_registered(self, tool):
        peak, seconds = estimators.estimate(tool, 10_000_000, cpus=8)
        assert peak > 0 and seconds > 0

    def test_unknown_tool_returns_none(self):
        assert estimators.estimate("no_such_tool", 1_000_000, cpus=4) is None

    @pytest.mark.parametrize("tool", TOOLS)
    def test_grows_with_pixels(self, tool):
        small = estimators.estimate(tool, 1_000_000, cpus=8)
        big = estimators.estimate(tool, 100_000_000, cpus=8)
        assert big[0] > small[0]
        assert big[1] > small[1]

    @pytest.mark.parametrize("tool", TOOLS)
    def test_more_cpus_is_never_slower(self, tool):
        one = estimators.estimate(tool, 100_000_000, cpus=1)[1]
        many = estimators.estimate(tool, 100_000_000, cpus=32)[1]
        assert many <= one

    @pytest.mark.parametrize("tool", TOOLS)
    def test_memory_does_not_depend_on_cpus(self, tool):
        assert (estimators.estimate(tool, 50_000_000, cpus=1)[0]
                == estimators.estimate(tool, 50_000_000, cpus=32)[0])

    def test_default_cpus_use_detected_value(self, monkeypatch):
        monkeypatch.setattr(estimators.utils, "available_cpus", lambda: 4)
        assert (estimators.estimate("frag", 50_000_000)
                == estimators.estimate("frag", 50_000_000, cpus=4))

    def test_mspa_edge_width_changes_memory_and_time(self):
        e1 = estimators.estimate("mspa", 50_000_000, cpus=8, edge_width=1)
        e5 = estimators.estimate("mspa", 50_000_000, cpus=8, edge_width=5)
        e20 = estimators.estimate("mspa", 50_000_000, cpus=8, edge_width=20)
        assert e5[0] > e1[0]            # more memory from edge width 2
        assert e5[1] > e1[1]            # a bit slower
        assert e20[0] == e5[0]          # memory flat from edge width 2
        assert e20[1] == pytest.approx(e5[1])   # time saturates

    def test_pixels_over_2_31_use_64bit_allowance(self):
        below = estimators.estimate("mspa", 2 ** 31, cpus=8)[0]
        above = estimators.estimate("mspa", 2 ** 31 + 1, cpus=8)[0]
        assert above - below > 1_000_000_000   # extra bytes per pixel * 2^31

    def test_mspa_reference_values(self):
        """Measured on a 69 Mpx raster (DE), edge width 5, 20 CPUs: 27.9 s
        and 3.44 GiB of peak commit."""
        peak, seconds = estimators.estimate("mspa", 69_000_000, cpus=20,
                                            edge_width=5)
        assert 15 < seconds < 40
        assert 2.5 * GIB < peak < 5 * GIB


# =============================================================================
# format_duration()
# =============================================================================

@pytest.mark.parametrize("seconds, expected", [
    (5, "~5 s"),
    (89, "~89 s"),
    (600, "~10 min"),
    (3600, "~60 min"),
    (7200, "~2.0 h"),
    (3 * 86400, "~3.0 days"),
])
def test_format_duration(seconds, expected):
    assert estimators.format_duration(seconds) == expected


# =============================================================================
# check_resources()
# =============================================================================

class TestCheckResources:

    def test_unknown_tool_returns_none(self, hw):
        assert estimators.check_resources("no_such_tool", 1_000_000) is None

    def test_small_raster_is_silent(self, hw):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            result = estimators.check_resources("mspa", 5_000_000,
                                                edge_width=1)
        assert result["memory"] == "fits"

    @pytest.mark.parametrize("tool", TOOLS)
    def test_small_raster_is_silent_for_every_tool(self, hw, tool):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            result = estimators.check_resources(tool, 5_000_000)
        assert result["memory"] == "fits"

    def test_result_keys(self, hw):
        result = estimators.check_resources("frag", 5_000_000)
        for key in ("cpus", "available_cpus", "available_ram_gb",
                    "available_swap_gb", "memory", "need_gb", "est_seconds",
                    "est_seconds_low", "est_seconds_high"):
            assert key in result
        assert (result["est_seconds_low"] < result["est_seconds"]
                < result["est_seconds_high"])

    def test_paging_warning(self, hw):
        """Needs more than the free RAM but less than RAM + swap."""
        with pytest.warns(UserWarning, match="swap/page-file") as rec:
            result = estimators.check_resources("mspa", 1_300_000_000,
                                                edge_width=1)
        assert result["memory"] == "paging"
        assert "MemoryError" not in str(rec[0].message)

    def test_exceeds_memory_warning(self, hw):
        with pytest.warns(UserWarning, match="MemoryError"):
            result = estimators.check_resources("mspa", 3_000_000_000,
                                                edge_width=5)
        assert result["memory"] == "exceeds"

    def test_no_swap_info_counts_as_paging_not_exceeds(self, hw):
        hw["hw"] = fake_hw(ram=32.0, swap=None)
        with pytest.warns(UserWarning, match="swap/page-file"):
            result = estimators.check_resources("mspa", 3_000_000_000,
                                                edge_width=5)
        assert result["memory"] == "paging"

    def test_unknown_ram_gives_no_memory_warning(self, hw):
        hw["hw"] = fake_hw(ram=None, swap=None)
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            result = estimators.check_resources("frag", 5_000_000)
        assert result["memory"] == "unknown"

    def test_long_run_warning_only_about_time(self, hw):
        """One CPU and a huge machine: only the time warning is issued."""
        hw["hw"] = fake_hw(cpus=1, ram=4000.0, swap=0.0)
        with pytest.warns(UserWarning, match="computing time") as rec:
            result = estimators.check_resources("frag", 50_000_000_000)
        message = str(rec[0].message)
        assert "likely between" in message
        assert "MemoryError" not in message and "swap" not in message
        assert result["memory"] == "fits"

    def test_threshold_parameter(self, hw):
        with pytest.warns(UserWarning, match="computing time"):
            estimators.check_resources("frag", 5_000_000,
                                       threshold_seconds=0.001)

    def test_warning_names_the_tool(self, hw):
        with pytest.warns(UserWarning, match="^spa:"):
            estimators.check_resources("spa", 5_000_000,
                                       threshold_seconds=0.001)

    def test_never_raises_or_blocks(self, hw):
        """Even a hopeless run only warns."""
        with pytest.warns(UserWarning):
            estimators.check_resources("mspa", 10_000_000_000_000)


# =============================================================================
# Hardware detection (utils)
# =============================================================================

class TestHardwareInfo:

    def test_keys_and_types(self):
        info = utils.get_hardware_info()
        for key in ("cpus", "available_cpus", "total_ram_gb",
                    "available_ram_gb", "available_swap_gb"):
            assert key in info
        assert info["cpus"] >= 1
        assert info["available_cpus"] >= 1
        for key in ("total_ram_gb", "available_ram_gb", "available_swap_gb"):
            assert info[key] is None or info[key] >= 0

    def test_available_ram_not_above_total(self):
        info = utils.get_hardware_info()
        if info["total_ram_gb"] and info["available_ram_gb"]:
            assert info["available_ram_gb"] <= info["total_ram_gb"] + 0.01

    def test_system_and_available_cpus(self):
        assert utils.system_cpus() >= 1
        assert utils.available_cpus() >= 1

    def test_missing_memory_info_is_handled(self, monkeypatch):
        monkeypatch.setattr(utils, "_read_memory", lambda: (None, None, None))
        info = utils.get_hardware_info()
        assert info["total_ram_gb"] is None
        assert info["available_ram_gb"] is None
        assert info["available_swap_gb"] is None

    # ---- Linux cgroup limits (Docker, Kubernetes, SLURM) -------------------

    def _v2(self, root, **files):
        for name, text in files.items():
            (root / name.replace("_", ".")).write_text(text)

    def test_cgroup_v2_limit_reduces_available_memory(self, tmp_path):
        self._v2(tmp_path, memory_max="1000", memory_current="600",
                 memory_stat="anon 500\ninactive_file 100\n")
        total, avail, swap = utils._limit_by_cgroup(5000, 4000, 900,
                                                    root=str(tmp_path))
        assert total == 1000
        assert avail == 500          # 1000 - (600 - 100 reclaimable cache)
        assert swap == 900           # no swap limit set

    def test_cgroup_v2_swap_limit(self, tmp_path):
        self._v2(tmp_path, memory_max="1000", memory_current="100",
                 memory_stat="inactive_file 0\n", memory_swap_max="300",
                 memory_swap_current="50")
        _, _, swap = utils._limit_by_cgroup(5000, 4000, 900,
                                            root=str(tmp_path))
        assert swap == 250

    def test_cgroup_v2_no_limit_keeps_host_values(self, tmp_path):
        self._v2(tmp_path, memory_max="max", memory_current="600")
        assert utils._limit_by_cgroup(5000, 4000, 900,
                                      root=str(tmp_path)) == (5000, 4000, 900)

    def test_host_value_wins_when_lower_than_cgroup(self, tmp_path):
        self._v2(tmp_path, memory_max="9000", memory_current="100",
                 memory_stat="inactive_file 0\n")
        total, avail, _ = utils._limit_by_cgroup(5000, 4000, 900,
                                                 root=str(tmp_path))
        assert total == 5000
        assert avail == 4000

    def test_cgroup_v1_limit(self, tmp_path):
        v1 = tmp_path / "memory"
        v1.mkdir()
        (v1 / "memory.limit_in_bytes").write_text("2000")
        (v1 / "memory.usage_in_bytes").write_text("1500")
        (v1 / "memory.stat").write_text("total_inactive_file 300\n")
        total, avail, swap = utils._limit_by_cgroup(5000, 4000, 900,
                                                    root=str(tmp_path))
        assert (total, avail, swap) == (2000, 800, 900)

    def test_cgroup_v1_unlimited_value_is_ignored(self, tmp_path):
        v1 = tmp_path / "memory"
        v1.mkdir()
        (v1 / "memory.limit_in_bytes").write_text("9223372036854771712")
        (v1 / "memory.usage_in_bytes").write_text("1500")
        assert utils._limit_by_cgroup(5000, 4000, 900,
                                      root=str(tmp_path)) == (5000, 4000, 900)

    def test_missing_cgroup_files_keep_host_values(self, tmp_path):
        assert utils._limit_by_cgroup(5000, 4000, 900,
                                      root=str(tmp_path)) == (5000, 4000, 900)

    def test_no_available_figure_assumes_80_percent(self, monkeypatch):
        total = 16 * GIB
        monkeypatch.setattr(utils, "_read_memory",
                            lambda: (total, None, 0))
        info = utils.get_hardware_info()
        assert info["total_ram_gb"] == pytest.approx(16.0)
        assert info["available_ram_gb"] == pytest.approx(12.8, abs=0.01)
