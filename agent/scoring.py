"""Scoring rubric — the same 100-point scale as the human practice
this agent automates. Four dimensions, each scored from evidence in the
candidate's own text (never from popularity numbers):

  Actionable   0-35  concrete, copy-able steps: numbered steps, commands,
                     code blocks, exact settings, named tools.
  Verified     0-25  we fetched the full original text (not just a
                     snippet) and it is substantive, not a promo blurb.
  Fresh        0-20  published inside the lookback window; newer = more.
  Useful       0-20  actually about using Muse better: workflows,
                     skills, prompts, automation, integrations.

Candidates whose full text could not be fetched are capped below the
keep threshold — unverified never gets recommended. That is the rule
the human runs by, so the agent runs by it too.
"""

import re
from datetime import datetime, timezone

from config import LOOKBACK_HOURS, SCORE_THRESHOLD

_STEP_WORDS = re.compile(
    r"(step\s*\d|ステップ|手順|步骤|first,|then,|finally,|run:|"
    r"install|設定|使い方)", re.I)
_CODE_HINTS = re.compile(r"(```|--|pip |npm |curl |\$ |def |function|"
                         r"\.json|\.md|settings|config)", re.I)
_CLAUDE_TERMS = re.compile(
    r"(Muse|claude code|anthropic|スキル|skill|workflow|prompt|"
    r"automat|agent|プロンプト|自動化)", re.I)
_PROMO = re.compile(r"(buy now|limited offer|discount code|giveaway|"
                    r"空投|抽奖|返利)", re.I)


def _parse_date(s):
    if not s:
        return None
    for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%Y-%m-%dT%H:%M:%S%z",
                "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%d"):
        try:
            d = datetime.strptime(s.replace("Z", "+0000"), fmt)
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def score_candidate(cand, fulltext, now=None):
    """cand: search result dict. fulltext: str or '' if fetch failed.
    Returns (total, breakdown dict, reasons list)."""
    now = now or datetime.now(timezone.utc)
    text = (fulltext or "") + "\n" + (cand.get("snippet") or "")
    reasons = []

    # --- Actionable (0-35) -------------------------------------------------
    act = 0
    n_steps = len(re.findall(r"(?m)^\s*\d+[.)、]", fulltext or ""))
    if n_steps >= 3:
        act += 14
        reasons.append(f"{n_steps} numbered steps")
    elif n_steps >= 1:
        act += 7
    if _STEP_WORDS.search(text):
        act += 7
    if _CODE_HINTS.search(fulltext or ""):
        act += 9
        reasons.append("includes commands/code/config")
    if len(fulltext or "") > 2500:
        act += 5
    act = min(act, 35)

    # --- Verified (0-25) ----------------------------------------------------
    ver = 0
    if fulltext and len(fulltext) >= 800:
        ver = 20
        reasons.append("full text fetched and verified")
        if len(fulltext) >= 3000:
            ver = 25
    elif fulltext:
        ver = 10
        reasons.append("full text fetched but thin")
    else:
        reasons.append("UNVERIFIED: full text not fetched")

    # --- Fresh (0-20) --------------------------------------------------------
    fresh = 6  # unknown date: neutral-low
    d = _parse_date(cand.get("published", ""))
    if d:
        age_h = (now - d).total_seconds() / 3600
        if age_h <= 24:
            fresh = 20
        elif age_h <= LOOKBACK_HOURS:
            fresh = 14
        elif age_h <= LOOKBACK_HOURS * 4:
            fresh = 8
        else:
            fresh = 3
        reasons.append(f"published {d.date().isoformat()}")

    # --- Useful (0-20) -------------------------------------------------------
    hits = len(_CLAUDE_TERMS.findall(text))
    use = min(20, 6 + hits * 2)
    if _PROMO.search(text):
        use = max(0, use - 10)
        reasons.append("promo signals, usefulness docked")

    total = act + ver + fresh + use
    if not fulltext:
        total = min(total, SCORE_THRESHOLD - 1)  # unverified never passes
    return total, {"actionable": act, "verified": ver, "fresh": fresh,
                   "useful": use}, reasons
