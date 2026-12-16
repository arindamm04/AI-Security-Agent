"""
Run evals/run_golden.py on your own PC against the docker compose stack.

Reads settings from .env (never prints them) and points the eval at the host ports compose publishes.
    .venv\\Scripts\\python scripts\\run_golden_local.py --limit 3 [--update-baseline]
"""
import os
import subprocess
import sys

from dotenv import dotenv_values

env = dict(os.environ)
env.update({k: v for k, v in dotenv_values(".env").items() if v is not None})
env.update({
    "ENV": "local",
    "REDIS_URL": f"redis://localhost:{env.get('REDIS_HOST_PORT', '6379')}",
    "DATABASE_URL": f"postgresql://dbadmin:localpassword@localhost:{env.get('POSTGRES_HOST_PORT', '5432')}/researchdb",
    "TENSORZERO_URL": "http://localhost:3000",
    "PYTHONIOENCODING": "utf-8",
})
sys.exit(subprocess.run([sys.executable, "evals/run_golden.py", *sys.argv[1:]], env=env).returncode)
