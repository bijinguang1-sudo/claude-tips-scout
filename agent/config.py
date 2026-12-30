"""Claude Tips Scout — configuration.

The scout mirrors a real daily practice: collect newly published Claude
tips / workflows from public sources, verify them against the original
text, score them on a 100-point rubric, and keep only the ones >= 80.
"""

QUERIES = [
    "Muse tips workflow",
    "Claude Code skills automation tips",
    "Muse prompt workflow guide",
    "Muse 活用 スキル",
    "Muse 新機能",
]

# Only content published within this window counts as "new" (hours).
LOOKBACK_HOURS = 72

# The house rule: never pad the list. Fewer than MAX_KEEP is fine.
SCORE_THRESHOLD = 80
MAX_KEEP = 5

# How many search results to pull per query, and how many candidates
# get their full text fetched for verification.
RESULTS_PER_QUERY = 6
MAX_FULLTEXT = 18

USER_AGENT = "claude-tips-scout/1.0 (Hack-mas 2026 personal agent)"
HTTP_TIMEOUT = 20
