"""Database tables (SQLAlchemy) and session setup. docs/schema.sql is generated from this file."""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(moment: datetime) -> str:
    """Format a stored time as ISO 8601. SQLite drops the timezone, but all times are UTC."""
    return moment.replace(tzinfo=timezone.utc).isoformat(timespec="seconds")


class Base(DeclarativeBase):
    pass


class User(Base):
    """One registered person. Only a salted hash of the password is stored."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(254), unique=True)  # Always stored in lower case.
    password_hash: Mapped[str] = mapped_column(String(255))

    analyses: Mapped[list["Analysis"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Analysis(Base):
    """One analysed job posting, visible only to the user who submitted it."""

    __tablename__ = "analyses"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    url: Mapped[str | None] = mapped_column(String(2048))
    text_source: Mapped[str] = mapped_column(String(20))
    analyzed_text: Mapped[str] = mapped_column(Text, default="")
    prediction_json: Mapped[str] = mapped_column(Text)
    prediction_label: Mapped[str | None] = mapped_column(String(10))
    probability_fake: Mapped[float | None] = mapped_column(Float)
    confidence: Mapped[float | None] = mapped_column(Float)
    risk_level: Mapped[str] = mapped_column(String(20))
    risk_score: Mapped[float] = mapped_column(Float)
    risk_json: Mapped[str] = mapped_column(Text)
    has_high_severity: Mapped[bool] = mapped_column(Boolean, default=False)

    user: Mapped[User] = relationship(back_populates="analyses")
    checks: Mapped[list["CheckResult"]] = relationship(back_populates="analysis", cascade="all, delete-orphan", order_by="CheckResult.id")
    searches: Mapped[list["SkillSearch"]] = relationship(back_populates="analysis", cascade="all, delete-orphan")


class CheckResult(Base):
    """One verification check belonging to an analysis."""

    __tablename__ = "check_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    analysis_id: Mapped[int] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), index=True)
    check_name: Mapped[str] = mapped_column(String(50))
    status: Mapped[str] = mapped_column(String(12))
    details: Mapped[str] = mapped_column(Text)
    evidence_json: Mapped[str] = mapped_column(Text)

    analysis: Mapped[Analysis] = relationship(back_populates="checks")


class SkillSearch(Base):
    """One request for recommendations, including ones that were withheld."""

    __tablename__ = "skill_searches"

    id: Mapped[int] = mapped_column(primary_key=True)
    analysis_id: Mapped[int] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    skills_json: Mapped[str] = mapped_column(Text)
    data_mode: Mapped[str | None] = mapped_column(String(20))
    withheld_reason: Mapped[str | None] = mapped_column(Text)

    analysis: Mapped[Analysis] = relationship(back_populates="searches")
    recommendations: Mapped[list["Recommendation"]] = relationship(back_populates="search", cascade="all, delete-orphan", order_by="Recommendation.id")


class Recommendation(Base):
    """One verified job listing returned for a skill search."""

    __tablename__ = "recommendations"

    id: Mapped[int] = mapped_column(primary_key=True)
    search_id: Mapped[int] = mapped_column(ForeignKey("skill_searches.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    company: Mapped[str] = mapped_column(String(300))
    source: Mapped[str] = mapped_column(String(50))
    apply_url: Mapped[str] = mapped_column(String(2048))
    link_label: Mapped[str] = mapped_column(String(100))
    match_percent: Mapped[float] = mapped_column(Float)
    similarity: Mapped[float] = mapped_column(Float)
    rank: Mapped[int] = mapped_column(Integer)
    payload_json: Mapped[str] = mapped_column(Text)

    search: Mapped[SkillSearch] = relationship(back_populates="recommendations")


@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(connection, _record):
    """SQLite ignores foreign keys unless this is switched on for each connection."""
    if connection.__class__.__module__.startswith("sqlite3"):
        connection.execute("PRAGMA foreign_keys=ON")


_session_factory = None


def init_db(database_url: str) -> None:
    """Connect to the database and create any missing tables."""
    global _session_factory
    engine = create_engine(database_url, future=True)
    Base.metadata.create_all(engine)
    _session_factory = sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def session_scope():
    """Open a session, commit on success, and roll back on any error."""
    session = _session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_owned_analysis(session, analysis_id: int, user_id: int) -> Analysis | None:
    """Fetch an analysis only if this user owns it. Every lookup by id goes through here."""
    return session.scalar(select(Analysis).where(Analysis.id == analysis_id, Analysis.user_id == user_id))


def save_analysis(session, result: dict, user_id: int) -> Analysis:
    """Store the output of services.analyzer.analyze() for one user."""
    prediction, risk = result["prediction"], result["risk"]
    analysis = Analysis(
        user_id=user_id,
        url=result["url"],
        text_source=result["text_source"],
        analyzed_text=result["analyzed_text"],
        prediction_json=json.dumps(prediction),
        prediction_label=prediction.get("label"),
        probability_fake=prediction.get("probability_fake"),
        confidence=prediction.get("confidence"),
        risk_level=risk["level"],
        risk_score=risk["score"],
        risk_json=json.dumps(risk),
        has_high_severity=any(item["severity"] == "high" for item in risk["breakdown"]["rule_items"]),
        checks=[
            CheckResult(check_name=c["check"], status=c["status"], details=c["details"], evidence_json=json.dumps(c["evidence"]))
            for c in result["checks"]
        ],
    )
    session.add(analysis)
    session.flush()  # Assigns analysis.id before the commit.
    return analysis


def recommendation_block_reason(analysis: Analysis) -> str | None:
    """Return why recommendations are withheld, or None if the job qualifies."""
    if analysis.prediction_label is None:
        return "Recommendations are withheld because the ML model could not assess this posting."
    if analysis.prediction_label != "Genuine":
        return "Recommendations are withheld because this posting was predicted to be fake."
    if analysis.has_high_severity:
        return "Recommendations are withheld because this posting has a high-severity warning."
    return None


def analysis_to_dict(analysis: Analysis) -> dict:
    """Rebuild the full API response for a stored analysis."""
    from services import explainer, risk_engine  # Imported here to avoid a circular import.

    block_reason = recommendation_block_reason(analysis)
    prediction = json.loads(analysis.prediction_json)
    checks = [{"check": c.check_name, "status": c.status, "details": c.details, "evidence": json.loads(c.evidence_json)} for c in analysis.checks]
    risk = json.loads(analysis.risk_json)
    if "why" not in risk:  # Saved before explanations were added.
        risk.setdefault("classification", risk_engine.classify(analysis.risk_level, analysis.prediction_label))
        risk["why"] = explainer.explain(prediction, checks, risk)
    return {
        "id": analysis.id,
        "created_at": iso_utc(analysis.created_at),
        "url": analysis.url,
        "text_source": analysis.text_source,
        "analyzed_text": analysis.analyzed_text,
        "prediction": prediction,
        "checks": checks,
        "risk": risk,
        "recommendations_eligible": block_reason is None,
        "recommendations_block_reason": block_reason,
    }
