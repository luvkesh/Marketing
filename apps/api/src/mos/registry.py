"""Imports every ORM model so ``Base.metadata`` is complete (Alembic, tests)."""

from mos.academy import models as academy_models
from mos.ads import models as ads_models
from mos.advocacy import models as advocacy_models
from mos.agents import models as agents_models
from mos.ai_search import models as ai_search_models
from mos.alerts import models as alerts_models
from mos.assistant import models as assistant_models
from mos.audience import models as audience_models
from mos.audit import models as audit_models
from mos.billing import models as billing_models
from mos.brand import models as brand_models
from mos.brand_safety import models as brand_safety_models
from mos.budget import models as budget_models
from mos.budget_planner import models as budget_planner_models
from mos.catalog import models as catalog_models
from mos.commerce import models as commerce_models
from mos.community import assistant_models as community_assistant_models
from mos.community import fan_photo_models as community_fan_photo_models
from mos.community import first_hello_models as community_first_hello_models
from mos.community import mention_models as community_mention_models
from mos.community import models as community_models
from mos.competitors import models as competitors_models
from mos.contacts import models as contacts_models
from mos.creative import clip_mine_models as creative_clip_mine_models
from mos.creative import models as creative_models
from mos.creative import video_maker_models as creative_video_maker_models
from mos.creative import video_models as creative_video_models
from mos.creators import models as creators_models
from mos.customers import models as customers_models
from mos.data_rights import models as data_rights_models
from mos.email import models as email_models
from mos.experiments import models as experiments_models
from mos.giveaways import models as giveaways_models
from mos.governance import models as governance_models
from mos.iam import models as iam_models
from mos.integrations import meta_webhook_models as integrations_meta_webhook_models
from mos.integrations import models as integrations_models
from mos.knowledge import models as knowledge_models
from mos.languages import models as languages_models
from mos.leads import booking_models as leads_booking_models
from mos.leads import hunter_models as leads_hunter_models
from mos.leads import models as leads_models
from mos.learnings import models as learnings_models
from mos.listing import models as listing_models
from mos.map_grid import models as map_grid_models
from mos.marketing_review import models as marketing_review_models
from mos.measurement import models as measurement_models
from mos.model_gateway import models as model_gateway_models
from mos.notices import models as notices_models
from mos.objectives import models as objectives_models
from mos.opportunities import models as opportunities_models
from mos.optimization import models as optimization_models
from mos.outbox import models as outbox_models
from mos.page_tests import models as page_tests_models
from mos.paylinks import models as paylinks_models
from mos.planning import models as planning_models
from mos.plans import models as plans_models
from mos.praise import models as praise_models
from mos.publishing import models as publishing_models
from mos.quizzes import models as quizzes_models
from mos.radar import models as radar_models
from mos.recovery import models as recovery_models
from mos.reports import models as reports_models
from mos.reputation import models as reputation_models
from mos.research import models as research_models
from mos.review_asks import models as review_asks_models
from mos.scheduled_tasks import models as scheduled_tasks_models
from mos.seasons import models as seasons_models
from mos.tenancy import models as tenancy_models
from mos.vault import models as vault_models
from mos.video import models as video_models
from mos.voc import models as voc_models
from mos.website import models as website_models
from mos.whatsapp import models as whatsapp_models
from mos.workflow import models as workflow_models

__all__ = [
    "academy_models",
    "ads_models",
    "advocacy_models",
    "agents_models",
    "ai_search_models",
    "alerts_models",
    "assistant_models",
    "audience_models",
    "audit_models",
    "billing_models",
    "brand_models",
    "brand_safety_models",
    "budget_models",
    "budget_planner_models",
    "catalog_models",
    "commerce_models",
    "community_assistant_models",
    "community_fan_photo_models",
    "community_first_hello_models",
    "community_mention_models",
    "community_models",
    "competitors_models",
    "contacts_models",
    "creative_clip_mine_models",
    "creative_models",
    "creative_video_maker_models",
    "creative_video_models",
    "creators_models",
    "customers_models",
    "data_rights_models",
    "email_models",
    "experiments_models",
    "giveaways_models",
    "governance_models",
    "iam_models",
    "integrations_meta_webhook_models",
    "integrations_models",
    "knowledge_models",
    "languages_models",
    "leads_booking_models",
    "leads_hunter_models",
    "leads_models",
    "learnings_models",
    "listing_models",
    "map_grid_models",
    "marketing_review_models",
    "measurement_models",
    "model_gateway_models",
    "notices_models",
    "objectives_models",
    "opportunities_models",
    "optimization_models",
    "outbox_models",
    "page_tests_models",
    "paylinks_models",
    "planning_models",
    "plans_models",
    "praise_models",
    "publishing_models",
    "quizzes_models",
    "radar_models",
    "recovery_models",
    "reports_models",
    "reputation_models",
    "research_models",
    "review_asks_models",
    "scheduled_tasks_models",
    "seasons_models",
    "tenancy_models",
    "vault_models",
    "video_models",
    "voc_models",
    "website_models",
    "whatsapp_models",
    "workflow_models",
]
