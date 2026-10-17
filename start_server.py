import uvicorn
import sys
sys.stdout.reconfigure(encoding='utf-8')
sys.stderr.reconfigure(encoding='utf-8')
uvicorn.run('app:app', host='0.0.0.0', port=8000)