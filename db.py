import os
from datetime import datetime
from dotenv import load_dotenv
from sqlalchemy import create_engine, text, Column, Integer, String, Text, DateTime, UniqueConstraint
from sqlalchemy.orm import declarative_base, sessionmaker

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL").replace(
    "postgresql://", "postgresql+psycopg://", 1
)

engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_recycle=300)
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()


class Review(Base):
    __tablename__ = "reviews"

    id = Column(Integer, primary_key=True)
    repo_name = Column(String)
    pr_number = Column(Integer)
    files_count = Column(Integer)
    review_text = Column(Text)
    # The commit that was reviewed. Together with repo_name and pr_number it tells us
    # "this exact version of this PR was already reviewed". Empty (NULL) for reviews
    # saved before this column existed, and for reviews where the AI failed.
    head_sha = Column(String, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class ReviewJob(Base):
    """One entry in the review queue (see jobs.py). The unique rule means the same
    commit of the same PR can never be queued twice."""
    __tablename__ = "review_jobs"
    __table_args__ = (UniqueConstraint("repo_name", "pr_number", "head_sha", name="uq_review_job_commit"),)

    id = Column(Integer, primary_key=True)
    repo_name = Column(String, nullable=False)
    pr_number = Column(Integer, nullable=False)
    head_sha = Column(String, nullable=False)
    status = Column(String, nullable=False, default="waiting", index=True)  # waiting/running/done/failed
    attempts = Column(Integer, nullable=False, default=0)
    last_error = Column(Text)
    run_after = Column(DateTime, nullable=False, default=datetime.utcnow)  # do not start before this
    created_at = Column(DateTime, default=datetime.utcnow)
    started_at = Column(DateTime)
    finished_at = Column(DateTime)


Base.metadata.create_all(engine)


def _add_missing_columns():
    """create_all() makes new tables but never changes a table that already exists.
    The live database was created before head_sha existed, so add the column by hand.
    Both statements are safe to run on every start: they do nothing if already applied."""
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE reviews ADD COLUMN IF NOT EXISTS head_sha VARCHAR"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_reviews_head_sha ON reviews (head_sha)"))


_add_missing_columns()