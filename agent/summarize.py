"""Render the digest: terminal-friendly text + a Markdown file."""

from datetime import datetime, timezone


def render(kept, stats, source_label, when=None):
    when = when or datetime.now(timezone.utc)
    day = when.strftime("%Y-%m-%d")
    lines = [
        f"# Claude Tips Scout — digest {day}",
        "",
        f"Source: {source_label} · candidates seen: {stats['seen']} · "
        f"full-text verified: {stats['verified']} · kept (>=80): {len(kept)}",
        "",
    ]
    if not kept:
        lines.append("Nothing cleared the 80-point bar today. "
                     "The bar does not move to fill the list.")
    for i, (cand, total, brk, reasons) in enumerate(kept, 1):
        lines += [
            f"## {i}. {cand['title']} — {total}/100",
            f"- Link: {cand['url']}",
            f"- Scores: actionable {brk['actionable']}/35 · "
            f"verified {brk['verified']}/25 · fresh {brk['fresh']}/20 · "
            f"useful {brk['useful']}/20",
            f"- Why: {'; '.join(reasons) if reasons else 'solid across the rubric'}",
            f"- Peek: {(cand.get('snippet') or '')[:220].strip()}",
            "",
        ]
    return "\n".join(lines)
