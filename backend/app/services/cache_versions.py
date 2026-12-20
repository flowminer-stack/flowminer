"""
Cache keys for results that more than one page shows.

Bump a version when the numbers or the wording of a result change, so
cached copies from the old code are not served after an upgrade. Results
built from other results take their key from these constants, so bumping
the insights or bottleneck version also drops the Ask AI panel's cards
(the cards once showed retracted findings for 12 hours after a fix).
"""

INSIGHTS_VERSION = 4
BOTTLENECKS_VERSION = 4
REWORK_VERSION = 3

INSIGHTS_CACHE_KEY = f"insights_v{INSIGHTS_VERSION}"
BOTTLENECKS_CACHE_KEY = f"bottlenecks_v{BOTTLENECKS_VERSION}"
REWORK_CACHE_KEY = f"rework_v{REWORK_VERSION}"

# Step roles (rule 4 in app.services.evidence_rules) change rework,
# bottlenecks, findings and Blueprint. Every per-log cache key also carries a
# hash of the log's step roles (app.api._mining_deps._scope_params), so a
# settings change recomputes without a version bump.

# The Ask AI panel's suggestions and "Top findings" cards summarise the
# insights, which read the bottleneck result.
CHAT_SUGGESTIONS_CACHE_KEY = f"chat_suggestions__{INSIGHTS_CACHE_KEY}__{BOTTLENECKS_CACHE_KEY}"
