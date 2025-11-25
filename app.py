#!/usr/bin/env python3
"""
FastAPI Backend for X MAILER BOX MONITOR
Real-time email operations with WebSocket support
"""

import os
import sys
import json
import logging
from datetime import datetime
from typing import Optional, List
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, UploadFile, File, BackgroundTasks, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from sqlmodel import SQLModel, create_engine, Session, select
from sqlalchemy.orm import sessionmaker
import uvicorn
from python_socketio import AsyncServer, ASGIApp

from backend.database import init_db, get_session
from backend.models import (
    Task, Account, Rule, EmailList, VerificationResult, 
    CampaignEmail, SystemStatus, TaskLog
)
from backend.api import (
    tasks, emails, accounts, rules, verification, campaigns, 
    system, websocket_handlers
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

DATABASE_URL = "sqlite:///./xmailer.db"
UPLOAD_FOLDER = "uploads"

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("[*] Starting X MAILER BOX MONITOR Backend...")
    init_db(DATABASE_URL)
    yield
    logger.info("[*] Shutting down backend...")

app = FastAPI(
    title="X MAILER BOX MONITOR API",
    description="Real-time email operations backend",
    version="9.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

sio = AsyncServer(async_mode='asgi', cors_allowed_origins='*')

@app.get("/")
async def root():
    return {
        "name": "X MAILER BOX MONITOR",
        "version": "9.0",
        "status": "running",
        "api_docs": "/docs"
    }

@app.get("/api/health")
async def health_check(session: Session = Depends(get_session)):
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "database": "connected"
    }

@app.get("/api/system/status")
async def get_system_status(session: Session = Depends(get_session)):
    stmt = select(SystemStatus).order_by(SystemStatus.id.desc()).limit(1)
    status = session.exec(stmt).first()
    
    if not status:
        status = SystemStatus(
            uptime="0:00:00",
            cpu_usage=0.0,
            memory_usage=0.0,
            active_tasks=0,
            completed_tasks=0
        )
        session.add(status)
        session.commit()
    
    return status

@app.post("/api/tasks/")
async def create_task(
    feature: str,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session)
):
    task = Task(
        feature=feature,
        status="pending",
        progress=0,
        created_at=datetime.now()
    )
    session.add(task)
    session.commit()
    session.refresh(task)
    
    await sio.emit('task_created', {'task_id': task.id, 'feature': feature})
    
    return task

@app.get("/api/tasks/{task_id}")
async def get_task(task_id: int, session: Session = Depends(get_session)):
    task = session.get(Task, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task

@app.get("/api/tasks/")
async def list_tasks(session: Session = Depends(get_session)):
    tasks = session.exec(select(Task).order_by(Task.id.desc())).all()
    return tasks

@app.post("/api/file-extractor/upload")
async def upload_file(
    file: UploadFile = File(...),
    session: Session = Depends(get_session)
):
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    file_path = os.path.join(UPLOAD_FOLDER, file.filename)
    
    with open(file_path, "wb") as f:
        content = await file.read()
        f.write(content)
    
    task = Task(
        feature="file_extractor",
        status="processing",
        progress=0,
        created_at=datetime.now(),
        data={"filename": file.filename, "size": len(content)}
    )
    session.add(task)
    session.commit()
    session.refresh(task)
    
    await sio.emit('file_uploaded', {
        'task_id': task.id,
        'filename': file.filename,
        'size': len(content)
    })
    
    return {
        'task_id': task.id,
        'filename': file.filename,
        'status': 'uploaded'
    }

@app.post("/api/email-extractor/start")
async def start_email_extraction(
    folder: str = "INBOX",
    session: Session = Depends(get_session)
):
    task = Task(
        feature="email_extractor",
        status="processing",
        progress=0,
        created_at=datetime.now(),
        data={"folder": folder}
    )
    session.add(task)
    session.commit()
    session.refresh(task)
    
    await sio.emit('extraction_started', {
        'task_id': task.id,
        'folder': folder
    })
    
    return {'task_id': task.id, 'status': 'started'}

@app.post("/api/mail-verifier/verify")
async def start_verification(
    email_list: List[str],
    session: Session = Depends(get_session)
):
    task = Task(
        feature="mail_verifier",
        status="processing",
        progress=0,
        created_at=datetime.now(),
        data={"email_count": len(email_list)}
    )
    session.add(task)
    session.commit()
    session.refresh(task)
    
    await sio.emit('verification_started', {
        'task_id': task.id,
        'email_count': len(email_list)
    })
    
    return {'task_id': task.id, 'status': 'started'}

@app.post("/api/remaxing/send")
async def send_campaign(
    recipients: List[str],
    subject: str,
    body: str,
    session: Session = Depends(get_session)
):
    task = Task(
        feature="remaxing",
        status="processing",
        progress=0,
        created_at=datetime.now(),
        data={
            "recipients": len(recipients),
            "subject": subject
        }
    )
    session.add(task)
    session.commit()
    session.refresh(task)
    
    await sio.emit('campaign_started', {
        'task_id': task.id,
        'recipients': len(recipients),
        'status': 'sending'
    })
    
    return {'task_id': task.id, 'status': 'started'}

@app.post("/api/mail-listener/start")
async def start_listener(session: Session = Depends(get_session)):
    task = Task(
        feature="mail_listener",
        status="running",
        progress=100,
        created_at=datetime.now()
    )
    session.add(task)
    session.commit()
    session.refresh(task)
    
    await sio.emit('listener_started', {'task_id': task.id})
    
    return {'task_id': task.id, 'status': 'running'}

@app.get("/api/accounts/")
async def list_accounts(session: Session = Depends(get_session)):
    accounts = session.exec(select(Account)).all()
    return accounts

@app.post("/api/accounts/add")
async def add_account(
    email: str,
    provider: str,
    session: Session = Depends(get_session)
):
    account = Account(
        email=email,
        provider=provider,
        is_active=True,
        created_at=datetime.now()
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    
    await sio.emit('account_added', {'email': email, 'provider': provider})
    
    return account

@app.get("/api/rules/")
async def list_rules(session: Session = Depends(get_session)):
    rules = session.exec(select(Rule)).all()
    return rules

@app.post("/api/rules/create")
async def create_rule(
    name: str,
    condition: str,
    action: str,
    session: Session = Depends(get_session)
):
    rule = Rule(
        name=name,
        condition=condition,
        action=action,
        is_active=True,
        created_at=datetime.now()
    )
    session.add(rule)
    session.commit()
    session.refresh(rule)
    
    await sio.emit('rule_created', {'name': name})
    
    return rule

@app.post("/api/windows-agent/control")
async def control_agent(
    action: str,
    session: Session = Depends(get_session)
):
    logger.info(f"[*] Windows Agent control: {action}")
    
    await sio.emit('agent_status', {'action': action, 'status': 'success'})
    
    return {'status': 'success', 'action': action}

@app.get("/api/tasks/logs/{task_id}")
async def get_task_logs(task_id: int, session: Session = Depends(get_session)):
    logs = session.exec(
        select(TaskLog).where(TaskLog.task_id == task_id).order_by(TaskLog.timestamp)
    ).all()
    return logs

if __name__ == '__main__':
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        log_level="info"
    )
