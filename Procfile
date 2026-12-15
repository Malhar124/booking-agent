worker:     uv run uvicorn gateway.worker.server:app --port 8002
mock_cloud: uv run uvicorn gateway.mock_cloud.server:app --port 8001
gateway:    uv run uvicorn gateway.api.main:app --port 8000 --reload
agent:      uv run uvicorn --factory agent.api:create_app --port 8003
web:        pnpm --dir web dev
desk:       pnpm --dir desk dev
