"""
BondUnity Instant Public HTTPS
Makes your localhost instantly accessible worldwide with HTTPS
"""

import subprocess
import sys
import os
import time
import threading

def check_ngrok():
    """Check if ngrok is installed"""
    try:
        result = subprocess.run(['ngrok', 'version'], capture_output=True, text=True)
        return True
    except:
        return False

def install_ngrok():
    """Guide user to install ngrok"""
    print("\n❌ Ngrok not found!")
    print("\n📥 INSTALL NGROK:")
    print("=" * 60)
    print("\n1. Go to: https://ngrok.com/download")
    print("2. Download for Windows")
    print("3. Extract ngrok.exe")
    print("4. Move to: C:\\Windows\\System32\\ (or add to PATH)")
    print("\n5. Sign up at: https://dashboard.ngrok.com/signup")
    print("6. Get your authtoken from: https://dashboard.ngrok.com/get-started/your-authtoken")
    print("7. Run: ngrok config add-authtoken YOUR_TOKEN")
    print("\n" + "=" * 60)
    
    input("\nPress Enter after installing ngrok...")
    
    if check_ngrok():
        print("✅ Ngrok installed successfully!")
        return True
    else:
        print("❌ Ngrok still not found. Please install it manually.")
        return False

def start_fastapi():
    """Start FastAPI server"""
    print("\n🚀 Starting BondUnity server...")
    
    # Start FastAPI in background
    if sys.platform == 'win32':
        subprocess.Popen(['python', 'app.py'], 
                        creationflags=subprocess.CREATE_NEW_CONSOLE)
    else:
        subprocess.Popen(['python3', 'app.py'])
    
    print("✅ Server starting on http://localhost:8000")
    print("⏳ Waiting for server to be ready...")
    time.sleep(5)

def start_ngrok():
    """Start ngrok tunnel"""
    print("\n🌐 Creating public HTTPS tunnel...")
    print("=" * 60)
    
    try:
        # Start ngrok
        process = subprocess.Popen(
            ['ngrok', 'http', '8000', '--log=stdout'],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        
        print("✅ Ngrok tunnel started!")
        print("\n⏳ Getting public URL...")
        time.sleep(3)
        
        # Get ngrok URL from API
        import urllib.request
        import json
        
        try:
            with urllib.request.urlopen('http://localhost:4040/api/tunnels') as response:
                data = json.loads(response.read())
                if data['tunnels']:
                    public_url = data['tunnels'][0]['public_url']
                    
                    print("\n" + "=" * 60)
                    print("🎉 BONDUNITY IS NOW PUBLIC!")
                    print("=" * 60)
                    print(f"\n✅ Public URL: {public_url}")
                    print(f"✅ HTTPS: Enabled")
                    print(f"✅ Access: Worldwide")
                    print("\n" + "=" * 60)
                    print("\nYour BondUnity platform is now accessible from:")
                    print("- Any device")
                    print("- Any location")
                    print("- Any network")
                    print("\nShare this URL with anyone!")
                    print("\n⚠️ Note: This URL is temporary and will change when you restart.")
                    print("For permanent hosting, use Railway or Render (see README_DEPLOYMENT.md)")
                    print("\n" + "=" * 60)
                    
                    # Keep running
                    print("\n🔄 Tunnel is active. Press Ctrl+C to stop.")
                    process.wait()
        except:
            print("\n⚠️ Could not get URL automatically.")
            print("Check ngrok dashboard at: http://localhost:4040")
            process.wait()
            
    except KeyboardInterrupt:
        print("\n\n🛑 Stopping tunnel...")
        process.terminate()
        print("✅ Tunnel stopped")

def main():
    print("\n" + "=" * 60)
    print("🚀 BONDUNITY INSTANT PUBLIC HTTPS")
    print("=" * 60)
    print("\nThis will make your BondUnity instantly accessible")
    print("worldwide with HTTPS in under 1 minute!")
    print("\n" + "=" * 60)
    
    # Check ngrok
    if not check_ngrok():
        if not install_ngrok():
            print("\n❌ Cannot proceed without ngrok")
            input("\nPress Enter to exit...")
            return
    
    print("\n✅ Ngrok is ready!")
    
    # Start FastAPI
    start_fastapi()
    
    # Start ngrok
    start_ngrok()

if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n✅ Stopped")
    except Exception as e:
        print(f"\n❌ Error: {e}")
        input("\nPress Enter to exit...")
