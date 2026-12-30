# Claude Tips Scout — a personal agent that lives on a Fly.io Sprite

**One-liner:** Every day, this agent scours the public web for newly published
Claude tips and workflows, verifies each candidate against its original text,
scores it on a strict 100-point rubric — and only keeps the ones that score
80+. No padding, ever.

Built for **Fly.io Hack-mas 2026**. Runs on a **Sprite**, searches and reads
the web through the **Tavily Sprites connector** (the API key never enters
the Sprite — the gateway attaches it).

## Why this agent exists

This is not a demo invented for the hackathon. It automates a real daily
practice its owner has run by hand: a "tips scout" routine that collects
Muse workflows from public posts, checks them against the original text,
and grades them — concrete steps you can copy (not vibes), verified against
the source (not a search snippet), actually new, and actually useful for
getting more out of Muse. Most days, fewer than five items clear the bar.
Some days, none do. The bar does not move to fill the list — and the agent
inherits that rule in code: **unverified candidates are hard-capped below
the keep threshold.**

## What it does (the loop)

```
search ──▶ dedupe ──▶ fetch full text ──▶ score ──▶ keep >= 80 (max 5) ──▶ digest
(Tavily     (persistent  (verify against   (100-pt    (Markdown file +
connector)  seen-store)   the original)     rubric)    terminal output)
```

- **Search** — via the Tavily connector gateway inside the Sprite. The
  agent discovers the connection through `GET …/v1/gateway/list`, then
  speaks whichever shape that connection offers: MCP `tools/call`
  (`tavily_search` / `tavily_extract`) for the OAuth Tavily MCP connector,
  or REST `/search` / `/extract` for the plain Tavily connector.
- **Dedupe** — a persistent `data/seen.json` on the Sprite's disk, so
  yesterday's finds never come back as "new". (Sprites keep their disk
  across sleeps — that's what makes a *daily* agent natural here.)
- **Verify** — top candidates get their full text extracted (again via the
  connector) and read. Snippet-only candidates cannot pass.
- **Score** — Actionable 35 (numbered steps, commands, code, config) ·
  Verified 25 (full text actually fetched and substantive) · Fresh 20
  (inside the 72-hour window) · Useful 20 (really about using Muse
  better; promo signals get docked).
- **Digest** — printed to the terminal and saved to
  `out/digest-YYYY-MM-DD.md` with per-item score breakdowns and reasons.

## Code layout

```
agent/
  scout.py      pipeline entry point
  sources.py    pluggable sources — Tavily-via-connector first,
                Tavily direct API second, keyless public APIs last
  scoring.py    the 100-point rubric (transparent, evidence-based)
  summarize.py  digest rendering
  config.py     queries, 72h window, threshold 80, max 5
run.sh          cron/automation-friendly wrapper with logs
data/seen.json  dedupe store (created at runtime, persists on the Sprite)
out/            daily digests
```

Zero dependencies: Python 3 standard library only, so it runs on a fresh
Sprite with no install step.

## Verified run (2026-12-30, on the Sprite, through the connector)

The qualifying run went through the Tavily MCP connector — the run log's
source line reads `search source: tavily-connector`, not the keyless
fallback. It saw **30 candidates, fetched and verified 16 full texts, and
kept 5** at 86/100 each; the other 25 did not clear the bar. No card was
bound and no API key ever entered the Sprite.

## Run it locally (no account, no key)

```bash
python3 agent/scout.py
```

Without a connector or API key it falls back to keyless public sources
(Hacker News Algolia API, dev.to public API, Google News RSS), so the full
fetch → verify → score → digest loop still runs end-to-end.

## Deploy to a Sprite (the user's steps)

1. **Sign up / log in** (account holder only):
   ```bash
   curl -L https://fly.io/install.sh | sh   # install flyctl
   fly auth login
   ```
   The Free plan is enough — see "Cost" below. (Free plan's monthly $5
   usage credit needs a card on file; there is also a $1 no-card trial.)
2. **Create the Sprite:**
   ```bash
   fly sprites create claude-tips-scout
   ```
3. **Copy this project in** (from your machine, via the console or exec):
   ```bash
   fly sprites console -s claude-tips-scout
   # inside the Sprite:
   git clone <CODE_REPO_URL> scout && cd scout
   ```
   (Or upload with `fly sprites exec -s claude-tips-scout --file …`.)
4. **Connect Tavily** (dashboard, account holder only):
   - Fly.io dashboard → your org → **Connectors** → **Add connection** →
     **Tavily MCP** (OAuth sign-in, no API key to paste) — or the Tavily
     connector with your own Tavily API key.
   - On the connector's detail page, grant access to the Sprite
     (Access Configuration → name prefix `claude-tips-` or the label you
     set — connectors are deny-by-default until you do).
   - Sanity-check from inside the Sprite:
     ```bash
     fly sprites connectors list
     sprite-env connectors find tavily        # Sprites 2
     ```
5. **Run it:**
   ```bash
   fly sprites exec -s claude-tips-scout -- python3 ~/scout/agent/scout.py
   ```
   The agent discovers the Tavily connection through the gateway list
   endpoint automatically — no key, token, or gateway URL in the code.
6. **Make it daily** — either a Sprite Automation (cron: wake + exec
   `~/scout/run.sh`) or plain cron inside the Sprite. The seen-store on
   the persistent disk keeps digests cumulative and duplicate-free.

## Cost

Free plan includes $5 of usage per month; Sprites bill only while active
($0.0385/vCPU-hour, $0.021875/GB-hour, storage from $0.02/GB-month cold).
This agent wakes for a couple of minutes a day and stores kilobytes —
its monthly compute is a few cents at most. The plan is more than enough.

## Demo script (for the recording)

1. *(Terminal, inside the Sprite console)* Say: "This is my tips scout.
   It lives on this Sprite and does a job I used to do by hand every day."
2. Run: `python3 agent/scout.py` — narrate the stderr lines: which source
   answered (the Tavily connector), how many candidates came in.
3. Show the digest: point at one kept item — "86 out of 100: it has
   copy-paste steps, I fetched and verified the full text, it was
   published today."
4. Point at what is *not* there: "Everything under 80 is gone. If nothing
   clears the bar, the digest says so — the agent would rather send
   nothing than send filler."
5. Show `data/seen.json`: "It remembers what it has already seen, on the
   Sprite's persistent disk, so tomorrow's run starts where today's ended."
6. Close: "One connector, one Sprite, zero API keys on the box — the
   gateway holds the key, the agent just does the work."

## Notes & honest limits

- X/Twitter has no keyless public search API, so X posts are reached
  through Tavily's index (via the connector) rather than scraped directly.
  The source layer is one class — swap or add sources in `sources.py`.
- Scoring is transparent heuristics over the fetched text, not an LLM
  judge: every point in the digest can be traced to evidence in the item.
- Research notes with official-doc citations: see `RESEARCH.md`.
