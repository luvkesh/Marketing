"""``mos connector-new <platform>`` (backlog 9.7.1): copy the connector template.

Writes ``src/mos/connectors/<platform>/`` (the connector, its twin and its README) and
``tests/test_<platform>.py`` (the conformance kit and the template's tests) from
``mos.connectors.template``, renamed. Nothing is registered: a connector is added to
``mos.connectors.registry`` only once it is built from the platform's official docs.
"""

import keyword
import re
from dataclasses import dataclass
from pathlib import Path

PLATFORM_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,30}$")
TEMPLATE_FILES = ("__init__.py", "twin.py", "README.md")
TEMPLATE_TEST = "test_connector_template.py"


@dataclass(frozen=True)
class Scaffolded:
    package: Path
    test: Path


def _camel(platform: str) -> str:
    return "".join(part.capitalize() for part in platform.split("_"))


def _title(platform: str) -> str:
    return " ".join(part.capitalize() for part in platform.split("_"))


def rename(text: str, platform: str) -> str:
    """The template's names, swapped for the new platform's."""
    camel, title = _camel(platform), _title(platform)
    for old, new in (
        ("mos.connectors.template", f"mos.connectors.{platform}"),
        ("TemplateConnector", f"{camel}Connector"),
        ("TemplateTwin", f"{camel}Twin"),
        ("Template Analytics", title),
        ("api.template.invalid", f"api.{platform.replace('_', '-')}.invalid"),
        ('PLATFORM = "template"', f'PLATFORM = "{platform}"'),
        ("Connector template (`template`)", f"{title} connector (`{platform}`)"),
    ):
        text = text.replace(old, new)
    return text


def scaffold(platform: str, api_root: Path) -> Scaffolded:
    """Copy the template for ``platform`` under ``api_root`` (apps/api)."""
    if not PLATFORM_PATTERN.fullmatch(platform) or keyword.iskeyword(platform):
        raise ValueError("a platform key is 2-31 lowercase letters, digits or _")
    if platform == "template":
        raise ValueError("'template' is the template itself")
    template = api_root / "src" / "mos" / "connectors" / "template"
    package = api_root / "src" / "mos" / "connectors" / platform
    test_source = api_root / "tests" / TEMPLATE_TEST
    test = api_root / "tests" / f"test_{platform}.py"
    if not template.is_dir() or not test_source.is_file():
        raise ValueError(f"no connector template under {api_root}")
    if package.exists() or test.exists():
        raise ValueError(f"{platform} already exists")
    package.mkdir()
    for name in TEMPLATE_FILES:
        (package / name).write_text(rename((template / name).read_text(), platform))
    test.write_text(rename(test_source.read_text(), platform))
    return Scaffolded(package, test)
