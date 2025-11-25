"""
Database models for X MAILER BOX MONITOR using SQLModel
"""

from datetime import datetime
from typing import Optional, List
from sqlmodel import SQLModel, Field, Relationship, Column, JSON
import json


class Task(SQLModel, table=True):
    """Background task tracking"""
    id: Optional[int] = Field(default=None, primary_key=True)
    feature: str
    status: str = Field(default="pending")
    progress: int = Field(default=0)
    result: Optional[str] = None
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.now)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    data: Optional[dict] = Field(default=None, sa_column=Column(JSON))
    
    logs: List["TaskLog"] = Relationship(back_populates="task")


class TaskLog(SQLModel, table=True):
    """Task execution logs"""
    id: Optional[int] = Field(default=None, primary_key=True)
    task_id: int = Field(foreign_key="task.id")
    level: str = "INFO"
    message: str
    timestamp: datetime = Field(default_factory=datetime.now)
    
    task: Task = Relationship(back_populates="logs")


class Account(SQLModel, table=True):
    """Linked email accounts"""
    id: Optional[int] = Field(default=None, primary_key=True)
    email: str = Field(unique=True, index=True)
    provider: str
    password_encrypted: Optional[str] = None
    access_token: Optional[str] = None
    refresh_token: Optional[str] = None
    is_active: bool = Field(default=True)
    last_used: Optional[datetime] = None
    created_at: datetime = Field(default_factory=datetime.now)
    
    emails: List["EmailList"] = Relationship(back_populates="account")


class EmailList(SQLModel, table=True):
    """Extracted email lists"""
    id: Optional[int] = Field(default=None, primary_key=True)
    account_id: int = Field(foreign_key="account.id")
    name: str
    source: str
    email_count: int = Field(default=0)
    created_at: datetime = Field(default_factory=datetime.now)
    
    account: Account = Relationship(back_populates="emails")
    results: List["VerificationResult"] = Relationship(back_populates="email_list")


class VerificationResult(SQLModel, table=True):
    """Email verification results"""
    id: Optional[int] = Field(default=None, primary_key=True)
    email_list_id: int = Field(foreign_key="emaillist.id")
    email: str = Field(index=True)
    is_valid: bool
    score: float = Field(default=0.0)
    reason: Optional[str] = None
    verified_at: datetime = Field(default_factory=datetime.now)
    
    email_list: EmailList = Relationship(back_populates="results")


class CampaignEmail(SQLModel, table=True):
    """Campaign email records"""
    id: Optional[int] = Field(default=None, primary_key=True)
    recipient: str
    subject: str
    body: str
    status: str = Field(default="pending")
    sent_at: Optional[datetime] = None
    opened_at: Optional[datetime] = None
    clicked_at: Optional[datetime] = None
    error_message: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.now)


class Rule(SQLModel, table=True):
    """Automation rules"""
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(unique=True, index=True)
    condition: str
    action: str
    is_active: bool = Field(default=True)
    created_at: datetime = Field(default_factory=datetime.now)
    last_triggered: Optional[datetime] = None
    trigger_count: int = Field(default=0)


class SystemStatus(SQLModel, table=True):
    """System health and status"""
    id: Optional[int] = Field(default=None, primary_key=True)
    uptime: str
    cpu_usage: float = Field(default=0.0)
    memory_usage: float = Field(default=0.0)
    active_tasks: int = Field(default=0)
    completed_tasks: int = Field(default=0)
    failed_tasks: int = Field(default=0)
    total_emails_processed: int = Field(default=0)
    last_updated: datetime = Field(default_factory=datetime.now)
