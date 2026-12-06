import os
import sys
import tempfile
from pathlib import Path

# Testit ajetaan väliaikaisella data-hakemistolla ja kaikilla ominaisuuksilla.
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="taikapeili-test-"))
os.environ.setdefault("FEATURES", "weather,calendar,news,prices,energy,heating,camera")
os.environ.setdefault("ELECTRICITY_TRANSFER_DAY", "2.45")
os.environ.setdefault("ELECTRICITY_TRANSFER_NIGHT", "1.72")
os.environ.setdefault("STATIC_DIR", str(Path(__file__).parent / "no-static"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
