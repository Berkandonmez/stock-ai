from datetime import datetime,date 
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    true,
    Date,
    Numeric,
    CheckConstraint,
    Float
)
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
    relationship
)

from database.base import Base

from sqlalchemy.dialects.postgresql import ARRAY

class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(
        primary_key=True
    )

    symbol: Mapped[str] = mapped_column(
        String(20),
        unique=True,
        index=True,
        nullable=False
    )

    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )

    kap_member_id: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        nullable=False
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=true(),
        nullable=False
    )

    disclosures: Mapped[
        list["Disclosure"]
    ] = relationship(
        back_populates="company"
    )

    stocks: Mapped[
        list["Stock"]
    ] = relationship(
        back_populates="company",
        cascade="all, delete-orphan"
    )


class Stock(Base):
    __tablename__ = "stocks"

    id: Mapped[int] = mapped_column(
        primary_key=True
    )

    company_id: Mapped[int] = mapped_column(
        ForeignKey(
            "companies.id",
            ondelete="CASCADE"
        ),
        index=True,
        nullable=False
    )

    symbol: Mapped[str] = mapped_column(
        String(20),
        unique=True,
        index=True,
        nullable=False
    )

    market: Mapped[str] = mapped_column(
        String(100),
        index=True,
        nullable=False
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=true(),
        nullable=False
    )

    last_kap_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    notification_tracking_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    company: Mapped["Company"] = relationship(
        back_populates="stocks"
    )

    watchlist_items: Mapped[
        list["Watchlist"]
    ] = relationship(
        back_populates="stock"
    )

    disclosure_links: Mapped[
        list["DisclosureStock"]
    ] = relationship(
        back_populates="stock",
        cascade="all, delete-orphan"
    )


class Disclosure(Base):
    __tablename__ = "disclosures"

    id: Mapped[int] = mapped_column(
        primary_key=True
    )

    disclosure_index: Mapped[int] = mapped_column(
        BigInteger,
        unique=True,
        index=True,
        nullable=False
    )

    company_id: Mapped[int] = mapped_column(
        ForeignKey(
            "companies.id"
        ),
        index=True,
        nullable=False
    )

    publish_date: Mapped[
        datetime | None
    ] = mapped_column(
        DateTime,
        nullable=True
    )

    title: Mapped[
        str | None
    ] = mapped_column(
        String(500),
        nullable=True
    )

    summary: Mapped[
        str | None
    ] = mapped_column(
        Text,
        nullable=True
    )
    stock_code: Mapped[
        str | None
    ] = mapped_column(
        Text,
        nullable=True
    )

    company_title: Mapped[
        str | None
    ] = mapped_column(
        String(500),
        nullable=True
    )

    source_type: Mapped[
        str | None
    ] = mapped_column(
        String(20),
        nullable=True
    )

    disclosure_class: Mapped[
        str | None
    ] = mapped_column(
        String(50),
        nullable=True
    )

    company: Mapped["Company"] = relationship(
        back_populates="disclosures"
    )

    stock_links: Mapped[
        list["DisclosureStock"]
    ] = relationship(
        back_populates="disclosure",
        cascade="all, delete-orphan"
    )


class DisclosureStock(Base):
    __tablename__ = "disclosure_stocks"

    __table_args__ = (
        UniqueConstraint(
            "disclosure_id",
            "stock_id",
            name=(
                "uq_disclosure_stocks_"
                "disclosure_stock"
            )
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True
    )

    disclosure_id: Mapped[int] = (
        mapped_column(
            ForeignKey(
                "disclosures.id",
                ondelete="CASCADE"
            ),
            index=True,
            nullable=False
        )
    )

    stock_id: Mapped[int] = mapped_column(
        ForeignKey(
            "stocks.id",
            ondelete="CASCADE"
        ),
        index=True,
        nullable=False
    )

    source_type: Mapped[
        str | None
    ] = mapped_column(
        String(20),
        nullable=True
    )

    disclosure: Mapped[
        "Disclosure"
    ] = relationship(
        back_populates="stock_links"
    )

    stock: Mapped["Stock"] = relationship(
        back_populates="disclosure_links"
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(
        primary_key=True
    )

    email: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        index=True,
        nullable=False
    )

    password_hash: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=true(),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        nullable=False
    )

    watchlist_items: Mapped[
        list["Watchlist"]
    ] = relationship(
        back_populates="user"
    )

    device_tokens: Mapped[
        list["DeviceToken"]
    ] = relationship(
        back_populates="user"
    )


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    token_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


