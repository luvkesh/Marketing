"""``mos connector-new`` (backlog 9.7.1): a scaffolded connector passes the kit as copied."""

import importlib.util
import shutil
import sys
from pathlib import Path
from types import ModuleType

import pytest

from mos.connectors.scaffold import scaffold
from tests.connector_conformance import check_profile, check_sync, recent_window

API_ROOT = Path(__file__).resolve().parents[1]


def _copy_template(tmp_path: Path) -> Path:
    root = tmp_path / "api"
    shutil.copytree(
        API_ROOT / "src" / "mos" / "connectors" / "template",
        root / "src" / "mos" / "connectors" / "template",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    (root / "tests").mkdir()
    shutil.copy(API_ROOT / "tests" / "test_connector_template.py", root / "tests")
    return root


def _load(name: str, path: Path, package: Path | None = None) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        name, path, submodule_search_locations=[str(package)] if package else None
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


async def test_a_scaffolded_connector_passes_the_kit(tmp_path: Path) -> None:
    root = _copy_template(tmp_path)
    made = scaffold("acme_stats", root)
    assert made.package == root / "src" / "mos" / "connectors" / "acme_stats"
    source = (made.package / "__init__.py").read_text()
    assert 'PLATFORM = "acme_stats"' in source
    assert "class AcmeStatsConnector" in source
    assert "TemplateConnector" not in source
    test_source = made.test.read_text()
    assert "from mos.connectors.acme_stats import" in test_source
    assert "AcmeStatsTwin" in test_source
    compile(test_source, str(made.test), "exec")
    try:
        package = _load("mos.connectors.acme_stats", made.package / "__init__.py", made.package)
        twin = _load("mos.connectors.acme_stats.twin", made.package / "twin.py")
        c = package.AcmeStatsConnector(twin.AcmeStatsTwin().client())
        check_profile(c)
        window = recent_window()
        account = __import__("tests.test_connector_template", fromlist=["account"]).account()
        check_sync(await c.sync(account, package.DAILY, window), c, window)
    finally:
        sys.modules.pop("mos.connectors.acme_stats", None)
        sys.modules.pop("mos.connectors.acme_stats.twin", None)


@pytest.mark.parametrize("platform", ["Acme", "1acme", "a", "class", "template", "acme-stats"])
def test_bad_platform_keys_are_refused(tmp_path: Path, platform: str) -> None:
    root = _copy_template(tmp_path)
    with pytest.raises(ValueError, match=r"platform key|template itself"):
        scaffold(platform, root)


def test_an_existing_connector_is_never_overwritten(tmp_path: Path) -> None:
    root = _copy_template(tmp_path)
    scaffold("acme", root)
    with pytest.raises(ValueError, match="already exists"):
        scaffold("acme", root)
