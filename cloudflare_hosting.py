"""
BondUnity Cloudflare Pages Integration
FREE unlimited web hosting with Cloudflare Pages
"""

import os
import requests
import json
import zipfile
import io
from pathlib import Path
from typing import Dict, List, Optional
import hashlib
import time

class CloudflarePages:
    """
    Cloudflare Pages API Integration
    FREE hosting with unlimited bandwidth and sites
    """
    
    def __init__(self):
        # Get Cloudflare credentials from environment
        self.account_id = os.environ.get('CLOUDFLARE_ACCOUNT_ID', '')
        self.api_token = os.environ.get('CLOUDFLARE_API_TOKEN', '')
        self.base_url = f"https://api.cloudflare.com/client/v4/accounts/{self.account_id}/pages/projects"
        
        self.headers = {
            'Authorization': f'Bearer {self.api_token}',
            'Content-Type': 'application/json'
        }
        
        print("☁️ Cloudflare Pages initialized")
        print(f"📊 Account ID: {self.account_id[:8]}..." if self.account_id else "[WARN] No account ID set")
    
    def create_project(self, project_name: str, production_branch: str = "main") -> Dict:
        """
        Create a new Cloudflare Pages project
        """
        data = {
            "name": project_name,
            "production_branch": production_branch,
            "build_config": {
                "build_command": "",
                "destination_dir": "/",
                "root_dir": "/"
            }
        }
        
        try:
            response = requests.post(
                self.base_url,
                headers=self.headers,
                json=data
            )
            
            if response.status_code == 200:
                result = response.json()
                project = result.get('result', {})
                
                return {
                    'success': True,
                    'project_name': project.get('name'),
                    'subdomain': project.get('subdomain'),
                    'url': f"https://{project.get('subdomain')}.pages.dev",
                    'id': project.get('id')
                }
            else:
                return {
                    'success': False,
                    'error': response.text
                }
        except Exception as e:
            return {
                'success': False,
                'error': str(e)
            }
    
    def deploy_files(self, project_name: str, files: Dict[str, bytes]) -> Dict:
        """
        Deploy files to Cloudflare Pages
        files: Dict of {filename: content_bytes}
        """
        # Create deployment
        deployment_url = f"{self.base_url}/{project_name}/deployments"
        
        # Prepare manifest
        manifest = {}
        for filename, content in files.items():
            file_hash = hashlib.sha256(content).hexdigest()
            manifest[filename] = file_hash
        
        # Create deployment
        deployment_data = {
            "manifest": manifest
        }
        
        try:
            # Step 1: Create deployment
            response = requests.post(
                deployment_url,
                headers=self.headers,
                json=deployment_data
            )
            
            if response.status_code != 200:
                return {
                    'success': False,
                    'error': f"Deployment creation failed: {response.text}"
                }
            
            result = response.json()
            deployment = result.get('result', {})
            deployment_id = deployment.get('id')
            
            # Step 2: Upload files
            upload_url = f"{deployment_url}/{deployment_id}/files"
            
            # Create multipart form data
            files_to_upload = {}
            for filename, content in files.items():
                files_to_upload[filename] = (filename, content)
            
            upload_response = requests.post(
                upload_url,
                headers={'Authorization': f'Bearer {self.api_token}'},
                files=files_to_upload
            )
            
            if upload_response.status_code == 200:
                return {
                    'success': True,
                    'deployment_id': deployment_id,
                    'url': deployment.get('url'),
                    'message': 'Deployed successfully to Cloudflare Pages'
                }
            else:
                return {
                    'success': False,
                    'error': f"File upload failed: {upload_response.text}"
                }
                
        except Exception as e:
            return {
                'success': False,
                'error': str(e)
            }
    
    def list_projects(self) -> List[Dict]:
        """
        List all Cloudflare Pages projects
        """
        try:
            response = requests.get(
                self.base_url,
                headers=self.headers
            )
            
            if response.status_code == 200:
                result = response.json()
                projects = result.get('result', [])
                
                return [
                    {
                        'name': p.get('name'),
                        'subdomain': p.get('subdomain'),
                        'url': f"https://{p.get('subdomain')}.pages.dev",
                        'created_on': p.get('created_on')
                    }
                    for p in projects
                ]
            else:
                return []
        except Exception as e:
            print(f"Error listing projects: {e}")
            return []
    
    def delete_project(self, project_name: str) -> bool:
        """
        Delete a Cloudflare Pages project
        """
        try:
            response = requests.delete(
                f"{self.base_url}/{project_name}",
                headers=self.headers
            )
            
            return response.status_code == 200
        except Exception as e:
            print(f"Error deleting project: {e}")
            return False
    
    def get_project_info(self, project_name: str) -> Optional[Dict]:
        """
        Get information about a specific project
        """
        try:
            response = requests.get(
                f"{self.base_url}/{project_name}",
                headers=self.headers
            )
            
            if response.status_code == 200:
                result = response.json()
                project = result.get('result', {})
                
                return {
                    'name': project.get('name'),
                    'subdomain': project.get('subdomain'),
                    'url': f"https://{project.get('subdomain')}.pages.dev",
                    'created_on': project.get('created_on'),
                    'production_branch': project.get('production_branch')
                }
            else:
                return None
        except Exception as e:
            print(f"Error getting project info: {e}")
            return None


