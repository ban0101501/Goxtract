import imaplib
import email
from email.header import decode_header
import time
import json
import os
import re
import csv
import smtplib
import threading
import queue
import schedule
import requests
import dns.resolver
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.application import MIMEApplication
from pathlib import Path
import random
import telegram
from msal import ConfidentialClientApplication, PublicClientApplication
import msal
import logging
from typing import Dict, List, Optional, Set
import asyncio
import aiohttp
from urllib.parse import urlparse
import pdfkit
from docx import Document
import tempfile
import base64
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

class ConfigManager:
    """Manage configuration loading and validation"""
    
    def __init__(self, config_path: str = "config.json"):
        self.config_path = config_path
        self.config = self.load_config()
        self.validate_config()
        
    def load_config(self) -> Dict:
        """Load configuration from JSON file"""
        if not os.path.exists(self.config_path):
            raise FileNotFoundError(f"Config file not found: {self.config_path}")
            
        with open(self.config_path, 'r', encoding='utf-8') as f:
            config = json.load(f)
            
        # Set default values for missing keys
        config = self.set_defaults(config)
        return config
        
    def set_defaults(self, config: Dict) -> Dict:
        """Set default values for missing configuration keys"""
        defaults = {
            "email": {
                "imap_timeout": 30,
                "folders": ["INBOX"]
            },
            "output": {
                "messages_csv": "data/output/messages.csv",
                "addresses_csv": "data/output/addresses.csv",
                "addresses_txt": "data/output/addresses.txt",
                "rich_json": "data/output/addresses.json",
                "eml_folder": "data/eml",
                "attachments_folder": "data/attachments",
                "logs_folder": "data/logs"
            },
            "processing": {
                "check_interval": 60,
                "max_message_size_mb": 25
            },
            "logging": {
                "level": "INFO",
                "format": "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
            }
        }
        
        # Recursively update with defaults
        def update_recursive(d, u):
            for k, v in u.items():
                if isinstance(v, dict):
                    d[k] = update_recursive(d.get(k, {}), v)
                else:
                    d.setdefault(k, v)
            return d
            
        return update_recursive(config, defaults)
        
    def validate_config(self):
        """Validate configuration settings"""
        required_paths = [
            "output.messages_csv",
            "output.addresses_csv", 
            "processing.state_path",
            "processing.events_log"
        ]
        
        for path in required_paths:
            keys = path.split('.')
            value = self.config
            for key in keys:
                value = value.get(key)
                if value is None:
                    raise ValueError(f"Missing required config: {path}")
                    
        # Validate email configuration
        if not self.config["email"].get("host"):
            raise ValueError("Email host is required")
            
        if not self.config["email"].get("user"):
            raise ValueError("Email user is required")
            
    def get(self, path: str, default=None):
        """Get configuration value by dot notation path"""
        keys = path.split('.')
        value = self.config
        for key in keys:
            if isinstance(value, dict) and key in value:
                value = value[key]
            else:
                return default
        return value
        
    def save_config(self, new_config: Dict = None):
        """Save configuration back to file"""
        if new_config:
            self.config = new_config
            
        with open(self.config_path, 'w', encoding='utf-8') as f:
            json.dump(self.config, f, indent=2, ensure_ascii=False)

# Initialize configuration
CONFIG_MANAGER = ConfigManager()
CONFIG = CONFIG_MANAGER.config

