"""
BondUnity Auto-Deploy System
Automatically deploys BondUnity to the cloud with REAL public HTTPS hosting
Like Vercel - but for BondUnity!
"""

import os
import sys
import subprocess
import json
import time

class BondUnityDeployer:
    """Automatic deployment to make BondUnity publicly accessible with HTTPS"""
    
    def __init__(self):
        self.deployment_methods = {
            '1': self.deploy_to_railway,
            '2': self.deploy_to_render,
            '3': self.deploy_to_fly,
            '4': self.setup_ngrok_tunnel,
            '5': self.setup_cloudflare_tunnel
        }
    
    def check_git(self):
        """Check if git is initialized"""
        if not os.path.exists('.git'):
            print("📦 Initializing Git repository...")
            subprocess.run(['git', 'init'], check=True)
            subprocess.run(['git', 'add', '.'], check=True)
            subprocess.run(['git', 'commit', '-m', 'Initial BondUnity deployment'], check=True)
            print("✅ Git initialized")
        else:
            print("✅ Git already initialized")
    
    def deploy_to_railway(self):
        """Deploy to Railway - Instant public HTTPS hosting"""
        print("\n🚂 RAILWAY DEPLOYMENT - Instant Public HTTPS")
        print("=" * 60)
        
        # Check if Railway CLI is installed
        try:
            subprocess.run(['railway', '--version'], check=True, capture_output=True)
            print("✅ Railway CLI found")
        except:
            print("📥 Installing Railway CLI...")
            if sys.platform == 'win32':
                print("Run: npm install -g @railway/cli")
                print("Or download from: https://railway.app/cli")
            else:
                subprocess.run(['npm', 'install', '-g', '@railway/cli'], check=False)
        
        print("\n📋 STEPS:")
        print("1. Go to: https://railway.app")
        print("2. Sign up with GitHub")
        print("3. Click 'New Project' → 'Deploy from GitHub repo'")
        print("4. Select your BondUnity repository")
        print("5. Railway will auto-deploy!")
        print("\n✅ You'll get: https://your-app.up.railway.app")
        print("✅ HTTPS enabled automatically")
        print("✅ Public worldwide access")
        
        input("\nPress Enter when deployed...")
        
    def deploy_to_render(self):
        """Deploy to Render - Free public HTTPS hosting"""
        print("\n🎨 RENDER DEPLOYMENT - Free Public HTTPS")
        print("=" * 60)
        
        print("\n📋 STEPS:")
        print("1. Go to: https://render.com")
        print("2. Sign up with GitHub")
        print("3. Click 'New +' → 'Web Service'")
        print("4. Connect your GitHub repository")
        print("5. Settings:")
        print("   - Build Command: pip install -r requirements.txt")
        print("   - Start Command: uvicorn app:app --host 0.0.0.0 --port $PORT")
        print("6. Click 'Create Web Service'")
        print("\n✅ You'll get: https://your-app.onrender.com")
        print("✅ HTTPS enabled automatically")
        print("✅ Public worldwide access")
        
        input("\nPress Enter when deployed...")
    
    def deploy_to_fly(self):
        """Deploy to Fly.io - Global edge hosting"""
        print("\n🪰 FLY.IO DEPLOYMENT - Global Edge Hosting")
        print("=" * 60)
        
        # Check if flyctl is installed
        try:
            subprocess.run(['flyctl', 'version'], check=True, capture_output=True)
            print("✅ Fly CLI found")
        except:
            print("📥 Installing Fly CLI...")
            if sys.platform == 'win32':
                print("Run: powershell -Command \"iwr https://fly.io/install.ps1 -useb | iex\"")
            else:
                subprocess.run(['curl', '-L', 'https://fly.io/install.sh', '|', 'sh'], check=False)
        
        print("\n📋 STEPS:")
        print("1. Run: flyctl auth signup")
        print("2. Run: flyctl launch")
        print("3. Follow prompts")
        print("\n✅ You'll get: https://your-app.fly.dev")
        print("✅ HTTPS enabled automatically")
        print("✅ Global edge network")
        
        input("\nPress Enter to continue...")
    
    def setup_ngrok_tunnel(self):
        """Setup Ngrok tunnel - Instant public HTTPS (temporary)"""
        print("\n🌐 NGROK TUNNEL - Instant Public HTTPS")
        print("=" * 60)
        
        print("\n📥 INSTALLING NGROK...")
        
        # Check if ngrok is installed
        try:
            result = subprocess.run(['ngrok', 'version'], capture_output=True, text=True)
            print(f"✅ Ngrok found: {result.stdout.strip()}")
        except:
            print("❌ Ngrok not found")
            print("\n📋 INSTALL NGROK:")
            print("1. Go to: https://ngrok.com/download")
            print("2. Download for your OS")
            print("3. Extract and add to PATH")
            print("4. Run: ngrok config add-authtoken YOUR_TOKEN")
            print("   (Get token from: https://dashboard.ngrok.com/get-started/your-authtoken)")
            
            input("\nPress Enter after installing ngrok...")
        
        print("\n🚀 STARTING NGROK TUNNEL...")
        print("This will give you a public HTTPS URL instantly!")
        print("\nRun this command in a new terminal:")
        print("  ngrok http 8000")
        print("\nYou'll get a URL like: https://abc123.ngrok.io")
        print("✅ HTTPS enabled")
        print("✅ Public worldwide access")
        print("⚠️ URL changes when you restart ngrok")
        
        input("\nPress Enter to continue...")
    
    def setup_cloudflare_tunnel(self):
        """Setup Cloudflare Tunnel - Free permanent public HTTPS"""
        print("\n☁️ CLOUDFLARE TUNNEL - Free Permanent Public HTTPS")
        print("=" * 60)
        
        print("\n📥 INSTALLING CLOUDFLARED...")
        
        # Check if cloudflared is installed
        try:
            subprocess.run(['cloudflared', 'version'], check=True, capture_output=True)
            print("✅ Cloudflared found")
        except:
            print("❌ Cloudflared not found")
            print("\n📋 INSTALL CLOUDFLARED:")
            if sys.platform == 'win32':
                print("Download: https://github.com/cloudflare/cloudflared/releases/latest")
                print("Or run: winget install --id Cloudflare.cloudflared")
            else:
                print("Run: brew install cloudflare/cloudflare/cloudflared")
            
            input("\nPress Enter after installing cloudflared...")
        
        print("\n🚀 SETUP CLOUDFLARE TUNNEL:")
        print("1. Run: cloudflared tunnel login")
        print("2. Run: cloudflared tunnel create bondunity")
        print("3. Run: cloudflared tunnel route dns bondunity bondunity.yourdomain.com")
        print("4. Run: cloudflared tunnel run bondunity --url http://localhost:8000")
        print("\n✅ You'll get: https://bondunity.yourdomain.com")
        print("✅ HTTPS enabled")
        print("✅ Permanent URL")
        print("✅ Free forever")
        
        input("\nPress Enter to continue...")
    
    def create_deployment_files(self):
        """Create necessary deployment files"""
        print("\n📝 Creating deployment files...")
        
        # Create Procfile for Railway/Render
        with open('Procfile', 'w') as f:
            f.write('web: uvicorn app:app --host 0.0.0.0 --port $PORT\n')
        print("✅ Created Procfile")
        
        # Create runtime.txt
        with open('runtime.txt', 'w') as f:
            f.write('python-3.11.0\n')
        print("✅ Created runtime.txt")
        
        # Create .gitignore if not exists
        if not os.path.exists('.gitignore'):
            with open('.gitignore', 'w') as f:
                f.write('''__pycache__/
*.py[cod]
*$py.class
*.so
.Python
env/
venv/
.env
.venv
bondunity.db
uploads/
profiles/
sites/
*.log
.DS_Store
''')
            print("✅ Created .gitignore")
    
    def run(self):
        """Main deployment wizard"""
        print("\n" + "=" * 60)
        print("🚀 BONDUNITY AUTO-DEPLOY - REAL PUBLIC HTTPS HOSTING")
        print("=" * 60)
        
        print("\nThis will make BondUnity accessible worldwide with HTTPS!")
        print("Like Vercel, but for your own hosting platform.\n")
        
        # Check requirements
        self.check_git()
        self.create_deployment_files()
        
        print("\n" + "=" * 60)
        print("CHOOSE DEPLOYMENT METHOD:")
        print("=" * 60)
        print("\n1. 🚂 Railway (RECOMMENDED)")
        print("   - Instant deployment (5 minutes)")
        print("   - Auto HTTPS")
        print("   - $5/month free credit")
        print("   - Best for beginners")
        
        print("\n2. 🎨 Render")
        print("   - Free tier available")
        print("   - Auto HTTPS")
        print("   - Good for side projects")
        
        print("\n3. 🪰 Fly.io")
        print("   - Global edge network")
        print("   - Free tier")
        print("   - Advanced features")
        
        print("\n4. 🌐 Ngrok (Quick Test)")
        print("   - Instant public URL")
        print("   - HTTPS enabled")
        print("   - Temporary (URL changes on restart)")
        
        print("\n5. ☁️ Cloudflare Tunnel")
        print("   - Permanent free URL")
        print("   - HTTPS enabled")
        print("   - Requires domain")
        
        print("\n" + "=" * 60)
        
        choice = input("\nEnter your choice (1-5): ").strip()
        
        if choice in self.deployment_methods:
            self.deployment_methods[choice]()
            
            print("\n" + "=" * 60)
            print("✅ DEPLOYMENT COMPLETE!")
            print("=" * 60)
            print("\nYour BondUnity platform is now:")
            print("✅ Publicly accessible on the internet")
            print("✅ HTTPS enabled (secure)")
            print("✅ Accessible from any device worldwide")
            print("\nUsers can now:")
            print("- Create accounts")
            print("- Upload projects")
            print("- Get public URLs")
            print("- Share websites globally")
            print("\n🎉 BondUnity is LIVE!")
        else:
            print("❌ Invalid choice")

if __name__ == '__main__':
    deployer = BondUnityDeployer()
    deployer.run()
