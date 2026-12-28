"""BookingDesk as one function on Vercel (deploy/README.md). The built page is in public/."""

from pathlib import Path

from agent.api import AgentSettings, create_app

# A function has no lasting disk: a trip lives as long as the instance that answers.
DB = Path("/tmp/agent.db")

# Vercel writes x-forwarded-for itself: https://vercel.com/docs/headers/request-headers
app = create_app(
    AgentSettings(
        agent_db_path=DB, allowed_hosts=["*.vercel.app"], address_header="x-forwarded-for"
    )
)
