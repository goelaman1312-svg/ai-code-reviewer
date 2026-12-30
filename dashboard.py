"""The /dashboard page: a simple view of what the bot has been doing.

The page is PUBLIC, so it shows only counts, repository names and PR numbers. It never
shows review text or error messages, which could contain someone's code.
"""
from datetime import datetime, timedelta
from html import escape

from sqlalchemy import func

from db import Review, ReviewJob, SessionLocal

DAYS_SHOWN = 7
QUEUE_STATES = ("waiting", "running", "done", "failed")


def collect_data() -> dict:
    """Read the numbers from the database. Times in the database are UTC."""
    today = datetime.utcnow().date()
    first_day = today - timedelta(days=DAYS_SHOWN - 1)
    with SessionLocal() as session:
        total = session.query(func.count(Review.id)).scalar()
        files = session.query(func.coalesce(func.sum(Review.files_count), 0)).scalar()
        recent = session.query(Review.created_at).filter(
            Review.created_at >= datetime.combine(first_day, datetime.min.time())).all()
        latest = session.query(Review).order_by(Review.created_at.desc(), Review.id.desc()).limit(10).all()
        queue = dict(session.query(ReviewJob.status, func.count(ReviewJob.id)).group_by(ReviewJob.status).all())

        per_day = {first_day + timedelta(days=i): 0 for i in range(DAYS_SHOWN)}
        for (created_at,) in recent:
            day = created_at.date()
            if day in per_day:
                per_day[day] += 1

        return {
            "total_reviews": total,
            "total_files": int(files),
            "per_day": per_day,
            "latest": [(r.repo_name, r.pr_number, r.files_count, r.created_at) for r in latest],
            "queue": {state: queue.get(state, 0) for state in QUEUE_STATES},
        }


STYLE = """
body { font-family: system-ui, sans-serif; max-width: 760px; margin: 0 auto; padding: 24px 16px;
       background: #0d1117; color: #e6edf3; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 12px; }
.card { border: 1px solid #30363d; border-radius: 8px; padding: 12px 16px; }
.card b { display: block; font-size: 28px; }
.bad { border-color: #f85149; color: #f85149; }
table { width: 100%; border-collapse: collapse; }
td, th { text-align: left; padding: 6px; border-bottom: 1px solid #30363d; }
.bar { background: #2f81f7; height: 12px; border-radius: 3px; }
"""


def card(label: str, number: int, bad: bool = False) -> str:
    css = "card bad" if bad else "card"
    return f'<div class="{css}"><b>{number}</b>{label}</div>'


def render(data: dict) -> str:
    queue = data["queue"]
    cards = card("reviews", data["total_reviews"]) + card("files reviewed", data["total_files"])
    cards += card("waiting", queue["waiting"]) + card("running", queue["running"])
    cards += card("failed", queue["failed"], bad=queue["failed"] > 0)

    most = max(data["per_day"].values()) or 1
    days = "".join(
        f'<tr><td>{day:%d %b}</td><td>{count}</td>'
        f'<td style="width:70%"><div class="bar" style="width:{100 * count / most:.0f}%"></div></td></tr>'
        for day, count in data["per_day"].items())

    # escape(): a name from outside must be shown as text, never run as part of the page.
    latest = "".join(
        f"<tr><td>{escape(str(repo))}</td><td>#{int(pr)}</td><td>{files}</td><td>{at:%d %b %H:%M}</td></tr>"
        for repo, pr, files, at in data["latest"]) or '<tr><td colspan="4">No reviews yet.</td></tr>'

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AI Code Reviewer dashboard</title><style>{STYLE}</style></head>
<body>
<h1>🤖 AI Code Reviewer</h1>
<div class="cards">{cards}</div>
<h2>Latest reviews</h2>
<table><tr><th>Repository</th><th>PR</th><th>Files</th><th>When (UTC)</th></tr>{latest}</table>
<h2>Reviews in the last {DAYS_SHOWN} days</h2>
<table>{days}</table>
</body></html>"""
