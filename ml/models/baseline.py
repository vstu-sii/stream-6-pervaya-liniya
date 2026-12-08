"""Structured draft generation with Qwen through llama.cpp."""

import json
import math
import re
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPException
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from ml.models.draft_cache import ApprovedDraftCache
from ml.models.draft_details import draft_details


MODEL_ID = "qwen2.5-1.5b-q4-k-m"
DEFAULT_URL = "http://127.0.0.1:17843/v1/chat/completions"
TOKEN_LIMIT = 120
SYSTEM_PROMPT = """В поле draft верни готовый ответ клиенту на русском. Возьми ответ из справочной инструкции ниже, сохрани её формулировки, место и все шаги.
Можешь уточнить явно указанный в вопросе период, порог или техническое имя поля. Описывай команды словами, без строки запроса. Без ссылки и повторения вопроса."""
SML_SOURCES = {"search-fields", "search-where"}
SML_DRAFT_PROMPT = """Начни со слов «Используйте команду» и назови команду из справки. Объясни аргументы человеческими словами.
Если в заявке нет точных имён полей или порога, оставь описание аргумента. Не показывай пример запроса."""
RESPONSE_FORMAT = {
    "type": "json_schema",
    "schema": {
        "type": "object",
        "properties": {"draft": {"type": ["string", "null"]}},
        "required": ["draft"],
        "additionalProperties": False,
    },
}


class GenerationError(Exception):
    def __init__(self, status, *, retryable=False):
        super().__init__(status)
        self.status = status
        self.retryable = retryable


class BaselineGenerator:
    def __init__(self, url, model, timeout, traces, *, token_budget=None, system_prompt=SYSTEM_PROMPT,
                 approved_text_only=False, cache_approved_drafts=False):
        endpoint = urlsplit(url)
        if endpoint.scheme not in {"http", "https"} or not endpoint.hostname:
            raise ValueError("APP_GENERATOR_URL must be an HTTP endpoint")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("APP_GENERATOR_TIMEOUT must be a positive number of seconds")
        if cache_approved_drafts and not approved_text_only:
            raise ValueError("The draft cache requires approved-text-only mode")
        self.url = url
        self.model = model
        self.timeout = timeout
        self.traces = traces
        self.token_budget = token_budget
        self.system_prompt = system_prompt
        self.approved_text_only = approved_text_only
        self.approved_cache = ApprovedDraftCache() if cache_approved_drafts else None
        self.opener = build_opener(ProxyHandler({}))

    def draft(self, analysis_id, ticket_text, source_id, excerpt):
        details = draft_details(ticket_text, source_id, excerpt)
        instructions = self.system_prompt
        if source_id in SML_SOURCES:
            instructions = f"{instructions}\n{SML_DRAFT_PROMPT}"
        if details.required:
            instructions += "\nСохрани все детали и шаги справочной инструкции. Не добавляй другие действия."
        messages = [
            {"role": "system", "content": f"{instructions}\n\nСправочная инструкция\n{details.excerpt}"},
            {"role": "user", "content": ticket_text},
        ]
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": TOKEN_LIMIT,
            "cache_prompt": False,
            "response_format": RESPONSE_FORMAT,
        }
        data = json.dumps(body).encode("utf-8")
        cache = self.approved_cache
        if cache is not None:
            key = sha256(source_id.encode("utf-8") + b"\x00" + data).digest()
            if cache.contains(key):
                return details.excerpt.strip()

        request = Request(self.url, data=data, headers={"Content-Type": "application/json"})
        started = monotonic()
        try:
            draft = self._attempt(request, messages, analysis_id, source_id, details, attempt=1, timeout=self.timeout)
        except GenerationError as error:
            remaining = self.timeout - (monotonic() - started)
            if not error.retryable or remaining <= 0:
                raise
            draft = self._attempt(request, messages, analysis_id, source_id, details, attempt=2, timeout=remaining)
        if cache is not None:
            cache.remember(key)
        return draft

    def _attempt(self, request, messages, analysis_id, source_id, details, *, attempt, timeout):
        reserved_until = self.token_budget.reserve() if self.token_budget else None
        started = monotonic()
        reply = None
        event = {
            "analysis_id": analysis_id,
            "source_id": source_id,
            "model": self.model,
            "attempt": attempt,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "status": "invalid_response",
            "http_status": None,
            "input_tokens": None,
            "output_tokens": None,
        }
        try:
            with self.opener.open(request, timeout=timeout) as response:
                event["http_status"] = response.status
                result = json.loads(response.read(65536))
            usage = result.get("usage") or {}
            event["input_tokens"] = usage.get("prompt_tokens")
            event["output_tokens"] = usage.get("completion_tokens")
            choice = result["choices"][0]
            reply = choice["message"]["content"]
            payload = json.loads(reply)
            if not isinstance(payload, dict) or payload.keys() != {"draft"} or choice.get("finish_reason") == "length":
                raise ValueError("Unexpected draft schema")
            draft = payload["draft"]
            if draft is None:
                event["status"] = "insufficient_source"
                raise GenerationError(event["status"])
            if not isinstance(draft, str) or not draft.strip() or len(draft) > 4000:
                raise ValueError("Unexpected draft content")
            if "\x00" in draft or re.search(r"https?://|www\.", draft, re.I):
                raise ValueError("Unexpected content in draft")
            draft.encode("utf-8")
            if not details.accepts(draft):
                event["status"] = "draft_mismatch"
                raise GenerationError(event["status"])
            event["status"] = "ok"
            return (details.excerpt if self.approved_text_only else draft).strip()
        except HTTPError as error:
            event["http_status"] = error.code
            event["status"] = "unavailable"
            error.close()
            raise GenerationError(event["status"], retryable=error.code in {502, 503, 504}) from error
        except (OSError, HTTPException) as error:
            if isinstance(getattr(error, "reason", error), TimeoutError):
                event["status"] = "timeout"
            else:
                event["status"] = "unavailable"
            raise GenerationError(event["status"], retryable=event["status"] == "unavailable") from error
        except (AttributeError, IndexError, KeyError, TypeError, ValueError) as error:
            raise GenerationError(event["status"]) from error
        finally:
            if reserved_until is not None:
                self.token_budget.account(reserved_until, event["input_tokens"], event["output_tokens"])
            event["latency_ms"] = round((monotonic() - started) * 1000)
            self.traces.record(event, messages, reply)
