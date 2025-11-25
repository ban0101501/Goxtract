import json
import os
from typing import Optional, Dict, Any
import msal
import requests
from datetime import datetime

class OAuthDeviceFlow:
    """Handle OAuth Device Flow authentication for Microsoft 365"""
    
    def __init__(self, config_path: str = "config.json"):
        self.config = self._load_config(config_path)
        graph_config = self.config.get("graph", {})
        self.client_id = graph_config.get("client_id")
        self.tenant = graph_config.get("tenant_id", "common")
        self.scopes = graph_config.get("scopes", [
            "https://graph.microsoft.com/Mail.Read",
            "https://graph.microsoft.com/Contacts.Read",
            "https://graph.microsoft.com/Organization.Read.All",
            "https://graph.microsoft.com/Files.Read.All"
        ])
        
        if not self.client_id:
            raise ValueError("client_id must be configured in config.json under graph.client_id")
        
        self.app = None
    
    def _load_config(self, config_path: str) -> Dict[str, Any]:
        """Load configuration from JSON file"""
        if os.path.exists(config_path):
            with open(config_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        return {}
    
    def authenticate(self) -> Optional[Dict[str, Any]]:
        """Authenticate using Device Flow"""
        try:
            self.app = msal.PublicClientApplication(
                client_id=self.client_id,
                authority=f"https://login.microsoftonline.com/{self.tenant}"
            )
            
            flow = self.app.initiate_device_flow(scopes=self.scopes)
            if "user_code" not in flow:
                print(f"[ERROR] Failed to create device flow: {flow.get('error_description', 'Unknown error')}")
                return None
            
            print(f"\n[*] Device Code: {flow['user_code']}")
            print(f"[*] Visit: {flow['verification_uri']}")
            print(f"[*] Enter the code above to authenticate")
            
            token = self.app.acquire_token_by_device_flow(flow)
            
            if "access_token" in token:
                return token
            else:
                print(f"[ERROR] Authentication failed: {token.get('error_description', 'Unknown error')}")
                return None
                
        except Exception as e:
            print(f"[ERROR] OAuth authentication error: {str(e)}")
            return None


def get_user_email_from_token(token: Dict[str, Any]) -> Optional[str]:
    """Extract user email from OAuth token"""
    try:
        if not token or "access_token" not in token:
            return None
        
        headers = {
            "Authorization": f"Bearer {token['access_token']}",
            "Content-Type": "application/json"
        }
        
        response = requests.get(
            "https://graph.microsoft.com/v1.0/me",
            headers=headers,
            timeout=10
        )
        
        if response.status_code == 200:
            user_data = response.json()
            return user_data.get("userPrincipalName") or user_data.get("mail")
        else:
            print(f"[ERROR] Failed to get user info: {response.status_code}")
            return None
            
    except Exception as e:
        print(f"[ERROR] Error extracting email from token: {str(e)}")
        return None
