"""BookingDesk with the built page and recorded prices, for the browser test (desk/e2e). It uses no
network and no key, and has a new database for each run: python -m bench.goals.serve <port>"""

import sys
import tempfile
from pathlib import Path

import uvicorn
from fastapi.staticfiles import StaticFiles

from agent.api import AgentSettings, create_app
from agent.travel import Travel
from bench.goals.world import TODAY, World

PAGE = Path(__file__).parents[2] / "desk" / "dist"

if __name__ == "__main__":
    travel = Travel("token", "key", World().transport, lambda: TODAY, currency="INR", region="in")
    file = Path(tempfile.mkdtemp()) / "agent.db"
    settings = AgentSettings(_env_file=None, agent_db_path=file, database_url="")
    app = create_app(settings, travel=travel)
    app.mount("/", StaticFiles(directory=PAGE, html=True))
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