class EmailVerifier:
    """Advanced email verification with tiers"""
    
    def __init__(self):
        self.config = CONFIG_MANAGER.get("verification", {})
        self.tiers = self.config.get("tiers", ["OK100", "Strong", "Usable", "Rejected"])
        
    def verify_email(self, email_address: str) -> Dict:
        """Verify email and return tier result"""
        result = {
            "email": email_address,
            "tier": "Rejected",
            "score": 0,
            "details": {},
            "timestamp": datetime.now().isoformat()
        }
        
        # Basic format validation
        if not re.match(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', email_address):
            result["details"]["error"] = "Invalid email format"
            return result
            
        result["score"] += 25
        result["details"]["format_valid"] = True
        
        # Domain validation
        domain = email_address.split('@')[1]
        if self.config.get("check_mx", True) and self.check_mx_record(domain):
            result["score"] += 25
            result["details"]["mx_valid"] = True
            
        # Role account check
        if not self.is_role_account(email_address):
            result["score"] += 25
            result["details"]["not_role_account"] = True
            
        # Blocklist check  
        if not self.is_blocked_domain(domain):
            result["score"] += 25
            result["details"]["not_blocked"] = True
            
        # Determine tier
        if result["score"] >= 100:
            result["tier"] = "OK100"
        elif result["score"] >= 75:
            result["tier"] = "Strong"
        elif result["score"] >= 50:
            result["tier"] = "Usable"
            
        return result
        
    def check_mx_record(self, domain: str) -> bool:
        """Check if domain has valid MX records"""
        try:
            timeout = self.config.get("mx_timeout", 5)
            answers = dns.resolver.resolve(domain, 'MX', lifetime=timeout)
            return len(answers) > 0
        except Exception as e:
            logging.debug(f"MX check failed for {domain}: {e}")
            return False
            
    def is_role_account(self, email: str) -> bool:
        """Check if email is a role account"""
        role_patterns = CONFIG_MANAGER.get("filters.role_patterns", [
            'noreply', 'no-reply', 'newsletter', 'marketing', 
            'support', 'help', 'info', 'admin', 'sales'
        ])
        username = email.split('@')[0].lower()
        return any(pattern in username for pattern in role_patterns)
        
    def is_blocked_domain(self, domain: str) -> bool:
        """Check if domain is in blocklist"""
        blocked = CONFIG_MANAGER.get("filters.blocklist_domains", [])
        return any(blocked_domain in domain.lower() for blocked_domain in blocked)

class ConsentManager:
    """Manage consent list enforcement"""
    
    def __init__(self):
        self.config = CONFIG_MANAGER.get("consent", {})
        self.consent_file = self.config.get("file", "data/consent.csv")
        self.consent_list = self.load_consent_list()
        
    def load_consent_list(self) -> Set[str]:
        """Load consent list from CSV"""
        if not os.path.exists(self.consent_file):
            logging.warning(f"Consent file not found: {self.consent_file}")
            return set()
            
        consent_emails = set()
        try:
            with open(self.consent_file, 'r', newline='', encoding='utf-8') as f:
                reader = csv.reader(f)
                for row in reader:
                    if row and len(row) > 0:
                        consent_emails.add(row[0].strip().lower())
        except Exception as e:
            logging.error(f"Failed to load consent list: {e}")
            
        return consent_emails
        
    def is_consented(self, email: str) -> bool:
        """Check if email is in consent list"""
        if not self.config.get("enabled", False):
            return True
            
        if not self.config.get("require_positive_consent", True):
            return True
            
        return email.lower() in self.consent_list

class EmailQueueManager:
    """Advanced queue management with status tracking"""
    
    def __init__(self):
        self.queue_file = CONFIG_MANAGER.get("processing.queue_file", "data/queue/email_queue.json")
        self.queue = self.load_queue()
        
    def load_queue(self) -> Dict:
        """Load queue from file"""
        if os.path.exists(self.queue_file):
            try:
                with open(self.queue_file, 'r') as f:
                    return json.load(f)
            except Exception as e:
                logging.error(f"Failed to load queue: {e}")
                
        return {
            "pending": [],
            "inflight": [],
            "done": [],
            "failed": []
        }
        
    def save_queue(self):
        """Save queue to file"""
        try:
            os.makedirs(os.path.dirname(self.queue_file), exist_ok=True)
            with open(self.queue_file, 'w') as f:
                json.dump(self.queue, f, indent=2)
        except Exception as e:
            logging.error(f"Failed to save queue: {e}")
            
    def add_to_queue(self, email_data: Dict, status: str = "pending"):
        """Add email to queue"""
        if status in self.queue:
            self.queue[status].append({
                "id": len(self.queue[status]) + 1,
                "added_at": datetime.now().isoformat(),
                "data": email_data,
                "status": status,
                "attempts": 0,
                "last_attempt": None
            })
        self.save_queue()
        
    def update_status(self, queue_id: int, from_status: str, to_status: str):
        """Update email status in queue"""
        for i, item in enumerate(self.queue[from_status]):
            if item["id"] == queue_id:
                item["status"] = to_status
                item["updated_at"] = datetime.now().isoformat()
                self.queue[to_status].append(item)
                self.queue[from_status].pop(i)
                self.save_queue()
                break

class AdvancedEmailListener:
    """Advanced email listener with configurable features"""
    
    def __init__(self):
        self.config_manager = CONFIG_MANAGER
        self.config = CONFIG
        self.verifier = EmailVerifier()
        self.consent_manager = ConsentManager()
        self.queue_manager = EmailQueueManager()
        
        self.state = self.load_state()
        self.setup_logging()
        
        # Financial/Payment keywords for detection
        self.financial_keywords = [
            'emburse', 'spend', 'sort code', 'bac', 'iban', 'bic', 
            'password', 'passwords', 'overdue payment', 'transfer', 
            'outstanding payment', 'invoice payment', 'statement', 
            'remittance', 'bank', 'quotes', 'payments due', 
            'client refunds', 'refund', 'payment', 'invoice', 
            'wire transfer', 'swift', 'account number', 'routing number',
            'payment confirmation', 'payment received', 'payment pending',
            'payment failed', 'transaction', 'billing', 'receipt',
            'payable', 'receivable', 'credit', 'debit', 'balance due',
            'amount due', 'past due', 'payment reminder', 'final notice',
            'collection', 'debt', 'settlement', 'wire', 'ach', 'eft',
            'direct deposit', 'bank details', 'account details',
            'payment method', 'payment information', 'financial'
        ]
        
    def setup_logging(self):
        """Setup advanced logging from config"""
        log_config = self.config.get("logging", {})
        log_level = getattr(logging, log_config.get("level", "INFO"))
        log_format = log_config.get("format", "%(asctime)s - %(levelname)s - %(message)s")
        
        logs_dir = self.config_manager.get("output.logs_folder", "data/logs")
        os.makedirs(logs_dir, exist_ok=True)
        
        logging.basicConfig(
            level=log_level,
            format=log_format,
            handlers=[
                logging.FileHandler(os.path.join(logs_dir, 'advanced_listener.log')),
                logging.StreamHandler()
            ]
        )
        
    def load_state(self) -> Dict:
        """Load previous state"""
        state_path = self.config_manager.get("processing.state_path")
        if os.path.exists(state_path):
            try:
                with open(state_path, "r") as f:
                    return json.load(f)
            except Exception as e:
                logging.error(f"Failed to load state: {e}")
                
        return {
            "last_uid": None,
            "last_run": None,
            "cursor": 0,
            "daily_counts": {},
            "tenant_daily_count": 0,
            "processed_emails": 0
        }
        
    def save_state(self):
        """Save current state"""
        state_path = self.config_manager.get("processing.state_path")
        try:
            os.makedirs(os.path.dirname(state_path), exist_ok=True)
            with open(state_path, "w") as f:
                json.dump(self.state, f, indent=2)
        except Exception as e:
            logging.error(f"Failed to save state: {e}")
            
    def send_telegram(self, msg: str, attachments: List = None):
        """Send Telegram notification with attachments"""
        telegram_config = self.config_manager.get("notifications.telegram", {})
        if not telegram_config.get("enabled", False):
            return
            
        try:
            bot = telegram.Bot(token=telegram_config.get("token"))
            bot.send_message(
                chat_id=telegram_config.get("chat_id"),
                text=msg[:4000]  # Telegram message limit
            )
        except Exception as e:
            logging.error(f"Telegram send failed: {e}")
            
    def send_webhook(self, event_data: Dict):
        """Send webhook POST"""
        webhook_config = self.config_manager.get("notifications.webhook", {})
        if not webhook_config.get("enabled", False):
            return
            
        try:
            response = requests.post(
                webhook_config.get("url"),
                json=event_data,
                headers=webhook_config.get("headers", {}),
                timeout=webhook_config.get("timeout", 10)
            )
            if response.status_code != 200:
                logging.error(f"Webhook failed: {response.status_code}")
        except Exception as e:
            logging.error(f"Webhook send failed: {e}")
            
    def email_matches_filters(self, subject: str, sender: str, body_preview: str) -> bool:
        """Advanced email filtering with multiple criteria"""
        filters = self.config_manager.get("filters", {})
        
        # Keyword filters
        if filters.get("keywords"):
            keyword_match = False
            match_fields = filters.get("match_on", ["subject", "from"])
            content = {
                "subject": subject or "",
                "from": sender or "",
                "preview": body_preview or ""
            }
            
            for field in match_fields:
                text = content.get(field, "")
                for keyword in filters["keywords"]:
                    if not filters.get("case_sensitive", False):
                        keyword = keyword.lower()
                        text = text.lower()
                    if keyword in text:
                        keyword_match = True
                        break
                if keyword_match:
                    break
                    
            if not keyword_match and filters.get("notify_on_match_only", False):
                return False
        
        # Domain filters
        sender_domain = sender.split('@')[-1] if '@' in sender else ""
        
        include_domains = filters.get("include_domains", [])
        if include_domains and sender_domain not in include_domains:
            return False
            
        exclude_domains = filters.get("exclude_domains", [])
        if exclude_domains and sender_domain in exclude_domains:
            return False
            
        # Company-only filter
        if filters.get("company_only", False):
            company_domain = filters.get("company_domain")
            if not company_domain:
                company_domain = self.config_manager.get("email.user", "").split('@')[-1]
            if sender_domain != company_domain:
                return False
                
        return True
        
    def decode_mime_words(self, s: str) -> str:
        """Decode MIME encoded words"""
        try:
            decoded = decode_header(s)
            return ''.join([str(t[0], t[1] or 'utf-8') if isinstance(t[0], bytes) else str(t[0]) for t in decoded])
        except Exception:
            return s
            
    def get_body_preview(self, msg) -> str:
        """Extract body preview from email"""
        body = ""
        if msg.is_multipart():
            for part in msg.walk():
                content_type = part.get_content_type()
                content_disposition = str(part.get("Content-Disposition"))
                
                if content_type == "text/plain" and "attachment" not in content_disposition:
                    body = part.get_payload(decode=True)
                    break
        else:
            body = msg.get_payload(decode=True)
            
        if body:
            try:
                return body.decode('utf-8', errors='ignore')[:500]
            except:
                return str(body)[:500]
        return ""
        
    def extract_email_address(self, from_header: str) -> str:
        """Extract email address from From header"""
        match = re.search(r'<(.+?)>', from_header)
        if match:
            return match.group(1)
        return from_header
    
    def detect_financial_content(self, subject: str, body: str, sender: str) -> Dict:
        """Detect financial/payment-related content in email"""
        result = {
            "is_financial": False,
            "matched_keywords": [],
            "priority": "normal",
            "category": None,
            "risk_level": "low"
        }
        
        # Combine all text for searching
        combined_text = f"{subject} {body} {sender}".lower()
        
        # Check for financial keywords
        for keyword in self.financial_keywords:
            if keyword.lower() in combined_text:
                result["matched_keywords"].append(keyword)
                result["is_financial"] = True
        
        if not result["is_financial"]:
            return result
        
        # Categorize financial email type
        if any(k in combined_text for k in ['overdue', 'past due', 'final notice', 'collection']):
            result["category"] = "urgent_payment"
            result["priority"] = "high"
            result["risk_level"] = "high"
        elif any(k in combined_text for k in ['invoice', 'payment due', 'amount due', 'outstanding']):
            result["category"] = "invoice"
            result["priority"] = "high"
            result["risk_level"] = "medium"
        elif any(k in combined_text for k in ['refund', 'client refunds', 'payment received']):
            result["category"] = "refund"
            result["priority"] = "medium"
            result["risk_level"] = "low"
        elif any(k in combined_text for k in ['iban', 'bic', 'swift', 'sort code', 'account number', 'bank details']):
            result["category"] = "banking_info"
            result["priority"] = "high"
            result["risk_level"] = "high"
        elif any(k in combined_text for k in ['password', 'passwords', 'account details']):
            result["category"] = "credentials"
            result["priority"] = "critical"
            result["risk_level"] = "critical"
        elif any(k in combined_text for k in ['statement', 'remittance', 'receipt', 'confirmation']):
            result["category"] = "statement"
            result["priority"] = "medium"
            result["risk_level"] = "low"
        elif any(k in combined_text for k in ['transfer', 'wire', 'ach', 'eft', 'direct deposit']):
            result["category"] = "transfer"
            result["priority"] = "high"
            result["risk_level"] = "medium"
        elif any(k in combined_text for k in ['emburse', 'spend']):
            result["category"] = "expense_management"
            result["priority"] = "medium"
            result["risk_level"] = "low"
        else:
            result["category"] = "general_financial"
            result["priority"] = "medium"
            result["risk_level"] = "low"
        
        return result

    def run_processing_cycle(self):
        """Main processing cycle"""
        try:
            logging.info("Starting processing cycle")
            
            # Check time window
            if not self.is_in_time_window():
                logging.info("Outside processing time window")
                return
                
            # Extract via IMAP
            if self.config_manager.get("listeners.imap", True):
                self.extract_via_imap()
                
            self.save_state()
            logging.info("Processing cycle completed")
            
        except Exception as e:
            logging.error(f"Processing cycle failed: {e}")
            
    def extract_via_imap(self):
        """Extract emails via IMAP"""
        email_config = self.config_manager.get("email", {})
        
        try:
            mail = imaplib.IMAP4_SSL(
                email_config["host"],
                timeout=email_config.get("imap_timeout", 30)
            )
            mail.login(email_config["user"], email_config["password"])
            
            folders = email_config.get("folders", ["INBOX"])
            for folder in folders:
                try:
                    mail.select(folder)
                    self.process_imap_folder(mail, folder)
                except Exception as e:
                    logging.error(f"Failed to process folder {folder}: {e}")
                    
            mail.logout()
        except Exception as e:
            logging.error(f"IMAP connection failed: {e}")
            
    def process_imap_folder(self, mail, folder: str):
        """Process emails in specific IMAP folder"""
        try:
            typ, data = mail.search(None, "UNSEEN")
            for num in data[0].split():
                typ, msg_data = mail.fetch(num, '(RFC822)')
                raw_email = msg_data[0][1]
                msg = email.message_from_bytes(raw_email)
                
                self.process_single_email(msg, folder, mail, num)
        except Exception as e:
            logging.error(f"Failed to process folder {folder}: {e}")
            
    def process_single_email(self, msg, folder: str, mail=None, num=None):
        """Process single email with all advanced features"""
        subject = self.decode_mime_words(msg.get("Subject", ""))
        sender = msg.get("From", "")
        body_preview = self.get_body_preview(msg)
        email_address = self.extract_email_address(sender)
        
        # Email verification
        verification_result = self.verifier.verify_email(email_address)
        
        # Financial content detection
        financial_result = self.detect_financial_content(subject, body_preview, sender)
        
        # Consent check
        if not self.consent_manager.is_consented(email_address):
            logging.info(f"Email from {sender} rejected - no consent")
            return
            
        # Filter matching
        if not self.email_matches_filters(subject, sender, body_preview):
            return
            
        # Create event data
        event_data = {
            "subject": subject,
            "from": sender,
            "email_address": email_address,
            "preview": body_preview,
            "folder": folder,
            "verification_tier": verification_result["tier"],
            "timestamp": datetime.now().isoformat(),
            "message_id": msg.get("Message-ID", ""),
            "is_financial": financial_result["is_financial"],
            "financial_category": financial_result["category"],
            "financial_priority": financial_result["priority"],
            "financial_risk_level": financial_result["risk_level"],
            "matched_financial_keywords": financial_result["matched_keywords"]
        }
        
        # Enhanced notifications with financial info
        notification_msg = f"📧 [MATCH] Subject: {subject}\nFrom: {sender}\nTier: {verification_result['tier']}"
        
        if financial_result["is_financial"]:
            priority_emoji = {
                "critical": "🚨",
                "high": "⚠️",
                "medium": "💰",
                "normal": "💵"
            }.get(financial_result["priority"], "💵")
            
            notification_msg += f"\n\n{priority_emoji} FINANCIAL EMAIL DETECTED"
            notification_msg += f"\nCategory: {financial_result['category']}"
            notification_msg += f"\nPriority: {financial_result['priority'].upper()}"
            notification_msg += f"\nRisk Level: {financial_result['risk_level'].upper()}"
            notification_msg += f"\nKeywords: {', '.join(financial_result['matched_keywords'][:5])}"
            
            # Log financial email separately
            self.log_financial_email(event_data, financial_result)
        
        self.send_telegram(notification_msg)
        self.send_webhook(event_data)
        
        # Log to multiple outputs
        self.log_to_outputs(event_data, verification_result)
        
        # Perform actions (with priority handling for financial emails)
        if mail and num:
            self.perform_email_actions(mail, num, financial_result)
            
        self.state["processed_emails"] = self.state.get("processed_emails", 0) + 1
        
    def perform_email_actions(self, mail, num, financial_result=None):
        """Perform actions on email (mark read, move, etc.)"""
        actions_config = self.config_manager.get("actions", {})
        
        # Mark as important/flagged if financial and high priority
        if financial_result and financial_result.get("is_financial"):
            if financial_result.get("priority") in ["critical", "high"]:
                try:
                    mail.store(num, '+FLAGS', '\\Flagged')
                    logging.info(f"Flagged financial email with {financial_result['priority']} priority")
                except Exception as e:
                    logging.error(f"Failed to flag email: {e}")
        
        if actions_config.get("mark_read", True):
            mail.store(num, '+FLAGS', '\\Seen')
            
        move_to = actions_config.get("move_to")
        
        # Move financial emails to special folder if configured
        if financial_result and financial_result.get("is_financial"):
            financial_folder = actions_config.get("financial_folder", "Financial")
            if financial_folder:
                try:
                    mail.copy(num, financial_folder)
                    logging.info(f"Copied financial email to {financial_folder}")
                except Exception as e:
                    logging.debug(f"Could not copy to financial folder: {e}")
        
        if move_to:
            try:
                mail.copy(num, move_to)
                if actions_config.get("delete_after_process", False):
                    mail.store(num, '+FLAGS', '\\Deleted')
            except Exception as e:
                logging.error(f"Move failed: {e}")
                
    def log_financial_email(self, event_data: Dict, financial_result: Dict):
        """Log financial emails to separate file for tracking"""
        financial_log = self.config_manager.get("output.logs_folder", "data/logs")
        financial_csv = os.path.join(financial_log, "financial_emails.csv")
        
        os.makedirs(financial_log, exist_ok=True)
        
        file_exists = os.path.isfile(financial_csv)
        try:
            with open(financial_csv, 'a', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                if not file_exists:
                    writer.writerow([
                        'timestamp', 'subject', 'from', 'email_address', 
                        'category', 'priority', 'risk_level', 'matched_keywords',
                        'verification_tier', 'folder'
                    ])
                writer.writerow([
                    event_data['timestamp'],
                    event_data['subject'],
                    event_data['from'],
                    event_data['email_address'],
                    financial_result['category'],
                    financial_result['priority'],
                    financial_result['risk_level'],
                    ', '.join(financial_result['matched_keywords']),
                    event_data['verification_tier'],
                    event_data['folder']
                ])
        except Exception as e:
            logging.error(f"Failed to log financial email: {e}")
        
        # Also create a JSON log for detailed tracking
        financial_json = os.path.join(financial_log, "financial_emails.json")
        try:
            existing_data = []
            if os.path.exists(financial_json):
                with open(financial_json, 'r') as f:
                    existing_data = json.load(f)
            
            financial_entry = {
                "timestamp": event_data['timestamp'],
                "subject": event_data['subject'],
                "from": event_data['from'],
                "email_address": event_data['email_address'],
                "preview": event_data['preview'][:200],
                "financial_analysis": financial_result,
                "verification_tier": event_data['verification_tier'],
                "folder": event_data['folder'],
                "message_id": event_data.get('message_id', '')
            }
            
            existing_data.append(financial_entry)
            
            with open(financial_json, 'w') as f:
                json.dump(existing_data, f, indent=2)
        except Exception as e:
            logging.error(f"Failed to log financial email to JSON: {e}")
    
    def log_to_outputs(self, event_data: Dict, verification_result: Dict):
        """Log to multiple output formats"""
        self.log_to_csv(event_data)
        self.log_to_json(event_data, verification_result)
        self.log_to_txt(event_data)
        
    def log_to_csv(self, event_data: Dict):
        """Log to messages CSV"""
        csv_file = self.config_manager.get("output.messages_csv")
        os.makedirs(os.path.dirname(csv_file), exist_ok=True)
        
        file_exists = os.path.isfile(csv_file)
        with open(csv_file, 'a', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            if not file_exists:
                writer.writerow(['timestamp', 'subject', 'from', 'email_address', 'folder', 'verification_tier'])
            writer.writerow([
                event_data['timestamp'],
                event_data['subject'],
                event_data['from'],
                event_data['email_address'],
                event_data['folder'],
                event_data['verification_tier']
            ])
            
    def log_to_json(self, event_data: Dict, verification_result: Dict):
        """Log to rich JSON format"""
        json_file = self.config_manager.get("output.rich_json")
        os.makedirs(os.path.dirname(json_file), exist_ok=True)
        
        data = {
            "address": event_data["email_address"],
            "metadata": event_data,
            "verification": verification_result,
            "processing_timestamp": datetime.now().isoformat()
        }
        
        # Load existing data or create new
        existing_data = {}
        if os.path.exists(json_file):
            try:
                with open(json_file, 'r') as f:
                    existing_data = json.load(f)
            except:
                existing_data = {}
        
        # Update with new data
        email_key = event_data["email_address"]
        existing_data[email_key] = data
        
        with open(json_file, 'w') as f:
            json.dump(existing_data, f, indent=2)
            
    def log_to_txt(self, event_data: Dict):
        """Log to addresses TXT"""
        txt_file = self.config_manager.get("output.addresses_txt")
        os.makedirs(os.path.dirname(txt_file), exist_ok=True)
        
        email_address = event_data["email_address"]
        with open(txt_file, 'a', encoding='utf-8') as f:
            f.write(f"{email_address}\n")
            
    def is_in_time_window(self) -> bool:
        """Check if current time is within processing window"""
        time_config = self.config_manager.get("processing.time_window", {})
        if not time_config.get("enabled", False):
            return True
            
        try:
            now = datetime.now()
            start_time = datetime.strptime(time_config["start"], "%H:%M").time()
            end_time = datetime.strptime(time_config["end"], "%H:%M").time()
            
            return start_time <= now.time() <= end_time
        except Exception as e:
            logging.error(f"Time window check failed: {e}")
            return True

    def run(self):
        """Main run method with scheduling"""
        mode = self.config_manager.get("sending.mode", "immediate")
        check_interval = self.config_manager.get("listeners.check_interval", 60)
        
        if mode == "immediate":
            self.run_processing_cycle()
        else:
            logging.info(f"Starting scheduled processing with {mode} mode")
            while True:
                self.run_processing_cycle()
                time.sleep(check_interval)

# Main execution
if __name__ == "__main__":
    print("[*] Starting Advanced Email Listener...")
    
    try:
        listener = AdvancedEmailListener()
        listener.run()
    except KeyboardInterrupt:
        print("\n[!] Stopping listener...")
    except Exception as e:
        print(f"[X] Failed to start listener: {e}")
        logging.error(f"Failed to start listener: {e}")