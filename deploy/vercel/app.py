"""BookingDesk as one function on Vercel (deploy/README.md). The built page is in public/."""

import os
from pathlib import Path

from agent.api import AgentSettings, create_app

# With DATABASE_URL the trips are on Supabase, and this file proves that it is the right server.
os.environ.setdefault("PGSSLROOTCERT", str(Path(__file__).with_name("supabase-ca.crt")))
# With none, a trip lives as long as the instance that answers: a function has no lasting disk.
DB = Path("/tmp/agent.db")

# Vercel writes x-forwarded-for itself: https://vercel.com/docs/headers/request-headers
app = create_app(
    AgentSettings(
        agent_db_path=DB, allowed_hosts=["*.vercel.app"], address_header="x-forwarded-for"
    )
)