class Watchlist(Base):
    __tablename__ = "watchlists"

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "stock_id",
            name="uq_watchlists_user_stock"
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey(
            "users.id",
            ondelete="CASCADE"
        ),
        index=True,
        nullable=False
    )

    stock_id: Mapped[int] = mapped_column(
        ForeignKey(
            "stocks.id",
            ondelete="CASCADE"
        ),
        index=True,
        nullable=False
    )

    user: Mapped["User"] = relationship(
        back_populates="watchlist_items"
    )

    stock: Mapped["Stock"] = relationship(
        back_populates="watchlist_items"
    )


class UserNotification(Base):
    __tablename__ = "user_notifications"

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "stock_id",
            "disclosure_id",
            name="uq_user_notifications_user_stock_disclosure"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False
    )

    stock_id: Mapped[int] = mapped_column(
        ForeignKey("stocks.id", ondelete="CASCADE"),
        nullable=False
    )

    disclosure_id: Mapped[int] = mapped_column(
        ForeignKey("disclosures.id", ondelete="CASCADE"),
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    read_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )


class DeviceToken(Base):
    __tablename__ = "device_tokens"

    id: Mapped[int] = mapped_column(
        primary_key=True
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey(
            "users.id",
            ondelete="CASCADE"
        ),
        index=True,
        nullable=False
    )

    token: Mapped[str] = mapped_column(
        Text,
        unique=True,
        nullable=False
    )

    user: Mapped["User"] = relationship(
        back_populates="device_tokens"
    )


