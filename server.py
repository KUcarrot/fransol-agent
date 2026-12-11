"""프랜솔 채팅 API와 데모 웹 화면을 제공한다."""
import datetime as dt
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import agent
import config
import embed as E
import intent_classifier as C
import llm as L
import mask as M
import tools as T
from config import QUESTION_LOG
from demo_data import DATASET_FILES, records

app = FastAPI(title="FranSOL AI Agent Prototype")
WEB = config.ROOT_DIR / "web"


class ChatIn(BaseModel):
    message: str
    history: list[dict] = Field(default_factory=list)
    brand_id: int = config.DEMO_BRAND_ID
    role: str = T.DEFAULT_ROLE   # staff=본사직원, master=본부 마스터


def _log_question(message: str, out: dict) -> None:
    if QUESTION_LOG.strip().lower() == "off":
        return
    sent = (out.get("llm") or {}).get("sent") or {}
    row = {
        "time": dt.datetime.now().isoformat(timespec="seconds"),
        "question": M.mask(message)[0],
        "mode": out.get("mode"),
        "intent": out.get("intent"),
        "ai_sent": bool(sent.get("sent")),
    }
    path = Path(QUESTION_LOG)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as log:
        log.write(json.dumps(row, ensure_ascii=False) + "\n")


@app.post("/api/chat")
def chat(body: ChatIn) -> dict:
    message = body.message.strip()
    out = agent.reply(message, body.history, body.brand_id, body.role)
    _log_question(message, out)
    return out


@app.get("/api/info")
def info() -> dict:
    intent_provider = C.provider_name()
    if intent_provider in config.PLANNED_INTENT_PROVIDERS:
        search = "planned"
    else:
        search = "embedding" if E.available() else "keyword"
    return {
        "mode": agent.MODE,
        "llm": L.PROVIDER_NAME,
        "model": L.model_name(),
        "llm_route": "plan" if search == "planned" else agent.LLM_ROUTE,
        "today": config.DEMO_TODAY.isoformat(),
        "search": search,
        "embedding_model": E.MODEL_NAME if search == "embedding" else None,
        "role": T.DEFAULT_ROLE,
        "role_name": T.ROLE_NAMES[T.DEFAULT_ROLE],
        "intent_provider": intent_provider,
    }


@app.get("/api/data/{name}")
def data(name: str) -> list[dict]:
    if name not in DATASET_FILES:
        raise HTTPException(404)
    return records(name)


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


app.mount("/static", StaticFiles(directory=WEB), name="static")
