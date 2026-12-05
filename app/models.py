"""SQLAlchemy ORM models and the database-level safety net.

The CHECK constraints here are deliberate duplicates of rules enforced in
``app.domain``. The application checks produce friendly 400/409 responses; these
constraints are the last line of defence, so no code path (including a future
bug or a hand-run UPDATE) can persist a reversed date range, a zero-day request,
a negative balance, or an unknown status.

All dates are stored as SQL ``DATE`` and all timestamps as UTC.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
    true,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.domain.rules import LeaveStatus, Role

# Predictable constraint names keep SQLite error messages (and future
# migration diffs) readable.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "ux_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def func_now():
    """Server-side timestamp default, so inserts that bypass the ORM still work."""
    return func.current_timestamp()


def _str_enum(enum_cls, name: str) -> SAEnum:
    """Store enum *values*; enforce the allowed set with a CHECK constraint."""
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=20,
        values_callable=lambda members: [member.value for member in members],
        validate_strings=True,
    )


class Employee(Base):
    __tablename__ = "employees"
    __table_args__ = (
        Index("ux_employees_email_lower", text("lower(email)"), unique=True),
        CheckConstraint("length(trim(full_name)) > 0", name="full_name_not_blank"),
        CheckConstraint("length(trim(email)) > 0", name="email_not_blank"),
        CheckConstraint("manager_id IS NULL OR manager_id <> id", name="no_self_manager"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[Role] = mapped_column(
        _str_enum(Role, "employee_role"), nullable=False, default=Role.EMPLOYEE
    )
    # Direct-manager link is stored now so approval scope can be tightened
    # without a schema change. The agreed MVP rule is any manager may decide.
    manager_id: Mapped[int | None] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL"), nullable=True, index=True
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=true(),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func_now()
    )

    manager: Mapped[Employee | None] = relationship(remote_side=[id], uselist=False)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Employee(id={self.id!r}, email={self.email!r}, role={self.role!r})"


class LeaveType(Base):
    __tablename__ = "leave_types"
    __table_args__ = (
        Index("ux_leave_types_name_lower", text("lower(name)"), unique=True),
        CheckConstraint("length(trim(name)) > 0", name="name_not_blank"),
        CheckConstraint("yearly_allowance >= 0", name="allowance_non_negative"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    yearly_allowance: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=true(),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func_now()
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"LeaveType(id={self.id!r}, name={self.name!r})"


class Holiday(Base):
    __tablename__ = "holidays"
    __table_args__ = (
        CheckConstraint("length(trim(name)) > 0", name="name_not_blank"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    holiday_date: Mapped[date] = mapped_column(Date, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func_now()
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Holiday(id={self.id!r}, date={self.holiday_date!r})"


class LeaveBalance(Base):
    """One row per employee, leave type, and year.

    ``entitled_days`` is snapshotted from the leave type when the row is first
    created, so editing a leave type later never rewrites history. The CHECK
    makes a negative or over-drawn balance impossible to persist.
    """

    __tablename__ = "leave_balances"
    __table_args__ = (
        UniqueConstraint(
            "employee_id", "leave_type_id", "year", name="one_balance_per_type_year"
        ),
        CheckConstraint(
            "used_days >= 0 AND used_days <= entitled_days", name="within_entitlement"
        ),
        CheckConstraint("year BETWEEN 1970 AND 9999", name="year_sane"),
        Index("ix_leave_balances_employee_year", "employee_id", "year"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), nullable=False
    )
    leave_type_id: Mapped[int] = mapped_column(
        ForeignKey("leave_types.id", ondelete="RESTRICT"), nullable=False
    )
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    entitled_days: Mapped[int] = mapped_column(Integer, nullable=False)
    used_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func_now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func_now(),
    )

    employee: Mapped[Employee] = relationship()
    leave_type: Mapped[LeaveType] = relationship()

    @property
    def remaining_days(self) -> int:
        return self.entitled_days - self.used_days

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"LeaveBalance(employee_id={self.employee_id!r}, "
            f"leave_type_id={self.leave_type_id!r}, year={self.year!r})"
        )


class LeaveRequest(Base):
    """A leave request and its lifecycle.

    ``working_days`` is a snapshot computed at submission. ``leave_year`` is
    stored explicitly (equal to ``start_date.year``) so balance lookups and
    deductions never rely on the current date.
    """

    __tablename__ = "leave_requests"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="date_order"),
        CheckConstraint("working_days > 0", name="working_days_positive"),
        CheckConstraint(
            "length(reason) <= 1000", name="reason_length"
        ),
        Index("ix_leave_requests_employee_status", "employee_id", "status"),
        Index("ix_leave_requests_status_start", "status", "start_date"),
        Index(
            "ix_leave_requests_employee_dates",
            "employee_id",
            "start_date",
            "end_date",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), nullable=False
    )
    leave_type_id: Mapped[int] = mapped_column(
        ForeignKey("leave_types.id", ondelete="RESTRICT"), nullable=False
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    leave_year: Mapped[int] = mapped_column(Integer, nullable=False)
    working_days: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    status: Mapped[LeaveStatus] = mapped_column(
        _str_enum(LeaveStatus, "leave_status"),
        nullable=False,
        default=LeaveStatus.PENDING,
        server_default=LeaveStatus.PENDING.value,
    )
    decided_by: Mapped[int | None] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL"), nullable=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func_now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func_now(),
    )

    employee: Mapped[Employee] = relationship(foreign_keys=[employee_id])
    leave_type: Mapped[LeaveType] = relationship()
    decider: Mapped[Employee | None] = relationship(foreign_keys=[decided_by])

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"LeaveRequest(id={self.id!r}, employee_id={self.employee_id!r}, "
            f"status={self.status!r})"
        )
