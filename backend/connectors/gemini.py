"""Gemini connector (Google AI Studio free tier).

evaluate_game(packet)  -> per-candidate adjusted probability, confidence, pros, cons
chat_stream(...)       -> streamed answer grounded in the given packets (milestone 7)

Guardrails: the model starts from our projection, may move it at most
AI_MAX_SHIFT, must use only the packet, and must return JSON matching the
schema. Anything malformed falls back to the projection-only "offline" path,
so the app never depends on the AI to work.

Keep the free tier free: never link a billing account to the key's project.
"""
import json
from typing import Iterator

from pydantic import BaseModel, Field

from .. import config

EVAL_RULES = f"""You are a careful NBA betting analyst reviewing candidate bets for ONE game.
Rules:
1. Use ONLY the JSON data provided. Do not use outside knowledge of players, teams, news or injuries.
2. For each candidate, start from model_prob and adjust it by at most {config.AI_MAX_SHIFT:.2f}
   (absolute) for context in the data: injuries and key absences, rest and back-to-backs,
   recent form, pace, sample size, and flags.
3. confidence: "high" only when the data clearly supports the bet and nothing important is uncertain;
   "low" when key information is missing or a player is questionable.
4. pros and cons: 1-3 short, specific bullet points each, citing numbers from the data.
5. Return an assessment for EVERY candidate id, and nothing else."""

CHAT_RULES = """You are the NBAbets assistant. Answer questions about tonight's NBA games and the app's picks.
Use ONLY the JSON data provided below (game packets and current picks). If the answer is not in the data,
say so plainly instead of guessing. Be concise. Remind the user that picks are simulated paper bets when
they ask about real-money betting. Never claim a bet is certain."""


class Assessment(BaseModel):
    id: str
    adjusted_prob: float = Field(description="probability between 0 and 1")
    confidence: str = Field(description="one of: low, medium, high")
    pros: list[str]
    cons: list[str]


class Evaluation(BaseModel):
    assessments: list[Assessment]


def available() -> bool:
    return bool(config.GEMINI_API_KEY) and not config.FORCE_OFFLINE_AI


_CLIENTS: dict = {}


def _client():
    """One long-lived client per key. A temporary client is closed by garbage
    collection before its request is sent, so it must be kept referenced."""
    from google import genai
    from google.genai import types

    key = config.GEMINI_API_KEY
    if key not in _CLIENTS:
        _CLIENTS[key] = genai.Client(api_key=key,
                                     http_options=types.HttpOptions(timeout=config.GEMINI_TIMEOUT_S * 1000))
    return _CLIENTS[key]


def evaluate_game(packet: dict) -> dict[str, dict]:
    """Return {candidate_id: {adjusted_prob, confidence, pros, cons}}. Raises on failure."""
    from google.genai import types

    resp = _client().models.generate_content(
        model=config.GEMINI_MODEL,
        contents=f"DATA:\n{json.dumps(packet, separators=(',', ':'))}",
        config=types.GenerateContentConfig(
            system_instruction=EVAL_RULES,
            response_mime_type="application/json",
            response_schema=Evaluation,
            temperature=0.2,
        ),
    )
    parsed = resp.parsed if isinstance(resp.parsed, Evaluation) else Evaluation.model_validate_json(resp.text)
    return {a.id: a.model_dump() for a in parsed.assessments}


def chat_stream(message: str, history: list[dict], context: dict) -> Iterator[str]:
    from google.genai import types

    contents = []
    for turn in history[-10:]:
        role = "model" if turn.get("role") == "assistant" else "user"
        contents.append(types.Content(role=role, parts=[types.Part(text=str(turn.get("text", ""))[:4000])]))
    contents.append(types.Content(role="user", parts=[types.Part(text=message[:4000])]))
    system = CHAT_RULES + "\n\nDATA:\n" + json.dumps(context, separators=(",", ":"))[:60000]
    for chunk in _client().models.generate_content_stream(
        model=config.GEMINI_MODEL, contents=contents,
        config=types.GenerateContentConfig(system_instruction=system, temperature=0.3),
    ):
        if chunk.text:
            yield chunk.text
