import os
import sys
from pathlib import Path

os.environ.setdefault("GUARDIAN_NO_LOGIN", "1")      # test tanpa password memakai web terbuka (api/auth.py)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
