import pytest

from nani_pix_bot.seasons import registry
from nani_pix_bot.seasons.definition import SeasonRun


def test_discover_finds_every_run_module_by_its_id() -> None:
    runs = registry.discover("tests.seasons.fake_runs")
    assert list(runs) == ["demo_1", "demo_2", "demo_3"]
    assert isinstance(runs["demo_1"], SeasonRun)


def test_run_name_falls_back_to_english() -> None:
    run = registry.discover("tests.seasons.fake_runs")["demo_1"]
    assert run.name("RU") == "Демо-сезон"
    assert run.name("DE") == "Demo Season"


def test_a_module_whose_run_id_differs_from_its_name_is_rejected(tmp_path, monkeypatch) -> None:
    pkg = tmp_path / "bad_runs"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "wrong_1.py").write_text("from tests.seasons.fake_runs.demo_1 import RUN\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    with pytest.raises(registry.RunModuleError, match="must equal the module name"):
        registry.discover("bad_runs")


def test_a_run_with_an_invalid_pass_is_rejected(tmp_path, monkeypatch) -> None:
    pkg = tmp_path / "bad_pass_runs"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "bad_pass_1.py").write_text(
        "from dataclasses import replace\n"
        "from nani_pix_bot.seasons.definition import Tier\n"
        "from tests.seasons.fake_runs.demo_1 import RUN as DEMO\n"
        "RUN = replace(DEMO, run_id='bad_pass_1', tiers=(Tier(0),))\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    with pytest.raises(registry.RunModuleError, match="invalid season run"):
        registry.discover("bad_pass_runs")


def test_get_reads_the_shipped_registry(monkeypatch) -> None:
    runs = registry.discover("tests.seasons.fake_runs")
    monkeypatch.setattr(registry, "all_runs", lambda: runs)
    assert registry.get("demo_1") is runs["demo_1"]
    assert registry.get("nope") is None


def test_every_shipped_run_module_loads() -> None:
    registry.all_runs.cache_clear()
    registry.all_runs()  # raises RunModuleError on a broken module


def test_new_year_feature_items_resolve_with_run_items() -> None:
    run = registry.get("newyear_1")
    assert run is not None
    registry.all_items.cache_clear()
    declared = {item.key: item for item in run.items}
    for key in ("name_flair.mandarin", "host_transition.film_strip", "pet_accessory.beret"):
        item_id = f"{run.run_id}/{key}"
        assert registry.item(item_id) == registry.ResolvedItem(item_id, run, declared[key])