# Simple hosting without Cloudflare API (for development)
class SimpleHosting:
    """
    Simple file-based hosting for development
    Falls back when Cloudflare credentials not available
    """
    
    def __init__(self, base_dir: str = "hosted_sites"):
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(exist_ok=True)
        print("[DIR] Simple hosting initialized (development mode)")
    
    def create_project(self, project_name: str) -> Dict:
        """Create a project directory"""
        project_path = self.base_dir / project_name
        project_path.mkdir(exist_ok=True)
        
        return {
            'success': True,
            'project_name': project_name,
            'subdomain': project_name,
            'url': f"http://localhost:8000/hosted/{project_name}",
            'path': str(project_path)
        }
    
    def deploy_files(self, project_name: str, files: Dict[str, bytes]) -> Dict:
        """Save files to project directory"""
        project_path = self.base_dir / project_name
        project_path.mkdir(exist_ok=True)
        
        for filename, content in files.items():
            file_path = project_path / filename
            file_path.parent.mkdir(parents=True, exist_ok=True)
            
            with open(file_path, 'wb') as f:
                f.write(content)
        
        return {
            'success': True,
            'message': f'Deployed {len(files)} files',
            'url': f"http://localhost:8000/hosted/{project_name}"
        }
    
    def list_projects(self) -> List[Dict]:
        """List all project directories"""
        projects = []
        
        for item in self.base_dir.iterdir():
            if item.is_dir():
                projects.append({
                    'name': item.name,
                    'subdomain': item.name,
                    'url': f"http://localhost:8000/hosted/{item.name}",
                    'path': str(item)
                })
        
        return projects
    
    def delete_project(self, project_name: str) -> bool:
        """Delete project directory"""
        project_path = self.base_dir / project_name
        
        if project_path.exists():
            import shutil
            shutil.rmtree(project_path)
            return True
        
        return False
    
    def get_project_info(self, project_name: str) -> Optional[Dict]:
        """Get project info"""
        project_path = self.base_dir / project_name
        
        if project_path.exists():
            return {
                'name': project_name,
                'subdomain': project_name,
                'url': f"http://localhost:8000/hosted/{project_name}",
                'path': str(project_path)
            }
        
        return None


# Initialize the appropriate hosting provider
def get_hosting_provider():
    """
    Get hosting provider based on available credentials
    """
    account_id = os.environ.get('CLOUDFLARE_ACCOUNT_ID')
    api_token = os.environ.get('CLOUDFLARE_API_TOKEN')
    
    if account_id and api_token:
        print("☁️ Using Cloudflare Pages (FREE unlimited hosting)")
        return CloudflarePages()
    else:
        print("[DIR] Using Simple Hosting (development mode)")
        print("[IDEA] Set CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN for Cloudflare Pages")
        return SimpleHosting()


# Global hosting provider
hosting_provider = get_hosting_provider()

print("=" * 60)
print("[NET] BONDUNITY CLOUDFLARE HOSTING")
print("=" * 60)
print("[OK] FREE unlimited bandwidth")
print("[OK] FREE unlimited sites")
print("[OK] FREE SSL/HTTPS")
print("[OK] Global CDN")
print("=" * 60)