class PushDelivery(Base):
    __tablename__ = "push_deliveries"

    __table_args__ = (
        UniqueConstraint(
            "user_id", "stock_id", "disclosure_id", "device_token_id",
            name="uq_push_deliveries_recipient",
        ),
        CheckConstraint(
            "attempt_count >= 0",
            name="ck_push_deliveries_attempt_count",
        ),
        CheckConstraint(
            "status IN "
            "('pending', 'processing', 'sent', "
            "'failed', 'cancelled', 'expired')",
            name="ck_push_deliveries_status",
        ),
        Index(
            "ix_push_deliveries_due",
            "status", "next_attempt_at", "id",
        ),
        Index(
            "ix_push_deliveries_lease",
            "status", "locked_until",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    stock_id: Mapped[int] = mapped_column(
        ForeignKey("stocks.id", ondelete="CASCADE"),
        nullable=False,
    )
    disclosure_id: Mapped[int] = mapped_column(
        ForeignKey("disclosures.id", ondelete="CASCADE"),
        nullable=False,
    )
    device_token_id: Mapped[int] = mapped_column(
        ForeignKey("device_tokens.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Token değişirse eski işi yeni cihaza göndermemek için.
    expected_token_hash: Mapped[str] = mapped_column(
        String(64), nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20), server_default="pending", nullable=False,
    )
    attempt_count: Mapped[int] = mapped_column(
        server_default="0", nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
    )

    # Gönderimi üstlenen worker kapanırsa iş geri alınabilir.
    lease_token: Mapped[str | None] = mapped_column(
        String(36), nullable=True,
    )
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    firebase_message_id: Mapped[str | None] = mapped_column(
        String(500), nullable=True,
    )
    last_error_code: Mapped[str | None] = mapped_column(
        String(100), nullable=True,
    )


class FinancialReportPeriod(Base):
    __tablename__ = "financial_report_periods"

    __table_args__ = (
        UniqueConstraint(
            "disclosure_id",
            "period_start",
            "period_end",
            "statement_scope",
            name="uq_financial_report_period",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    disclosure_id: Mapped[int] = mapped_column(
        ForeignKey("disclosures.id"),
        index=True,
        nullable=False,
    )

    period_start: Mapped[date] = mapped_column(
        Date, nullable=False
    )

    period_end: Mapped[date] = mapped_column(
        Date, index=True, nullable=False
    )

    period_label: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    statement_scope: Mapped[str] = mapped_column(
        String(50), nullable=False
    )

    currency: Mapped[str] = mapped_column(
        String(3), nullable=False
    )

    source_unit: Mapped[str] = mapped_column(
        String(50), nullable=False
    )

    revenue: Mapped[Decimal] = mapped_column(
        Numeric(28, 2), nullable=False
    )

    net_profit_total: Mapped[Decimal] = mapped_column(
        Numeric(28, 2), nullable=False
    )

    net_profit_parent: Mapped[Decimal] = mapped_column(
        Numeric(28, 2), nullable=False
    )

    cost_of_sales: Mapped[Decimal | None] = mapped_column(
        Numeric(28, 2), nullable=True
    )

    gross_profit: Mapped[Decimal | None] = mapped_column(
        Numeric(28, 2), nullable=True
    )

    operating_profit: Mapped[Decimal | None] = mapped_column(
        Numeric(28, 2), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        nullable=False,
    )

class DisclosureContent(Base):
    __tablename__ = "disclosure_contents"

    # Her bildirim için tek güncel içerik kaydı.
    disclosure_id: Mapped[int] = mapped_column(
        ForeignKey(
            "disclosures.id",
            ondelete="CASCADE"
        ),
        primary_key=True
    )

    source_url: Mapped[str] = mapped_column(
        Text,
        nullable=False
    )

    clean_text: Mapped[str] = mapped_column(
        Text,
        nullable=False
    )

    content_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False
    )

    parser_version: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )

    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )


class DisclosureChunk(Base):
    __tablename__ = "disclosure_chunks"

    __table_args__ = (
        UniqueConstraint(
            "disclosure_id",
            "chunk_index",
            name="uq_disclosure_chunks_position"
        ),
        CheckConstraint(
            "chunk_index >= 0",
            name="ck_disclosure_chunks_index"
        ),
        CheckConstraint(
            "start_char >= 0 AND end_char > start_char",
            name="ck_disclosure_chunks_range"
        ),
        CheckConstraint(
            "max_chars >= 100 "
            "AND overlap_chars >= 0 "
            "AND overlap_chars < (max_chars / 2)",
            name="ck_disclosure_chunks_settings"
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True
    )

    disclosure_id: Mapped[int] = mapped_column(
        ForeignKey(
            "disclosure_contents.disclosure_id",
            ondelete="CASCADE"
        ),
        index=True,
        nullable=False
    )

    chunk_index: Mapped[int] = mapped_column(
        nullable=False
    )

    start_char: Mapped[int] = mapped_column(
        nullable=False
    )

    end_char: Mapped[int] = mapped_column(
        nullable=False
    )

    text: Mapped[str] = mapped_column(
        Text,
        nullable=False
    )

    source_content_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False
    )

    chunk_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False
    )

    chunker_version: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )

    max_chars: Mapped[int] = mapped_column(
        nullable=False
    )

    overlap_chars: Mapped[int] = mapped_column(
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

class DisclosureEmbedding(Base):
    __tablename__ = "disclosure_embeddings"

    __table_args__ = (
        UniqueConstraint(
            "chunk_id",
            "model_name",
            "input_format_version",
            name="uq_disclosure_embeddings_configuration"
        ),
        CheckConstraint(
            "dimensions = 768 "
            "AND cardinality(vector) = dimensions "
            "AND array_ndims(vector) = 1",
            name="ck_disclosure_embeddings_dimensions"
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True
    )

    chunk_id: Mapped[int] = mapped_column(
        ForeignKey(
            "disclosure_chunks.id",
            ondelete="CASCADE"
        ),
        index=True,
        nullable=False
    )

    model_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )

    model_digest: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )

    input_format_version: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )

    chunk_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False
    )

    input_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False
    )

    dimensions: Mapped[int] = mapped_column(
        nullable=False
    )

    vector: Mapped[list[float]] = mapped_column(
        ARRAY(Float(precision=53), dimensions=1),
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

class FinancialBalanceSheet(Base):
    __tablename__ = "financial_balance_sheets"

    __table_args__ = (
        UniqueConstraint(
            "disclosure_id",
            "as_of",
            "statement_scope",
            name="uq_financial_balance_sheet",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    disclosure_id: Mapped[int] = mapped_column(
        ForeignKey("disclosures.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )

    as_of: Mapped[date] = mapped_column(
        Date, index=True, nullable=False
    )

    period_label: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    statement_scope: Mapped[str] = mapped_column(
        String(50), nullable=False
    )

    currency: Mapped[str] = mapped_column(
        String(3), nullable=False
    )

    source_unit: Mapped[str] = mapped_column(
        String(50), nullable=False
    )

    cash: Mapped[Decimal | None] = mapped_column(
        Numeric(28, 2), nullable=True
    )

    current_assets: Mapped[Decimal | None] = mapped_column(
        Numeric(28, 2), nullable=True
    )

    noncurrent_assets: Mapped[Decimal | None] = mapped_column(
        Numeric(28, 2), nullable=True
    )

    total_assets: Mapped[Decimal | None] = mapped_column(
        Numeric(28, 2), nullable=True
    )

    current_liabilities: Mapped[Decimal | None] = mapped_column(
        Numeric(28, 2), nullable=True
    )

    noncurrent_liabilities: Mapped[Decimal | None] = mapped_column(
        Numeric(28, 2), nullable=True
    )

    total_liabilities: Mapped[Decimal | None] = mapped_column(
        Numeric(28, 2), nullable=True
    )

    equity: Mapped[Decimal | None] = mapped_column(
        Numeric(28, 2), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class FinancialCashFlowPeriod(Base):
    __tablename__ = "financial_cash_flow_periods"

    __table_args__ = (
        UniqueConstraint(
            "disclosure_id",
            "period_start",
            "period_end",
            "statement_scope",
            name="uq_financial_cash_flow_period",
        ),
        CheckConstraint(
            "period_start <= period_end",
            name="ck_financial_cash_flow_period_range",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    disclosure_id: Mapped[int] = mapped_column(
        ForeignKey("disclosures.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )

    period_start: Mapped[date] = mapped_column(
        Date, nullable=False
    )

    period_end: Mapped[date] = mapped_column(
        Date, index=True, nullable=False
    )

    period_label: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    statement_scope: Mapped[str] = mapped_column(
        String(50), nullable=False
    )

    currency: Mapped[str] = mapped_column(
        String(3), nullable=False
    )

    source_unit: Mapped[str] = mapped_column(
        String(50), nullable=False
    )

    operating_cash_flow: Mapped[Decimal | None] = mapped_column(
        Numeric(28, 2), nullable=True
    )

    investing_cash_flow: Mapped[Decimal | None] = mapped_column(
        Numeric(28, 2), nullable=True
    )

    financing_cash_flow: Mapped[Decimal | None] = mapped_column(
        Numeric(28, 2), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

class RequestLimit(Base):
    __tablename__ = "request_limits"

    __table_args__= (
        CheckConstraint(
            "request_count >= 1",
            name= "ck_request_limits_count",
        ),
        Index("ix_request_limits_expiry","expires_at"),
    )

    bucket_key: Mapped[str] = mapped_column(
        String(64), primary_key=True,
    )
    window_start: Mapped[int] = mapped_column(
        BigInteger, nullable=False,
    )
    request_count: Mapped[int] = mapped_column(
        nullable=False,
    )
    expires_at:Mapped[datetime] = mapped_column(
        DateTime(timezone=True),nullable=False,
    )
    