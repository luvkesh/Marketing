"""The action names a digest or an alert prints are the app's own (t4-5): the API's list
(``mos.governance.approvals.ACTION_NAMES``) equals the web's (apps/web/lib/names.ts)."""

import re
from pathlib import Path

from mos.governance import approvals

NAMES_TS = Path(__file__).resolve().parents[2] / "web" / "lib" / "names.ts"


def _web_names() -> dict[str, str]:
    text = NAMES_TS.read_text(encoding="utf-8")
    block = text[text.index("export const ACTION_NAMES") :]
    block = block[: block.index("};")]
    return dict(re.findall(r'^\s*"([^"]+)": "([^"]+)",$', block, re.M))


def test_the_api_names_every_action_as_the_web_does() -> None:
    web = _web_names()
    assert len(web) > 20
    assert web == approvals.ACTION_NAMES


def test_actions_once_missing_read_in_words_not_keys() -> None:
    assert approvals.action_label("website.sitemap_submit") == "Send your sitemap to search engines"
    assert approvals.action_label("calendar.revise_future") == "Change planned calendar entries"
    assert approvals.action_label("whatsapp.template_submit") == (
        "Submit a WhatsApp template for Meta's review"
    )
