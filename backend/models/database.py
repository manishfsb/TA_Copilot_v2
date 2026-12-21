import os
from sqlalchemy import Column, Integer, String, Float, Boolean, DateTime, Text, ForeignKey, JSON
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import DeclarativeBase, relationship
from datetime import datetime

# Overridable so Docker can point SQLite at a mounted volume; default is unchanged
# for the local (non-Docker) workflow.
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./autograder.db")

engine = create_async_engine(DATABASE_URL, echo=False)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)

class Base(DeclarativeBase):
    pass

class Assignment(Base):
    __tablename__ = "assignments"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    solution_set_path = Column(String, nullable=False)
    # Parsed rubric stored as JSON list of rubric item dicts (with TA-assigned max_score)
    rubric = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    submissions = relationship("Submission", back_populates="assignment", cascade="all, delete-orphan")

class Submission(Base):
    __tablename__ = "submissions"

    id = Column(Integer, primary_key=True, index=True)
    assignment_id = Column(Integer, ForeignKey("assignments.id"), nullable=False)
    student_name = Column(String, nullable=False)      # pseudonym shown in UI (e.g. "S-001")
    student_id = Column(String, nullable=True, index=True)  # TA's stable ID for cross-referencing
    file_path = Column(String, nullable=False)
    status = Column(String, default="pending")   # pending | grading | done | flagged
    # Final grade on the instructor's rubric: credit_average - P - T, out of max_score (100)
    total_score = Column(Float, nullable=True)
    max_score = Column(Float, nullable=True)
    credit_average = Column(Float, nullable=True)                  # C: average of problem scores
    professionalism_deduction = Column(Float, default=0.0)        # P: 0 for now (see TODO.md)
    late = Column(Boolean, default=False)
    late_deduction = Column(Float, default=0.0)                    # T: flat 10 when late
    confidence = Column(Float, nullable=True)
    flagged = Column(Boolean, default=False)
    flag_reason = Column(Text, nullable=True)
    submitted_at = Column(DateTime, default=datetime.utcnow)
    graded_at = Column(DateTime, nullable=True)
    finalized = Column(Boolean, default=False)
    finalized_at = Column(DateTime, nullable=True)
    # Live progress: the question key currently being graded, or None when idle.
    # Surfaced in the Results loader as "Grading Problem 1 (a)...".
    current_question_key = Column(String, nullable=True)
    current_question_label = Column(String, nullable=True)

    assignment = relationship("Assignment", back_populates="submissions")
    question_grades = relationship("QuestionGrade", back_populates="submission", cascade="all, delete-orphan")
    score_changes = relationship("ScoreChange", back_populates="submission", cascade="all, delete-orphan")

class QuestionGrade(Base):
    __tablename__ = "question_grades"

    id = Column(Integer, primary_key=True, index=True)
    submission_id = Column(Integer, ForeignKey("submissions.id"), nullable=False)
    # String key like "1", "1a", "AT2.1b" matching rubric question_key
    question_key = Column(String, nullable=False)
    problem_label = Column(String, nullable=True)   # human-readable label for display
    sub_part = Column(String, nullable=True)
    extracted_text = Column(Text, nullable=True)
    score = Column(Float, nullable=True)
    max_score = Column(Float, nullable=True)
    explanation = Column(Text, nullable=True)
    confidence = Column(Float, nullable=True)
    flagged = Column(Boolean, default=False)
    manually_graded = Column(Boolean, default=False)   # diagram answers
    ta_feedback = Column(Text, nullable=True)   # TA's free-form per-question comment

    submission = relationship("Submission", back_populates="question_grades")


class ScoreChange(Base):
    """Audit log: every score change is recorded for grade-dispute traceability."""
    __tablename__ = "score_changes"

    id = Column(Integer, primary_key=True, index=True)
    submission_id = Column(Integer, ForeignKey("submissions.id"), nullable=False)
    question_key = Column(String, nullable=False)
    old_score = Column(Float, nullable=True)
    new_score = Column(Float, nullable=False)
    source = Column(String, nullable=False)   # "auto" | "override" | "regrade"
    changed_at = Column(DateTime, default=datetime.utcnow)

    submission = relationship("Submission", back_populates="score_changes")


from sqlalchemy import text

# Columns added after the first release. create_all() only creates missing tables,
# so existing databases get these via ALTER TABLE on startup.
_ADDED_COLUMNS = {
    "submissions": {
        "credit_average": "FLOAT",
        "professionalism_deduction": "FLOAT DEFAULT 0",
        "late": "BOOLEAN DEFAULT 0",
        "late_deduction": "FLOAT DEFAULT 0",
    },
}


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        for table, columns in _ADDED_COLUMNS.items():
            existing = {row[1] for row in (await conn.execute(text(f"PRAGMA table_info({table})")))}
            for name, ddl in columns.items():
                if name not in existing:
                    await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))

async def get_db() -> AsyncSession:
    async with SessionLocal() as session:
        yield session
