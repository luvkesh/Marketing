"""Empties the practice platforms (simulated ads, email, WhatsApp, websites, social), so what one
recording or browser test did there does not show in the next.

The twins share their state between processes through Redis (mos.connectors.simulated.shared),
by platform and account ID, and the films all use the same account IDs: without this, a
business made for one film found the ad campaigns of the films recorded before it in its own ad
account, and their spend in its budgets. Used by tools/video/record.mjs before each film. Test
data only; it is not part of the product.

    uv run python -m tests.e2e_fresh_twins
"""

import json
import sys

from mos.connectors import registry
from mos.connectors.simulated import shared

if __name__ == "__main__":
    # This process has just started, so its twins are as they were made.
    done = shared.start_over(registry.connectors().values()) if shared.enabled() else []
    sys.stdout.write(json.dumps(done) + "\n")
