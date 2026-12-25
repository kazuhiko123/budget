import os
import secrets
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
os.chdir(root)
libs = root / "packages"
sys.path[:0] = [str(libs), str(root)]
if not (libs / ".ready").exists():
    subprocess.run([sys.executable, "-m", "pip", "install", "--target", str(libs),
                    "--upgrade", "-r", "requirements.txt", "--disable-pip-version-check",
                    "--use-deprecated=legacy-certs"], check=True)
    (libs / ".ready").touch()

import uvicorn
from db import initialize
from app import app

mode = sys.argv[1] if len(sys.argv) > 1 else "personal"
ports = {"personal": 55571, "demo": 55572, "test": 55573, "defense": 55574}
if mode not in ports:
    raise SystemExit("Допустимые режимы: personal, demo, test, defense")
port = ports[mode]
directory = "demo_v2" if mode == "demo" else mode
base = Path(os.environ["LOCALAPPDATA"]) / "FamilyBudgetORIS" / directory
base.mkdir(exist_ok=True, parents=True)
pg = Path(os.environ.get("PGBIN", r"C:\Program Files\PostgreSQL\18\bin"))
cluster = base / "db"
secret = base / "password.txt"
if not secret.exists():
    secret.write_text(secrets.token_hex(32), encoding="ascii")
password = secret.read_text(encoding="ascii").strip()
if not (cluster / "PG_VERSION").exists():
    subprocess.run([pg / "initdb.exe", "-D", cluster, "-U", "budget", "--locale=C",
                    "-E", "UTF8", "-A", "scram-sha-256", "--pwfile", secret], check=True)
ctl = [pg / "pg_ctl.exe", "-D", cluster]
os.environ["DATABASE_URL"] = f"postgresql://budget:{password}@127.0.0.1:{port}/postgres"
started = subprocess.run(ctl + ["status"], stdout=subprocess.DEVNULL).returncode != 0
if started:
    subprocess.run(ctl + ["-l", base / "postgres.log", "-o", f"-p {port} -h 127.0.0.1", "-w", "start"], check=True)
try:
    initialize()
    if mode == "test":
        import pytest
        raise SystemExit(pytest.main(["-q", "-p", "no:cacheprovider", "tests"]))
    if mode in ("demo", "defense"):
        from seed import seed
        seed()
    if mode == "defense":
        from scripts.defense import demonstrate
        demonstrate()
        raise SystemExit(0)
    webport = 8011 if mode == "personal" else 8012
    print(f"Откройте http://127.0.0.1:{webport}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=webport, access_log=False)
finally:
    if started:
        subprocess.run(ctl + ["-m", "fast", "-w", "stop"])
