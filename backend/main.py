import os
import time
import secrets
from typing import Optional, Dict, Any, List
import json

import httpx
from fastapi import FastAPI, HTTPException, Response, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv
from pathlib import Path

import logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Load environment variables from backend/.env and then root .env if present, without overriding existing env
BACKEND_ENV_PATH = Path(__file__).parent / ".env"
load_dotenv(BACKEND_ENV_PATH, override=False)

# Configuration from environment
IDP_TOKEN_URL = os.getenv("IDP_TOKEN_URL", "")
IDP_CLIENT_ID = os.getenv("IDP_CLIENT_ID", "")
IDP_CLIENT_SECRET = os.getenv("IDP_CLIENT_SECRET", "")
IDP_REDIRECT_URI = os.getenv("IDP_REDIRECT_URI", "http://localhost:8080/auth/callback")

FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://localhost:8080")
SESSION_COOKIE_NAME = os.getenv("SESSION_COOKIE_NAME", "session_token")
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"
SNOWFLAKE_URL = os.getenv("SNOWFLAKE_URL", "")

if not IDP_TOKEN_URL or not IDP_CLIENT_ID or not IDP_CLIENT_SECRET:
	print("[backend] Warning: Missing one or more required IDP_* environment variables.")

app = FastAPI()

# In-memory session store: session_token -> token bundle
SESSION_STORE: Dict[str, Dict[str, Any]] = {}

app.add_middleware(
	CORSMiddleware,
	allow_origins=[FRONTEND_ORIGIN],
	allow_credentials=True,
	allow_methods=["*"],
	allow_headers=["*"],
)


class ExchangeRequest(BaseModel):
	code: str
	state: Optional[str] = None


class SessionStatus(BaseModel):
	authenticated: bool
	session_token: Optional[str] = None
	expires_at: Optional[int] = None

class ChatRequest(BaseModel):
	messages: List[Dict[str, Any]]
	max_results: int

async def _collect_sse_events_from_response(streaming_response: httpx.Response) -> Any:
	"""Read Server-Sent Events from an httpx streaming response and return a list of parsed event payloads.

	Each SSE event is expected to be separated by a blank line. We primarily parse `data:` lines,
	joining multi-line data blocks. If a `data:` payload parses as JSON, it is appended as JSON; otherwise
	we append the raw text. The stream may send a terminal marker like "[DONE]" which we ignore and stop on.
	"""
	events = []
	current_event_name = None
	current_data_lines = []

	async def flush_event() -> None:
		nonlocal current_event_name, current_data_lines
		if not current_data_lines:
			return
		data_text = "\n".join(current_data_lines).strip()
		current_data_lines = []
		# Handle terminal markers
		if data_text == "[DONE]":
			return
		# Try JSON decode first
		try:
			parsed = None
			# Some streams may send multiple JSON objects separated by newlines
			# Attempt to parse line by line if multi-line
			if "\n" in data_text:
				for chunk in [line for line in data_text.split("\n") if line.strip()]:
					try:
						obj = __import__("json").loads(chunk)
						events.append(obj)
					except Exception:
						# Fallback to raw chunk
						events.append({"event": current_event_name or "message", "data": chunk})
			else:
				parsed = __import__("json").loads(data_text)
				events.append(parsed)
		except Exception:
			# Not JSON: append raw
			events.append({"event": current_event_name or "message", "data": data_text})
		current_event_name = None

	async for line in streaming_response.aiter_lines():
		if line is None:
			continue
		line = line.rstrip("\r")
		if not line:
			# Blank line signals end of an event
			await flush_event()
			continue
		if line.startswith(":"):
			# Comment/heartbeat line, ignore
			continue
		if line.startswith("event:"):
			current_event_name = line[len("event:"):].strip()
			continue
		if line.startswith("data:"):
			current_data_lines.append(line[len("data:"):].lstrip())
			continue
		# Ignore other SSE fields like id:, retry:
		continue

	# Flush any trailing buffered event
	await flush_event()
	return events


