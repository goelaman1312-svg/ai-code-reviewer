import os
from datetime import datetime
from dotenv import load_dotenv
from sqlalchemy import create_engine, text, Column, Integer, String, Text, DateTime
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