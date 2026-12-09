"""프랜솔 AI 에이전트 프로토타입 서버.

실행:  .venv/bin/uvicorn server:app --port 8082
접속:  http://localhost:8082
"""
import datetime as dt
import json
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import agent
import embed as E
import intent_classifier as C
import llm as L
import mask as M
import tools as T

app = FastAPI(title="FranSOL AI Agent Prototype")
WEB = Path(__file__).parent / "web"


class ChatIn(BaseModel):
    message: str
    history: list[dict] = []
    brand_id: int = 298
    role: str = T.DEFAULT_ROLE   # staff=본사직원, master=본부 마스터


class ClassifyIn(BaseModel):
    message: str


class ClassifyOut(BaseModel):
    category: C.Category


# 질문 기록: 가린 질문만 저장한다 (원래 질문·기호 짝은 저장하지 않음). QUESTION_LOG=off 로 끔.
QUESTION_LOG = os.environ.get("QUESTION_LOG", str(Path(__file__).parent / "output" / "question_log.jsonl"))


def _log_question(message, out):
    if QUESTION_LOG.lower() == "off":
        return
    sent = (out.get("llm") or {}).get("sent") or {}
    row = {"time": dt.datetime.now().isoformat(timespec="seconds"), "question": M.mask(message)[0],
           "mode": out.get("mode"), "intent": out.get("intent"), "ai_sent": bool(sent.get("sent"))}
    Path(QUESTION_LOG).parent.mkdir(parents=True, exist_ok=True)
    with open(QUESTION_LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


@app.post("/api/chat")
def chat(body: ChatIn):
    message = body.message.strip()
    out = agent.reply(message, body.history, body.brand_id, body.role)
    _log_question(message, out)
    return out


@app.post("/api/classify", response_model=ClassifyOut)
def classify(body: ClassifyIn):
    try:
        return {"category": C.classify(body.message)}
    except C.QuestionRejected as error:
        raise HTTPException(422, str(error)) from None
    except C.ClassificationUnavailable as error:
        raise HTTPException(503, str(error)) from None


@app.get("/api/info")
def info():
    search = "embedding" if E.available() else "keyword"
    return {"mode": agent.MODE, "llm": L.PROVIDER_NAME, "model": L.model_name(), "llm_route": agent.LLM_ROUTE,
            "today": T.TODAY.isoformat(),
            "search": search, "embedding_model": E.MODEL_NAME if search == "embedding" else None,
            "role": T.DEFAULT_ROLE, "role_name": T.ROLE_NAMES[T.DEFAULT_ROLE],
            "intent_provider": C.provider_name()}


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
