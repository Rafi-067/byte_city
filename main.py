import json
import traceback

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from compiler import CACHE, compile_text
from session import SESSIONS, ack, engine
from validation import validate

app = FastAPI()


@app.get("/")
def root():
    return {"status": "ok"}


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/decide")
async def decide(request: Request):
    try:
        try:
            body = json.loads(await request.body())
        except Exception:
            return JSONResponse({"error": "MALFORMED_JSON"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "MALFORMED_JSON"}, status_code=400)
        code = validate(body)
        if code:
            return JSONResponse({"error": code}, status_code=400)
        status, resp = await engine(body)
        return JSONResponse(resp, status_code=status)
    except Exception:
        traceback.print_exc()
        return JSONResponse(ack()[1], status_code=200)
