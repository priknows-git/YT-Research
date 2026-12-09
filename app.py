import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agent import store
from agent.config import load_config, public_config, update_config
from agent.llm import model_status, test_active_model
from agent.research import run_research

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")

store.init_db()
app = FastAPI(title="YouTube Research Agent", version="1.0.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
executor = ThreadPoolExecutor(max_workers=2)


class ResearchRequest(BaseModel):
    topic: str = Field(min_length=3, max_length=240)
    max_videos: int = Field(default=3, ge=3, le=8)


class ModelConfigUpdate(BaseModel):
    provider: Optional[str] = None
    ollama_model: Optional[str] = None
    openai_model: Optional[str] = None
    openrouter_model: Optional[str] = None
    openai_api_key: Optional[str] = None
    openrouter_api_key: Optional[str] = None
    clear_openai_key: bool = False
    clear_openrouter_key: bool = False


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/api/health")
def health():
    return {"ok": True, "llm": model_status()}


@app.get("/api/settings/model")
def get_model_settings():
    return {"config": public_config(load_config()), "status": model_status()}


@app.post("/api/settings/model")
def save_model_settings(update: ModelConfigUpdate):
    config = update_config(update.model_dump(exclude_none=True))
    return {"config": public_config(config), "status": model_status()}


@app.post("/api/settings/test")
def test_model_settings():
    return test_active_model()


@app.post("/api/research")
def create_research(request: ResearchRequest):
    topic = " ".join(request.topic.split())
    run_id = uuid.uuid4().hex[:12]
    store.create_run(run_id, topic)
    executor.submit(run_research, run_id, topic, request.max_videos)
    return {"id": run_id, "status": "queued"}


@app.get("/api/runs")
def runs():
    return {"runs": store.list_runs()}


@app.get("/api/runs/{run_id}")
def run_detail(run_id: str):
    run = store.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return run
