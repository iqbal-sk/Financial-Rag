"""SQLAlchemy models for SEC filing management."""

from datetime import datetime
from typing import List, Optional
from sqlalchemy import (
    Column, String, Integer, Text, Date, Boolean, BigInteger,
    DateTime, ForeignKey, ARRAY, JSON, CheckConstraint, Enum
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship, Mapped
from sqlalchemy.sql import func
import uuid
import enum

from . import Base


class IngestionStatus(enum.Enum):
    """Enumeration for ingestion status values."""
    PENDING = "pending"
    DOWNLOADING = "downloading"
    DOWNLOADED = "downloaded"
    FAILED = "failed"


class ParsingStatus(enum.Enum):
    """Enumeration for parsing status values."""
    PENDING = "pending"
    PARSING = "parsing"
    PARSED = "parsed"
    FAILED = "failed"


class SyncJobStatus(enum.Enum):
    """Enumeration for sync job status values."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class FilingType(enum.Enum):
    """Enumeration for filing types."""
    TEN_K = "10-K"
    TEN_Q = "10-Q"
    EIGHT_K = "8-K"


class Company(Base):
    """Companies table for SEC registrants."""
    
    __tablename__ = "companies"
    __table_args__ = (
        CheckConstraint("length(cik) = 10", name="cik_length_check"),
        CheckConstraint("length(ticker) >= 1", name="ticker_not_empty"),
        CheckConstraint("length(company_name) >= 1", name="company_name_not_empty"),
        {"schema": "sec_filings"}
    )
    
    cik: Mapped[str] = Column(String(10), primary_key=True)
    ticker: Mapped[str] = Column(String(10), unique=True, nullable=False, index=True)
    company_name: Mapped[str] = Column(Text, nullable=False)
    sic_code: Mapped[Optional[int]] = Column(Integer)
    industry_sector: Mapped[Optional[str]] = Column(Text)
    created_at: Mapped[datetime] = Column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = Column(
        DateTime(timezone=True), 
        server_default=func.now(),
        onupdate=func.now()
    )
    
    # Relationships
    filings: Mapped[List["Filing"]] = relationship("Filing", back_populates="company")
    
    def __repr__(self):
        return f"<Company(cik='{self.cik}', ticker='{self.ticker}', name='{self.company_name}')>"


class Filing(Base):
    """SEC filing metadata and processing state."""
    
    __tablename__ = "filings"
    __table_args__ = (
        CheckConstraint("length(accession_number) >= 20", name="accession_number_format"),
        CheckConstraint("fiscal_year >= 1900 AND fiscal_year <= 2100", name="fiscal_year_range"),
        CheckConstraint("period_end_date >= '1900-01-01'", name="period_end_date_range"),
        CheckConstraint("filing_date >= '1900-01-01'", name="filing_date_range"),
        CheckConstraint("file_size_bytes >= 0", name="file_size_positive"),
        CheckConstraint("retry_count >= 0", name="retry_count_positive"),
        {"schema": "sec_filings"}
    )
    
    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cik: Mapped[str] = Column(String(10), ForeignKey("sec_filings.companies.cik"), nullable=False, index=True)
    accession_number: Mapped[str] = Column(String(25), unique=True, nullable=False, index=True)
    filing_type: Mapped[str] = Column(String(10), nullable=False)
    fiscal_year: Mapped[int] = Column(Integer, nullable=False, index=True)
    period_end_date: Mapped[datetime] = Column(Date, nullable=False)
    filing_date: Mapped[datetime] = Column(Date, nullable=False, index=True)
    
    # Storage paths
    raw_html_path: Mapped[Optional[str]] = Column(Text)
    parsed_markdown_path: Mapped[Optional[str]] = Column(Text)
    
    # Processing state with enums
    ingestion_status: Mapped[str] = Column(Enum(IngestionStatus), default=IngestionStatus.PENDING, index=True)
    parsing_status: Mapped[str] = Column(Enum(ParsingStatus), default=ParsingStatus.PENDING, index=True)
    
    # Metadata
    file_size_bytes: Mapped[Optional[int]] = Column(BigInteger)
    source_url: Mapped[str] = Column(Text, nullable=False)
    content_hash: Mapped[Optional[str]] = Column(String(64))
    
    # Processing timestamps
    download_started_at: Mapped[Optional[datetime]] = Column(DateTime(timezone=True))
    download_completed_at: Mapped[Optional[datetime]] = Column(DateTime(timezone=True))
    parsing_started_at: Mapped[Optional[datetime]] = Column(DateTime(timezone=True))
    parsing_completed_at: Mapped[Optional[datetime]] = Column(DateTime(timezone=True))
    
    # Error tracking
    error_log: Mapped[Optional[dict]] = Column(JSONB)
    retry_count: Mapped[int] = Column(Integer, default=0)
    
    created_at: Mapped[datetime] = Column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = Column(
        DateTime(timezone=True), 
        server_default=func.now(),
        onupdate=func.now()
    )
    
    # Relationships
    company: Mapped["Company"] = relationship("Company", back_populates="filings")
    parsing_attempts: Mapped[List["ParsingAttempt"]] = relationship(
        "ParsingAttempt", back_populates="filing"
    )
    
    def __repr__(self):
        return f"<Filing(accession='{self.accession_number}', type='{self.filing_type}', year={self.fiscal_year})>"


class ParsingConfig(Base):
    """Parsing configurations and versions for A/B testing."""
    
    __tablename__ = "parsing_configs"
    __table_args__ = {"schema": "sec_filings"}
    
    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    version_name: Mapped[str] = Column(String(50), nullable=False)
    parser_type: Mapped[str] = Column(String(20), nullable=False)
    config_params: Mapped[dict] = Column(JSONB, nullable=False)
    is_active: Mapped[bool] = Column(Boolean, default=False)
    created_at: Mapped[datetime] = Column(DateTime(timezone=True), server_default=func.now())
    
    # Relationships
    parsing_attempts: Mapped[List["ParsingAttempt"]] = relationship(
        "ParsingAttempt", back_populates="parsing_config"
    )
    
    def __repr__(self):
        return f"<ParsingConfig(name='{self.version_name}', type='{self.parser_type}')>"


class ParsingAttempt(Base):
    """Track parsing attempts with different configurations."""
    
    __tablename__ = "parsing_attempts"
    __table_args__ = {"schema": "sec_filings"}
    
    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    filing_id: Mapped[uuid.UUID] = Column(
        UUID(as_uuid=True), 
        ForeignKey("sec_filings.filings.id"), 
        nullable=False
    )
    parsing_config_id: Mapped[uuid.UUID] = Column(
        UUID(as_uuid=True), 
        ForeignKey("sec_filings.parsing_configs.id"), 
        nullable=False
    )
    attempt_number: Mapped[int] = Column(Integer, nullable=False)
    status: Mapped[str] = Column(String(20), nullable=False)
    processing_time_ms: Mapped[Optional[int]] = Column(Integer)
    output_path: Mapped[Optional[str]] = Column(Text)
    error_details: Mapped[Optional[dict]] = Column(JSONB)
    metrics: Mapped[Optional[dict]] = Column(JSONB)
    created_at: Mapped[datetime] = Column(DateTime(timezone=True), server_default=func.now())
    
    # Relationships
    filing: Mapped["Filing"] = relationship("Filing", back_populates="parsing_attempts")
    parsing_config: Mapped["ParsingConfig"] = relationship(
        "ParsingConfig", back_populates="parsing_attempts"
    )
    
    def __repr__(self):
        return f"<ParsingAttempt(filing_id='{self.filing_id}', attempt={self.attempt_number})>"


class SyncJob(Base):
    """Track bulk synchronization jobs."""
    
    __tablename__ = "sync_jobs"
    __table_args__ = (
        CheckConstraint("total_filings >= 0", name="total_filings_positive"),
        CheckConstraint("completed_filings >= 0", name="completed_filings_positive"),
        CheckConstraint("failed_filings >= 0", name="failed_filings_positive"),
        CheckConstraint("completed_filings <= total_filings", name="completed_within_total"),
        CheckConstraint("failed_filings <= total_filings", name="failed_within_total"),
        {"schema": "sec_filings"}
    )
    
    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_type: Mapped[str] = Column(String(20), nullable=False, index=True)
    target_companies: Mapped[Optional[List[str]]] = Column(ARRAY(String))
    date_range_start: Mapped[Optional[datetime]] = Column(Date)
    date_range_end: Mapped[Optional[datetime]] = Column(Date)
    status: Mapped[str] = Column(Enum(SyncJobStatus), default=SyncJobStatus.PENDING, index=True)
    total_filings: Mapped[int] = Column(Integer, default=0)
    completed_filings: Mapped[int] = Column(Integer, default=0)
    failed_filings: Mapped[int] = Column(Integer, default=0)
    started_at: Mapped[Optional[datetime]] = Column(DateTime(timezone=True))
    completed_at: Mapped[Optional[datetime]] = Column(DateTime(timezone=True))
    error_summary: Mapped[Optional[dict]] = Column(JSONB)
    created_at: Mapped[datetime] = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    
    def __repr__(self):
        return f"<SyncJob(type='{self.job_type}', status='{self.status}')>"