def process_sse_response(response):
	"""Process SSE response"""
	text = ""
	sql = ""
	citations = []
	if not response:
		return text, sql, citations
	if isinstance(response, str):
		return text, sql, citations
	try:
		for event in response:
			if event.get('object') == "message.delta":
				delta = event.get('delta', {})
				for content_item in delta.get('content', []):
					content_type = content_item.get('type')
					if content_type == "tool_results":
						tool_results = content_item.get('tool_results', {})
						if 'content' in tool_results:
							for result in tool_results['content']:
								if result.get('type') == 'json':
									text += result.get('json', {}).get('text', '')
									search_results = result.get('json', {}).get('searchResults', [])
									for search_result in search_results:
										citations.append({'source_id': search_result.get('source_id', ''), 'doc_id': search_result.get('doc_id', '')})
									sql = result.get('json', {}).get('sql', '')
					if content_type == 'text':
						text += content_item.get('text', '')
	except json.JSONDecodeError as e:
		pass
	except Exception as e:
		pass
	text = text.replace("【", "[")
	text = text.replace("】", "]")
	text = text.replace("•", "\n\n")
	return text, sql, citations

def get_session_token_from_request(request: Request) -> Optional[str]:
	# Prefer explicit header, fall back to cookie
	session_token = request.headers.get("X-Session-Token")
	if session_token:
		return session_token
	return request.cookies.get(SESSION_COOKIE_NAME)


@app.get("/healthz")
async def healthz():
	return {"status": "ok"}


@app.post("/auth/exchange", response_model=SessionStatus)
async def exchange_code(body: ExchangeRequest, response: Response):
	if not body.code:
		raise HTTPException(status_code=400, detail="Missing code")
	if not IDP_TOKEN_URL:
		raise HTTPException(status_code=500, detail="Server not configured with IDP_TOKEN_URL")

	form = {
		"grant_type": "authorization_code",
		"code": body.code,
		"redirect_uri": IDP_REDIRECT_URI,
		"client_id": IDP_CLIENT_ID,
		"client_secret": IDP_CLIENT_SECRET,
	}

	async with httpx.AsyncClient(timeout=15.0) as client:
		try:
			res = await client.post(IDP_TOKEN_URL, data=form, headers={"Content-Type": "application/x-www-form-urlencoded"})
			res.raise_for_status()
		except httpx.HTTPStatusError as exc:
			raise HTTPException(status_code=exc.response.status_code, detail=f"Token exchange failed: {exc.response.text}")
		except Exception as exc:
			raise HTTPException(status_code=500, detail=f"Token exchange error: {exc}")

	data = res.json()
	access_token = data.get("access_token")
	refresh_token = data.get("refresh_token")
	expires_in = data.get("expires_in")
	id_token = data.get("id_token")
	if not access_token:
		raise HTTPException(status_code=502, detail="Identity provider did not return access_token")

	expires_at = int(time.time()) + int(expires_in or 3600)

	# Create session
	session_token = secrets.token_urlsafe(32)
	SESSION_STORE[session_token] = {
		"created_at": int(time.time()),
		"expires_at": expires_at,
		"access_token": access_token,
		"refresh_token": refresh_token,
		"id_token": id_token,
	}

	# Set HttpOnly cookie for convenience; frontend may also use X-Session-Token header
	response.set_cookie(
		key=SESSION_COOKIE_NAME,
		value=session_token,
		# http_only=True,
		secure=COOKIE_SECURE,
		samesite="lax",
		path="/",
	)

	return SessionStatus(authenticated=True, session_token=session_token, expires_at=expires_at)


@app.get("/auth/session", response_model=SessionStatus)
async def session_status(request: Request):
	session_token = get_session_token_from_request(request)
	if not session_token:
		return SessionStatus(authenticated=False)
	bundle = SESSION_STORE.get(session_token)
	if not bundle:
		return SessionStatus(authenticated=False)
	return SessionStatus(authenticated=True, session_token=session_token, expires_at=bundle.get("expires_at"))


