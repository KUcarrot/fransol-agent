"""프랜솔 AI 에이전트 프로토타입 서버.

실행:  .venv/bin/uvicorn server:app --port 8082
접속:  http://localhost:8082
"""
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import agent
import embed as E
import llm as L
import tools as T

app = FastAPI(title="FranSOL AI Agent Prototype")
WEB = Path(__file__).parent / "web"


class ChatIn(BaseModel):
    message: str
    history: list[dict] = []
    brand_id: int = 298
    role: str = T.DEFAULT_ROLE   # staff=본사직원, master=본부 마스터


@app.post("/api/chat")
def chat(body: ChatIn):
    return agent.reply(body.message.strip(), body.history, body.brand_id, body.role)


@app.get("/api/info")
def info():
    search = "embedding" if E.available() else "keyword"
    return {"mode": agent.MODE, "llm": L.PROVIDER_NAME, "model": L.model_name(), "llm_route": agent.LLM_ROUTE,
            "today": T.TODAY.isoformat(),
            "search": search, "embedding_model": E.MODEL_NAME if search == "embedding" else None,
            "role": T.DEFAULT_ROLE, "role_name": T.ROLE_NAMES[T.DEFAULT_ROLE]}


DATASETS = {"menu": lambda: T.MENU, "recipes": lambda: T.RECIPES, "manuals": lambda: T.MANUALS,
            "reviews": lambda: T.REVIEWS, "qsc": lambda: T.QSC, "shops": lambda: T.SHOPS}


@app.get("/api/data/{name}")
def data(name: str):
    if name not in DATASETS:
        raise HTTPException(404)
    return DATASETS[name]()


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


app.mount("/static", StaticFiles(directory=WEB), name="static")
