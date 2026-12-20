"""Public interface of ``mos.notices`` for the HTTP layer: a person's own WhatsApp number
for their notices (backlog I.1.4)."""

from mos.notices.models import NoticePhone
from mos.notices.phone import masked, mine, remove, save

__all__ = ["NoticePhone", "masked", "mine", "remove", "save"]