@app.post("/auth/logout")
async def logout(request: Request, response: Response):
	session_token = get_session_token_from_request(request)
	if session_token and session_token in SESSION_STORE:
		SESSION_STORE.pop(session_token, None)
	response.delete_cookie(SESSION_COOKIE_NAME, path="/")
	return {"ok": True}


@app.post("/api/chat")
async def protected_api(request: Request, body: ChatRequest):
	session_token = get_session_token_from_request(request)
	if not session_token:
		return SessionStatus(authenticated=False)
	bundle = SESSION_STORE.get(session_token)
	headers = {
		"Content-Type": "application/json",
		"Authorization": f"Bearer {bundle['access_token']}",
		"Accept": "text/event-stream",
	}

	# TODO: This is where you can specify the Snowflake API endpoint route and payload.
	#       This example shows using the SQL API to get the current user, role, database, schema, and warehouse.
	# route = "/api/v2/statements"
	# payload = {
	# 	"statement": "SELECT current_user(), current_role(), current_database(), current_schema(), current_warehouse()",
	# }
	route = "/api/v2/cortex/agent:run"
	max_results = body.max_results
	default_messages = [
			{
				"role": "user",
				"content": [
					{
						"type": "text",
						"text": "What are our top 3 client deals?"
					}
				]
			}
		]
	messages = body.messages
	# messages = default_messages
	logger.info(f"Messages: {messages}")
	payload = {
		"model": "claude-4-sonnet",
		"messages": messages,
		"tools": [
			{
				"tool_spec": {
					"type": "cortex_analyst_text_to_sql",
					"name": "analyst1"
				}
			},
			{
				"tool_spec": {
					"type": "cortex_search",
					"name": "search1"
				}
			}
		],
		"tool_resources": {
			"analyst1": {"semantic_model_file": "@sales_intelligence.data.models/sales_metrics_model.yaml"},
			"search1": {
				"name": "sales_intelligence.data.sales_conversation_search",
				"max_results": max_results,
				"id_column": "conversation_id"
			}
		}
	}

	async with httpx.AsyncClient(timeout=60.0) as client:
		url = SNOWFLAKE_URL.rstrip('/') + route
		async with client.stream("POST", url, json=payload, headers=headers) as res:
			res.raise_for_status()
			events = await _collect_sse_events_from_response(res)
			text, sql, citations = process_sse_response(events)
	sql_result = []
	if sql:
		async with httpx.AsyncClient(timeout=60.0) as client:
			url = SNOWFLAKE_URL.rstrip('/') + "/api/v2/statements"
			payload = {
				"statement": sql
			}
			async with client.post(url, json=payload, headers=headers) as res:
				res.raise_for_status()
				results = res.json()
				sql_result = results.get("result", {}).get("data", [])
	return {"text": text, "sql": sql, "citations": citations, "sql_result": sql_result} 

@app.get("/api/transcripts/{doc_id}")
async def get_transcript(request: Request, doc_id: str):
	session_token = get_session_token_from_request(request)
	if not session_token:
		return SessionStatus(authenticated=False)
	bundle = SESSION_STORE.get(session_token)
	headers = {
		"Content-Type": "application/json",
		"Authorization": f"Bearer {bundle['access_token']}",
	}

	route = "/api/v2/statements"
	query = f"SELECT transcript_text FROM sales_intelligence.data.sales_conversations WHERE conversation_id = '{doc_id}'"
	# query = "SELECT transcript_text FROM sales_intelligence.data.sales_conversations WHERE conversation_id = 'CONV003'"
	payload = {
		"statement": query
	}
	# payload = {
	# 	"statement": "SELECT current_user(), current_role(), current_database(), current_schema(), current_warehouse()",
	# }	

	async with httpx.AsyncClient(timeout=15.0) as client:
		res = await client.post(SNOWFLAKE_URL.rstrip('/') + route, json=payload, headers=headers)
		res.raise_for_status()

	# return {"response": res.json()["data"]} 
	return res.json()["data"][0][0]

