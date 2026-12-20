from dataclasses import replace
from types import SimpleNamespace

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


def test_new_year_feature_items_resolve_with_run_items(monkeypatch) -> None:
    runs = registry.discover("tests.seasons.fake_runs")
    demo = runs["demo_1"]
    declared = demo.items[0]
    feature = replace(declared, key=f"{declared.key}_feature")
    duplicate = replace(declared, look="feature alternative")
    new_year = replace(demo, run_id="newyear_1")
    provider = "nani_pix_bot.seasons.ny27_social_items"
    monkeypatch.setattr(registry, "all_runs", lambda: {**runs, new_year.run_id: new_year})
    monkeypatch.setattr(registry, "find_spec", lambda name: object() if name == provider else None)
    monkeypatch.setattr(
        registry.importlib,
        "import_module",
        lambda _name: SimpleNamespace(social_items=lambda: (feature, duplicate)),
    )

    registry.all_items.cache_clear()
    try:
        assert registry.all_items()[f"newyear_1/{feature.key}"].item == feature
        assert registry.all_items()[f"newyear_1/{declared.key}"].item == declared
        assert f"demo_1/{feature.key}" not in registry.all_items()
    finally:
        registry.all_items.cache_clear()
