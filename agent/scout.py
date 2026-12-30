#!/usr/bin/env python3
"""Claude Tips Scout — a personal agent for Fly.io Hack-mas 2026.

Pipeline: search public sources -> dedupe (persistent seen-store) ->
fetch full text to verify -> score on a 100-point rubric -> keep only
>= 80 (max 5) -> print + save a Markdown digest.

Run it anywhere:  python3 scout.py
On a Sprite it reaches Tavily through the Sprites connector gateway;
locally it falls back to a Tavily API key, then to a keyless source.
"""

import hashlib
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import (LOOKBACK_HOURS, MAX_FULLTEXT, MAX_KEEP, QUERIES,
                    RESULTS_PER_QUERY, SCORE_THRESHOLD)
from scoring import score_candidate
from sources import pick_source
from summarize import render

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEEN_PATH = os.path.join(ROOT, "data", "seen.json")
OUT_DIR = os.path.join(ROOT, "out")


def url_key(url):
    return hashlib.sha256(url.strip().lower().encode()).hexdigest()[:16]


def load_seen():
    try:
        with open(SEEN_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_seen(seen):
    os.makedirs(os.path.dirname(SEEN_PATH), exist_ok=True)
    with open(SEEN_PATH, "w", encoding="utf-8") as f:
        json.dump(seen, f, ensure_ascii=False, indent=1)


def main():
    source, label = pick_source()
    print(f"[scout] search source: {label}", file=sys.stderr)

    seen = load_seen()
    candidates, by_url = [], {}
    for q in QUERIES:
        try:
            results = source.search(q, RESULTS_PER_QUERY)
        except Exception as e:
            print(f"[scout] query failed ({q}): {e}", file=sys.stderr)
            continue
        for r in results:
            u = (r.get("url") or "").strip()
            if not u or url_key(u) in seen or u in by_url:
                continue
            by_url[u] = r
            candidates.append(r)
    print(f"[scout] {len(candidates)} new candidates", file=sys.stderr)

    # Verify: fetch full text for the top candidates (extract via the
    # same source when it supports it — on a Sprite that means the
    # Tavily connector does the extraction too).
    urls = [c["url"] for c in candidates[:MAX_FULLTEXT]]
    texts = {}
    if urls:
        try:
            texts = source.extract(urls)
        except Exception as e:
            print(f"[scout] bulk extract failed: {e}", file=sys.stderr)
            for u in urls:
                try:
                    texts.update(source.extract([u]))
                except Exception:
                    texts[u] = ""

    scored, verified = [], 0
    for c in candidates:
        ft = texts.get(c["url"], "")
        if ft:
            verified += 1
        total, brk, reasons = score_candidate(c, ft)
        scored.append((c, total, brk, reasons))
        seen[url_key(c["url"])] = {
            "url": c["url"], "title": c["title"], "score": total,
            "at": datetime.now(timezone.utc).isoformat(),
        }
    save_seen(seen)

    scored.sort(key=lambda x: x[1], reverse=True)
    kept = [s for s in scored if s[1] >= SCORE_THRESHOLD][:MAX_KEEP]
    stats = {"seen": len(candidates), "verified": verified}
    digest = render(kept, stats, label)

    os.makedirs(OUT_DIR, exist_ok=True)
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    path = os.path.join(OUT_DIR, f"digest-{day}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(digest)
    print(digest)
    print(f"\n[scout] digest saved to {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
