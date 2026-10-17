import os, sys
BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
from a2wsgi import ASGIMiddleware
from app import app as _fastapi_app
application = ASGIMiddleware(_fastapi_app)
EOF