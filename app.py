"""KathaCast Lab v2 — Creator Publishing OS (Track 07 · Post More Online).

Upgrades Track 07 to the flagship v2 OS standard with:
- SQLite WAL + FTS5 + SHA-256 audio_cache (via database.py)
- Sarvam Token Factory (chat.completions_v2 across 6 models + graceful fallback)
- A/B Model Duel Arena comparing two Token Factory models head-to-head
- Sarvam Prism (decisions.create) calibrated hook scoring + Hook Lab leaderboard
- Mayura Translate (mayura:v1) + Bulbul TTS (bulbul:v3, SQLite-cached) across 11 Indian languages
- Saaras STT (saaras:v4, mode="codemix") voice-to-build-log capture
- Content Studio integration hooks (client.dubbing & client.voice_cloning)
- Markdown (.md) & JSON (.json) multi-platform publish pack exports
"""

from __future__ import annotations

import html
import io
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sarvamai import SarvamAI

import database as db

# ---------------------------------------------------------------------------
# Environment loading (stdlib only, never prints or exposes SARVAM_API_KEY)
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


def _load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key:
                os.environ.setdefault(key, value)
    except OSError:
        pass


_load_env_file(BASE_DIR / ".env")
_load_env_file(BASE_DIR.parent / ".env")
db.init_db()


def _get_api_key() -> str:
    return os.environ.get("SARVAM_API_KEY", "").strip()


def _get_client() -> SarvamAI:
    api_key = _get_api_key()
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail=(
                "SARVAM_API_KEY is not configured. Add it to your environment or "
                "place it in a .env file in this folder or its parent directory."
            ),
        )
    return SarvamAI(api_subscription_key=api_key)


def _short_err(exc: Exception) -> str:
    msg = str(exc).strip().replace("\n", " ")
    api_key = _get_api_key()
    if api_key and api_key in msg:
        msg = msg.replace(api_key, "[REDACTED]")
    msg = re.sub(r"sk_[A-Za-z0-9_]{8,}", "[REDACTED]", msg)
    return msg[:220] if msg else exc.__class__.__name__


# ---------------------------------------------------------------------------
# Catalogs
# ---------------------------------------------------------------------------

TOKEN_FACTORY_MODELS: List[Dict[str, str]] = [
    {
        "id": "sarvam-105b-conversations",
        "label": "Sarvam 105B",
        "sublabel": "Conversations",
        "family": "Sarvam",
        "badge": "Flagship",
        "hint": "Natural creator voice & Indian English fluency",
    },
    {
        "id": "sarvam-105b",
        "label": "Sarvam 105B",
        "sublabel": "Reasoning",
        "family": "Sarvam",
        "badge": "Deep",
        "hint": "Structured storytelling & technical accuracy",
    },
    {
        "id": "glm5.3-flash",
        "label": "GLM 5.3",
        "sublabel": "Flash",
        "family": "Token Factory",
        "badge": "Fast",
        "hint": "Punchy short-form threads & snappy hooks",
    },
    {
        "id": "gemma4",
        "label": "Gemma 4",
        "sublabel": "Open",
        "family": "Token Factory",
        "badge": "Open",
        "hint": "Crisp developer tutorials & clean markdown",
    },
    {
        "id": "qwen38-27b",
        "label": "Qwen 3.8",
        "sublabel": "27B",
        "family": "Token Factory",
        "badge": "Balanced",
        "hint": "Strong multilingual & technical synthesis",
    },
    {
        "id": "deepseekv4.1-flash-1017",
        "label": "DeepSeek V4.1",
        "sublabel": "Flash",
        "family": "Token Factory",
        "badge": "Turbo",
        "hint": "Sharp engineering breakdowns & punchlines",
    },
]

MODEL_IDS = {m["id"] for m in TOKEN_FACTORY_MODELS}
FALLBACK_MODEL = "sarvam-105b-conversations"

BULBUL_SPEAKERS: List[Dict[str, str]] = [
    {"id": "shubh", "label": "Shubh", "style": "Warm · Creator Default"},
    {"id": "ritu", "label": "Ritu", "style": "Lively · Reels & Hooks"},
    {"id": "aditya", "label": "Aditya", "style": "Crisp · Tech Founder"},
    {"id": "priya", "label": "Priya", "style": "Clear · Product Walkthrough"},
    {"id": "rohan", "label": "Rohan", "style": "Conversational · Build Log"},
    {"id": "simran", "label": "Simran", "style": "Energetic · Launch Teaser"},
    {"id": "kavya", "label": "Kavya", "style": "Articulate · Storytelling"},
    {"id": "ishita", "label": "Ishita", "style": "Modern · Social & EdTech"},
    {"id": "sunny", "label": "Sunny", "style": "Punchy · Promo & Shorts"},
    {"id": "tanya", "label": "Tanya", "style": "Calm · Narration"},
]
SPEAKER_IDS = {s["id"] for s in BULBUL_SPEAKERS}

SUPPORTED_LANGUAGES: List[Dict[str, str]] = [
    {"code": "en-IN", "label": "English (India)", "short": "EN"},
    {"code": "hi-IN", "label": "Hindi / Hinglish", "short": "HI"},
    {"code": "bn-IN", "label": "Bengali", "short": "BN"},
    {"code": "ta-IN", "label": "Tamil", "short": "TA"},
    {"code": "te-IN", "label": "Telugu", "short": "TE"},
    {"code": "kn-IN", "label": "Kannada", "short": "KN"},
    {"code": "ml-IN", "label": "Malayalam", "short": "ML"},
    {"code": "mr-IN", "label": "Marathi", "short": "MR"},
    {"code": "gu-IN", "label": "Gujarati", "short": "GU"},
    {"code": "pa-IN", "label": "Punjabi", "short": "PA"},
    {"code": "od-IN", "label": "Odia", "short": "OD"},
]
LANGUAGE_CODES = {l["code"] for l in SUPPORTED_LANGUAGES}
LANGUAGE_NAME_MAP = {l["code"]: l["label"] for l in SUPPORTED_LANGUAGES}

TONE_GUIDANCE: Dict[str, str] = {
    "build-in-public": (
        "Authentic, transparent indie-hacker tone. Share the real tradeoff, the "
        "messy middle, and the tiny breakthrough. Zero corporate fluff."
    ),
    "witty": (
        "Playful, sharp developer humor, crisp pacing, surprising contrasts, "
        "memorable one-liners. Never cringe or try-hard."
    ),
    "technical": (
        "Concrete engineering depth: architecture decisions, latency/token "
        "tradeoffs, exact API primitives, crisp code-flavored precision."
    ),
    "storyteller": (
        "Narrative arc: start inside the tension moment, show the turning point, "
        "land on an emotionally resonant takeaway developers remember."
    ),
}

PRISM_PLATFORM_CRITERIA = {
    "x": "Best suited for a punchy X/Twitter thread or single sharp hot-take post",
    "linkedin": "Best suited for a reflective, founder-style LinkedIn post with lessons learned",
    "instagram": "Best suited for a visual Instagram carousel or high-energy spoken reel",
    "devto": "Best suited for a technical DEV.to blog post title and engineering walkthrough",
}
VIRALITY_LEVELS = ["Scroll-Past", "Niche Interest", "Strong Share", "Breakout Viral"]

PLATFORM_KEYS = ("x_thread", "linkedin_post", "carousel_slides", "devto_draft", "reel_script")


# ---------------------------------------------------------------------------
# Request Models
# ---------------------------------------------------------------------------

class GenerateRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=160)
    build_log: str = Field(..., min_length=10, max_length=8000)
    tone: Literal["build-in-public", "witty", "technical", "storyteller"] = "build-in-public"
    model: str = FALLBACK_MODEL
    audience: str = Field(default="builders, AI engineers & indie hackers", max_length=240)
    include_metrics: bool = True
    target_language: str = "en-IN"
    brand_voice_id: Optional[str] = None
    campaign_id: Optional[str] = None
    save_to_db: bool = True
    platform_only: Optional[
        Literal["x_thread", "linkedin_post", "carousel_slides", "devto_draft", "reel_script"]
    ] = None


class RegenerateCardRequest(BaseModel):
    campaign_id: Optional[str] = None
    build_log: str = Field(..., min_length=10, max_length=8000)
    platform: Literal["x_thread", "linkedin_post", "carousel_slides", "devto_draft", "reel_script"]
    tone: Literal["build-in-public", "witty", "technical", "storyteller"] = "build-in-public"
    model: str = FALLBACK_MODEL
    audience: str = Field(default="builders, AI engineers & indie hackers", max_length=240)
    include_metrics: bool = True
    target_language: str = "en-IN"
    brand_voice_id: Optional[str] = None


class DuelRequest(BaseModel):
    prompt: str = Field(..., min_length=8, max_length=4000)
    model_a: str = "sarvam-105b-conversations"
    model_b: str = "deepseekv4.1-flash-1017"
    platform: Literal["x", "linkedin", "instagram", "devto", "reel"] = "x"
    tone: Literal["build-in-public", "witty", "technical", "storyteller"] = "build-in-public"
    brand_voice_id: Optional[str] = None


class DuelVoteRequest(BaseModel):
    winner: Literal["model_a", "model_b", "tie"]


class ScoreHookRequest(BaseModel):
    hook: str = Field(..., min_length=5, max_length=1000)
    platform: Literal["x", "linkedin", "instagram", "devto"] = "x"
    campaign_id: Optional[str] = None
    save: bool = True


class VoiceoverRequest(BaseModel):
    script: str = Field(..., min_length=5, max_length=3500)
    target_language_code: str = "en-IN"
    speaker: str = "shubh"
    pace: float = Field(default=1.05, ge=0.7, le=1.5)
    translate: bool = True
    mode: Literal["modern-colloquial", "code-mixed", "formal", "classic-colloquial"] = (
        "modern-colloquial"
    )
    campaign_id: Optional[str] = None
    bypass_cache: bool = False


class CampaignCreateRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=160)
    build_log: str = Field(default="", max_length=8000)
    tone: str = "build-in-public"
    audience: str = "builders, AI engineers & indie hackers"
    model_used: str = FALLBACK_MODEL
    brand_voice_id: Optional[str] = None
    target_language: str = "en-IN"
    x_thread: List[str] = Field(default_factory=list)
    linkedin_post: str = ""
    carousel_slides: List[Dict[str, str]] = Field(default_factory=list)
    devto_draft: Dict[str, Any] = Field(default_factory=dict)
    reel_script: str = ""
    status: Literal["draft", "scheduled", "published"] = "draft"
    scheduled_date: Optional[str] = None


class CampaignPatchRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=160)
    build_log: Optional[str] = None
    tone: Optional[str] = None
    audience: Optional[str] = None
    model_used: Optional[str] = None
    brand_voice_id: Optional[str] = None
    target_language: Optional[str] = None
    x_thread: Optional[List[str]] = None
    linkedin_post: Optional[str] = None
    carousel_slides: Optional[List[Dict[str, str]]] = None
    devto_draft: Optional[Dict[str, Any]] = None
    reel_script: Optional[str] = None
    status: Optional[Literal["draft", "scheduled", "published"]] = None
    scheduled_date: Optional[str] = None


class VoiceProfileRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    style_rules: str = Field(default="", max_length=1500)
    example_post: str = Field(default="", max_length=2000)
    forbidden_words: str = Field(default="", max_length=500)
    cta_style: str = Field(default="", max_length=500)


class CalendarCreateRequest(BaseModel):
    campaign_id: Optional[str] = None
    platform: Literal["x", "linkedin", "instagram", "devto", "reel"] = "x"
    title: str = Field(..., min_length=2, max_length=160)
    publish_date: str
    status: Literal["draft", "scheduled", "published"] = "draft"
    notes: str = Field(default="", max_length=500)


class CalendarPatchRequest(BaseModel):
    campaign_id: Optional[str] = None
    platform: Optional[Literal["x", "linkedin", "instagram", "devto", "reel"]] = None
    title: Optional[str] = Field(default=None, max_length=160)
    publish_date: Optional[str] = None
    status: Optional[Literal["draft", "scheduled", "published"]] = None
    notes: Optional[str] = None


class LintCampaignRequest(BaseModel):
    campaign_id: Optional[str] = None
    x_thread: List[str] = Field(default_factory=list)
    linkedin_post: str = ""
    carousel_slides: List[Dict[str, str]] = Field(default_factory=list)
    devto_draft: Dict[str, Any] = Field(default_factory=dict)
    reel_script: str = ""


class HookTournamentRequest(BaseModel):
    hooks: List[str] = Field(default_factory=list)
    build_log: str = Field(default="", max_length=8000)
    platform: Literal["x", "linkedin", "instagram", "devto"] = "x"
    campaign_id: Optional[str] = None
    auto_generate: bool = True
    save: bool = True


class AutoScheduleRequest(BaseModel):
    campaign_id: str
    start_date: Optional[str] = None


class VoiceCloneSynthesizeRequest(BaseModel):
    voice_id: str = Field(..., min_length=1, max_length=160)
    text: str = Field(..., min_length=3, max_length=2500)
    target_language_code: str = "en-IN"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _strip_think_tags(text: str) -> str:
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()


def _extract_json_object(raw: str) -> Dict[str, Any]:
    cleaned = _strip_think_tags(raw or "")
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    raise ValueError("Model response did not contain valid JSON.")


def _call_chat_with_fallback(
    client: SarvamAI,
    requested_model: str,
    messages: List[Dict[str, str]],
    temperature: float = 0.75,
    max_tokens: int = 2600,
    expect_json: bool = True,
) -> Dict[str, Any]:
    model_to_try = requested_model if requested_model in MODEL_IDS else FALLBACK_MODEL
    used_model = model_to_try
    fallback_used = False
    fallback_reason: Optional[str] = None

    try:
        kwargs: Dict[str, Any] = {
            "model": model_to_try,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if expect_json:
            kwargs["response_format"] = {"type": "json_object"}
        resp = client.chat.completions_v2(**kwargs)
        raw_content = _strip_think_tags(resp.choices[0].message.content or "")
        if expect_json:
            _extract_json_object(raw_content)
        return {
            "raw": raw_content,
            "requested_model": requested_model,
            "used_model": used_model,
            "fallback_used": False,
            "fallback_reason": None,
            "endpoint": "chat.completions_v2",
        }
    except Exception as first_exc:
        first_err = _short_err(first_exc)
        if expect_json and "response_format" in first_err.lower():
            try:
                resp = client.chat.completions_v2(
                    model=model_to_try,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
                raw_content = _strip_think_tags(resp.choices[0].message.content or "")
                _extract_json_object(raw_content)
                return {
                    "raw": raw_content,
                    "requested_model": requested_model,
                    "used_model": model_to_try,
                    "fallback_used": False,
                    "fallback_reason": None,
                    "endpoint": "chat.completions_v2",
                }
            except Exception as retry_exc:
                first_err = _short_err(retry_exc)

        fallback_used = True
        used_model = FALLBACK_MODEL
        fallback_reason = (
            f"{model_to_try} unavailable or invalid output ({first_err}); "
            f"fell back to {FALLBACK_MODEL}."
        )

    try:
        fb_kwargs: Dict[str, Any] = {
            "model": FALLBACK_MODEL,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if expect_json:
            fb_kwargs["response_format"] = {"type": "json_object"}
        resp = client.chat.completions(**fb_kwargs)
        raw_content = _strip_think_tags(resp.choices[0].message.content or "")
        return {
            "raw": raw_content,
            "requested_model": requested_model,
            "used_model": used_model,
            "fallback_used": fallback_used,
            "fallback_reason": fallback_reason,
            "endpoint": "chat.completions",
        }
    except Exception as second_exc:
        if expect_json:
            try:
                resp = client.chat.completions(
                    model=FALLBACK_MODEL,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
                raw_content = _strip_think_tags(resp.choices[0].message.content or "")
                return {
                    "raw": raw_content,
                    "requested_model": requested_model,
                    "used_model": used_model,
                    "fallback_used": fallback_used,
                    "fallback_reason": fallback_reason,
                    "endpoint": "chat.completions",
                }
            except Exception as final_exc:
                raise HTTPException(
                    status_code=502,
                    detail=f"Sarvam generation failed: {_short_err(final_exc)}",
                ) from final_exc
        raise HTTPException(
            status_code=502,
            detail=f"Sarvam generation failed: {_short_err(second_exc)}",
        ) from second_exc


def _brand_voice_instruction(brand_voice_id: Optional[str]) -> str:
    if not brand_voice_id:
        return ""
    profile = db.get_voice_profile(brand_voice_id)
    if not profile:
        return ""
    parts = [f"\nBRAND VOICE PROFILE — {profile['name']}:"]
    if profile.get("style_rules"):
        parts.append(f"- Style rules: {profile['style_rules']}")
    if profile.get("forbidden_words"):
        parts.append(f"- Strictly avoid words/clichés: {profile['forbidden_words']}")
    if profile.get("cta_style"):
        parts.append(f"- CTA style: {profile['cta_style']}")
    if profile.get("example_post"):
        parts.append(f"- Rhythm reference:\n{profile['example_post']}")
    return "\n".join(parts)


def _normalize_content_pack(data: Dict[str, Any], platform_only: Optional[str]) -> Dict[str, Any]:
    def _str_list(val: Any) -> List[str]:
        if isinstance(val, list):
            return [str(x).strip() for x in val if str(x).strip()]
        if isinstance(val, str) and val.strip():
            return [val.strip()]
        return []

    def _slides(val: Any) -> List[Dict[str, str]]:
        out: List[Dict[str, str]] = []
        if isinstance(val, list):
            for item in val:
                if isinstance(item, dict):
                    heading = str(item.get("heading") or item.get("title") or "").strip()
                    body = str(item.get("body") or item.get("text") or "").strip()
                    if heading or body:
                        out.append({"heading": heading or "Slide", "body": body})
                elif isinstance(item, str) and item.strip():
                    out.append({"heading": f"Slide {len(out) + 1}", "body": item.strip()})
        return out

    def _devto(val: Any) -> Dict[str, Any]:
        if isinstance(val, dict):
            title = str(val.get("title") or "What We Built at the Hackathon").strip()
            tags_raw = val.get("tags") or ["hackathon", "buildinpublic", "ai", "sarvam"]
            if isinstance(tags_raw, str):
                tags = [t.strip().lstrip("#").lower() for t in tags_raw.split(",") if t.strip()]
            else:
                tags = [
                    str(t).strip().lstrip("#").lower().replace(" ", "")
                    for t in tags_raw
                    if str(t).strip()
                ]
            tags = [re.sub(r"[^a-z0-9]", "", t) for t in tags if re.sub(r"[^a-z0-9]", "", t)][:4]
            body_md = str(val.get("body_md") or val.get("body") or "").strip()
            return {"title": title, "tags": tags or ["hackathon", "ai"], "body_md": body_md}
        return {
            "title": "Shipping Our Hackathon Build",
            "tags": ["hackathon", "ai", "buildinpublic"],
            "body_md": str(val or "").strip(),
        }

    result: Dict[str, Any] = {}
    if not platform_only or platform_only == "x_thread":
        result["x_thread"] = _str_list(data.get("x_thread"))
    if not platform_only or platform_only == "linkedin_post":
        result["linkedin_post"] = str(data.get("linkedin_post") or "").strip()
    if not platform_only or platform_only == "carousel_slides":
        result["carousel_slides"] = _slides(data.get("carousel_slides"))
    if not platform_only or platform_only == "devto_draft":
        result["devto_draft"] = _devto(data.get("devto_draft"))
    if not platform_only or platform_only == "reel_script":
        result["reel_script"] = str(data.get("reel_script") or "").strip()
    return result


def _build_generate_messages(
    build_log: str,
    tone: str,
    audience: str,
    include_metrics: bool,
    target_language: str,
    brand_voice_id: Optional[str],
    platform_only: Optional[str],
) -> List[Dict[str, str]]:
    tone_note = TONE_GUIDANCE.get(tone, TONE_GUIDANCE["build-in-public"])
    metrics_note = (
        "Highlight concrete numbers, timings, tradeoffs, or deltas found in the build log "
        "(do NOT invent fake benchmarks)."
        if include_metrics
        else "Keep the focus on narrative, insight, and craft rather than numeric stats."
    )
    lang_note = (
        "Write in natural Indian English suitable for tech creators."
        if target_language == "en-IN"
        else (
            f"Keep social posts in crisp English (or light Hinglish vibe if natural for "
            f"{LANGUAGE_NAME_MAP.get(target_language, target_language)} creators), and write "
            "the `reel_script` in natural spoken phrasing ready for Mayura translation & Bulbul TTS."
        )
    )
    voice_block = _brand_voice_instruction(brand_voice_id)

    if platform_only:
        schema_map = {
            "x_thread": '{"x_thread": ["tweet 1 (<=270 chars, killer hook)", "tweet 2", "tweet 3", "tweet 4", "tweet 5 (CTA)"]}',
            "linkedin_post": '{"linkedin_post": "Full LinkedIn post with short punchy paragraphs, hook line, lesson, and engaging closing question."}',
            "carousel_slides": '{"carousel_slides": [{"heading": "Short Cover Hook", "body": "Crisp 1-2 sentence subtitle"}, ... 5 slides total]}',
            "devto_draft": '{"devto_draft": {"title": "Catchy DEV.to Title", "tags": ["hackathon", "ai", "sarvam", "buildinpublic"], "body_md": "Clean markdown mini-post with ## headings, bullet takeaways, and code-style specificity."}}',
            "reel_script": '{"reel_script": "25-35 second spoken voiceover script (55-85 words), energetic, conversational, zero stage directions or emojis."}',
        }
        schema_desc = schema_map[platform_only]
        task_line = f"Regenerate ONLY the `{platform_only}` asset with a fresh, sharper creative angle."
    else:
        schema_desc = """{
  "x_thread": ["tweet 1 (<=270 chars, killer hook)", "tweet 2 (<=270 chars)", "tweet 3 (<=270 chars)", "tweet 4 (<=270 chars)", "tweet 5 (<=270 chars, punchy takeaway + CTA)"],
  "linkedin_post": "Founder/builder LinkedIn post (120-210 words) with strong opening hook, short readable paragraphs, real takeaway, and question CTA.",
  "carousel_slides": [
    {"heading": "Slide 1 cover hook (3-7 words)", "body": "Crisp subtitle"},
    {"heading": "The Problem", "body": "1-2 punchy sentences"},
    {"heading": "The Build", "body": "1-2 punchy sentences"},
    {"heading": "The Breakthrough", "body": "1-2 punchy sentences"},
    {"heading": "What's Next", "body": "1-2 punchy sentences + CTA"}
  ],
  "devto_draft": {
    "title": "Specific, engaging DEV.to post title",
    "tags": ["hackathon", "buildinpublic", "ai", "sarvam"],
    "body_md": "Clean markdown mini-post (180-280 words) with ## headings, bullet points, technical clarity, and a friendly sign-off."
  },
  "reel_script": "25-35 second spoken voiceover script (55-85 words) written purely for audio delivery—NO bracketed stage directions, NO hashtags, NO emojis, natural spoken rhythm."
}"""
        task_line = "Turn this raw hackathon build log into a cohesive multi-platform content pack."

    system_prompt = (
        "You are KathaCast Lab v2, an elite developer-creator editorial director specializing "
        "in viral build-in-public hackathon stories. Write like a sharp, tasteful human engineer—"
        "never generic AI marketing slop (avoid 'thrilled to announce', 'game-changer', "
        "'revolutionize', 'buckle up', 'dive into').\n"
        f"Tone: {tone} — {tone_note}\n"
        f"Metrics rule: {metrics_note}\n"
        f"Language note: {lang_note}"
        f"{voice_block}\n"
        "Respond with ONLY a valid JSON object matching the exact schema requested. No preamble."
    )

    user_prompt = (
        f"{task_line}\n"
        f"Target audience: {audience}\n\n"
        f"RAW BUILD LOG:\n{build_log.strip()}\n\n"
        f"REQUIRED JSON SCHEMA:\n{schema_desc}"
    )

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def _clamp_prob(v: Any, default: float = 0.0) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return max(0.0, min(1.0, round(f, 4)))


def _normalize_probs(raw_map: Dict[str, Any], keys: List[str]) -> Dict[str, float]:
    vals = {k: _clamp_prob(raw_map.get(k, 0.0)) for k in keys}
    total = sum(vals.values())
    if total <= 0:
        even = round(1.0 / max(1, len(keys)), 4)
        return {k: even for k in keys}
    return {k: round(v / total, 4) for k, v in vals.items()}


def _generate_hook_rewrite(
    client: SarvamAI, hook: str, platform: str, stop_scroll: float, virality_label: str
) -> Dict[str, str]:
    prompt = [
        {
            "role": "system",
            "content": (
                "You are a viral technical hook editor. Rewrite the user's draft opening hook "
                "so it stops the scroll faster on the target platform while staying truthful "
                "and tasteful (zero clickbait clichés). Return strictly JSON: "
                '{"rewrite": "...", "rationale": "One crisp sentence explaining what improved."}'
            ),
        },
        {
            "role": "user",
            "content": (
                f"Platform: {platform}\n"
                f"Prism Stop-Scroll Score: {round(stop_scroll * 100)}%\n"
                f"Predicted Virality Tier: {virality_label}\n"
                f"Draft Hook: {hook}\n"
            ),
        },
    ]
    try:
        res = _call_chat_with_fallback(
            client,
            requested_model=FALLBACK_MODEL,
            messages=prompt,
            temperature=0.7,
            max_tokens=300,
            expect_json=True,
        )
        parsed = _extract_json_object(res["raw"])
        return {
            "rewrite": str(parsed.get("rewrite") or hook).strip(),
            "rationale": str(parsed.get("rationale") or "Tightened specificity and tension.").strip(),
        }
    except Exception:
        return {
            "rewrite": hook,
            "rationale": "Hook rewrite unavailable right now; keeping original draft.",
        }


def _content_studio_capabilities() -> Dict[str, Any]:
    api_configured = bool(_get_api_key())
    dubbing_methods: List[str] = ["create", "upload", "start", "get_live_status", "get_export_status"]
    cloning_methods: List[str] = ["create_voice", "convert", "convert_stream", "list_voices", "get_voice", "detect_watermark"]
    sdk_available = False
    try:
        probe = SarvamAI(api_subscription_key=_get_api_key() or "probe_only")
        dubbing_methods = [m for m in dir(probe.dubbing) if not m.startswith("_") and m != "with_raw_response"]
        cloning_methods = [m for m in dir(probe.voice_cloning) if not m.startswith("_") and m != "with_raw_response"]
        sdk_available = True
    except Exception:
        pass
    return {
        "sdk_ready": sdk_available,
        "api_configured": api_configured,
        "dubbing": {
            "namespace": "client.dubbing",
            "status": "ready" if (sdk_available and api_configured) else "hook_configured",
            "methods": dubbing_methods,
            "description": "Auto-dub recorded demo videos across Indian languages with synced timing.",
        },
        "voice_cloning": {
            "namespace": "client.voice_cloning",
            "status": "ready" if (sdk_available and api_configured) else "hook_configured",
            "methods": cloning_methods,
            "description": "Clone your creator voice once to narrate reels in 11 Indian languages.",
        },
        "note": (
            "Audio reel tracks synthesized via Mayura + Bulbul v3 are cached in SQLite "
            "and ready to pass into client.dubbing & client.voice_cloning."
        ),
    }


def _campaign_to_markdown(camp: Dict[str, Any]) -> str:
    lines = [
        f"# {camp['title']}",
        "",
        f"- **Status:** {camp['status']}",
        f"- **Tone:** {camp['tone']}",
        f"- **Model:** `{camp['model_used']}`",
        f"- **Audience:** {camp['audience']}",
        f"- **Target Language:** `{camp['target_language']}`",
    ]
    if camp.get("scheduled_date"):
        lines.append(f"- **Scheduled Date:** {camp['scheduled_date']}")
    lines.extend(["", "## Raw Build Log", "", camp["build_log"], "", "## X / Twitter Thread", ""])
    for i, t in enumerate(camp.get("x_thread") or [], 1):
        lines.extend([f"**{i}/{len(camp['x_thread'])}**", "", t, ""])
    lines.extend(["## LinkedIn Post", "", camp.get("linkedin_post") or "", "", "## Instagram Carousel", ""])
    for i, s in enumerate(camp.get("carousel_slides") or [], 1):
        lines.append(f"### Slide {i}: {s.get('heading', '')}")
        lines.extend([s.get("body", ""), ""])
    devto = camp.get("devto_draft") or {}
    tags = ", ".join(devto.get("tags") or [])
    lines.extend([
        "## DEV.to Draft",
        "",
        f"**Title:** {devto.get('title', '')}",
        f"**Tags:** {tags}",
        "",
        devto.get("body_md", ""),
        "",
        "## Reel Voiceover Script",
        "",
        camp.get("reel_script") or "",
        "",
    ])
    return "\n".join(lines)


def _derive_title(build_log: str, devto_title: Optional[str] = None) -> str:
    if devto_title and len(devto_title.strip()) >= 4:
        return devto_title.strip()[:90]
    first = next((ln.lstrip("-•* ").strip() for ln in build_log.splitlines() if ln.strip()), "New Build Campaign")
    return first[:78]


def _run_generation(
    build_log: str,
    tone: str,
    model: str,
    audience: str,
    include_metrics: bool,
    target_language: str,
    brand_voice_id: Optional[str],
    platform_only: Optional[str],
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    client = _get_client()
    messages = _build_generate_messages(
        build_log=build_log,
        tone=tone,
        audience=audience,
        include_metrics=include_metrics,
        target_language=target_language,
        brand_voice_id=brand_voice_id,
        platform_only=platform_only,
    )
    chat_res = _call_chat_with_fallback(
        client=client,
        requested_model=model,
        messages=messages,
        temperature=0.78,
        max_tokens=2800 if not platform_only else 1200,
        expect_json=True,
    )
    try:
        parsed = _extract_json_object(chat_res["raw"])
    except ValueError:
        recovery = _call_chat_with_fallback(
            client=client,
            requested_model=FALLBACK_MODEL,
            messages=messages
            + [{"role": "system", "content": "IMPORTANT: Output strictly raw JSON only. No fences or prose."}],
            temperature=0.55,
            max_tokens=2600,
            expect_json=True,
        )
        chat_res["used_model"] = FALLBACK_MODEL
        chat_res["fallback_used"] = True
        chat_res["fallback_reason"] = (
            chat_res["fallback_reason"] or f"Retried with {FALLBACK_MODEL} after non-JSON output."
        )
        chat_res["endpoint"] = recovery["endpoint"]
        try:
            parsed = _extract_json_object(recovery["raw"])
        except ValueError as exc:
            raise HTTPException(
                status_code=502,
                detail="Model output could not be parsed as structured content JSON.",
            ) from exc

    normalized = _normalize_content_pack(parsed, platform_only)
    latency_ms = round((time.perf_counter() - t0) * 1000)
    return {
        **normalized,
        "requested_model": chat_res["requested_model"],
        "used_model": chat_res["used_model"],
        "endpoint": chat_res["endpoint"],
        "fallback_used": chat_res["fallback_used"],
        "fallback_reason": chat_res["fallback_reason"],
        "platform_only": platform_only,
        "tone": tone,
        "latency_ms": latency_ms,
    }


# ---------------------------------------------------------------------------
# FastAPI App
# ---------------------------------------------------------------------------

app = FastAPI(title="KathaCast Lab v2", version="2.0.0")


@app.get("/api/health")
def health() -> Dict[str, Any]:
    api_configured = bool(_get_api_key())
    return {
        "status": "ok",
        "app": "KathaCast Lab v2",
        "version": "2.0.0",
        "track": "07 — Post More Online",
        "port": 8007,
        "api_key_configured": api_configured,
        "db_path": db.DB_PATH.name,
        "models": TOKEN_FACTORY_MODELS,
        "default_model": FALLBACK_MODEL,
        "prism_model": "sarvam-prism",
        "tts_model": "bulbul:v3",
        "stt_model": "saaras:v4",
        "translation_model": "mayura:v1",
        "speakers": BULBUL_SPEAKERS,
        "languages": SUPPORTED_LANGUAGES,
        "overview": db.get_overview(),
        "content_studio": _content_studio_capabilities(),
    }


@app.get("/api/overview")
def api_overview() -> Dict[str, Any]:
    return {
        **db.get_overview(),
        "recent_campaigns": db.list_campaigns()[:6],
        "top_hooks": db.list_hooks(sort_by="score")[:5],
        "voice_profiles": db.list_voice_profiles(),
    }


@app.get("/api/content-studio/status")
def content_studio_status() -> Dict[str, Any]:
    return _content_studio_capabilities()


# ── Campaigns CRUD ──────────────────────────────────────────────────────────

@app.get("/api/campaigns")
def api_list_campaigns(status: Optional[str] = Query(default=None)) -> Dict[str, Any]:
    return {"campaigns": db.list_campaigns(status=status)}


@app.post("/api/campaigns")
def api_create_campaign(req: CampaignCreateRequest) -> Dict[str, Any]:
    camp = db.create_campaign(req.model_dump())
    return {"campaign": camp}


@app.get("/api/campaigns/{campaign_id}")
def api_get_campaign(campaign_id: str) -> Dict[str, Any]:
    camp = db.get_campaign(campaign_id)
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return {"campaign": camp}


@app.patch("/api/campaigns/{campaign_id}")
def api_patch_campaign(campaign_id: str, req: CampaignPatchRequest) -> Dict[str, Any]:
    payload = req.model_dump(exclude_unset=True)
    camp = db.update_campaign(campaign_id, payload)
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return {"campaign": camp}


@app.delete("/api/campaigns/{campaign_id}")
def api_delete_campaign(campaign_id: str) -> Dict[str, Any]:
    ok = db.delete_campaign(campaign_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return {"deleted": True, "id": campaign_id}


# ── Token Factory Generation & Single-Card Regenerate ───────────────────────

@app.post("/api/generate")
def generate_content(req: GenerateRequest) -> Dict[str, Any]:
    res = _run_generation(
        build_log=req.build_log,
        tone=req.tone,
        model=req.model,
        audience=req.audience,
        include_metrics=req.include_metrics,
        target_language=req.target_language,
        brand_voice_id=req.brand_voice_id,
        platform_only=req.platform_only,
    )

    saved_campaign: Optional[Dict[str, Any]] = None
    if req.save_to_db:
        if req.campaign_id and db.get_campaign(req.campaign_id):
            patch_data: Dict[str, Any] = {
                "build_log": req.build_log,
                "tone": req.tone,
                "audience": req.audience,
                "model_used": res["used_model"],
                "brand_voice_id": req.brand_voice_id,
                "target_language": req.target_language,
            }
            for key in PLATFORM_KEYS:
                if key in res:
                    patch_data[key] = res[key]
            saved_campaign = db.update_campaign(req.campaign_id, patch_data)
        elif not req.platform_only:
            title = (req.title or "").strip() or _derive_title(
                req.build_log,
                (res.get("devto_draft") or {}).get("title"),
            )
            saved_campaign = db.create_campaign(
                {
                    "title": title,
                    "build_log": req.build_log,
                    "tone": req.tone,
                    "audience": req.audience,
                    "model_used": res["used_model"],
                    "brand_voice_id": req.brand_voice_id,
                    "target_language": req.target_language,
                    "x_thread": res.get("x_thread") or [],
                    "linkedin_post": res.get("linkedin_post") or "",
                    "carousel_slides": res.get("carousel_slides") or [],
                    "devto_draft": res.get("devto_draft") or {},
                    "reel_script": res.get("reel_script") or "",
                    "status": "draft",
                }
            )

    return {**res, "campaign": saved_campaign}


@app.post("/api/regenerate-card")
def regenerate_card(req: RegenerateCardRequest) -> Dict[str, Any]:
    res = _run_generation(
        build_log=req.build_log,
        tone=req.tone,
        model=req.model,
        audience=req.audience,
        include_metrics=req.include_metrics,
        target_language=req.target_language,
        brand_voice_id=req.brand_voice_id,
        platform_only=req.platform,
    )
    saved_campaign: Optional[Dict[str, Any]] = None
    if req.campaign_id and db.get_campaign(req.campaign_id):
        saved_campaign = db.update_campaign(
            req.campaign_id,
            {req.platform: res.get(req.platform), "model_used": res["used_model"]},
        )
    return {**res, "campaign": saved_campaign}


# ── A/B Model Duel Arena ────────────────────────────────────────────────────

@app.post("/api/duel")
def model_duel(req: DuelRequest) -> Dict[str, Any]:
    client = _get_client()
    voice_block = _brand_voice_instruction(req.brand_voice_id)
    tone_note = TONE_GUIDANCE.get(req.tone, TONE_GUIDANCE["build-in-public"])

    messages = [
        {
            "role": "system",
            "content": (
                f"You are KathaCast Lab, crafting ONE sharp, publish-ready {req.platform.upper()} post/hook. "
                f"Tone: {req.tone} — {tone_note}."
                f"{voice_block}\n"
                "No preamble, no quotes around the output, zero AI clichés. Keep it crisp and punchy."
            ),
        },
        {"role": "user", "content": req.prompt.strip()},
    ]

    def _run_one(model_id: str) -> Dict[str, Any]:
        t0 = time.perf_counter()
        res = _call_chat_with_fallback(
            client=client,
            requested_model=model_id,
            messages=messages,
            temperature=0.82,
            max_tokens=700,
            expect_json=False,
        )
        return {
            "requested_model": model_id,
            "used_model": res["used_model"],
            "text": _strip_think_tags(res["raw"]),
            "latency_ms": round((time.perf_counter() - t0) * 1000),
            "fallback_used": res["fallback_used"],
            "fallback_reason": res["fallback_reason"],
        }

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_a = pool.submit(_run_one, req.model_a)
        fut_b = pool.submit(_run_one, req.model_b)
        out_a = fut_a.result()
        out_b = fut_b.result()

    saved = db.save_duel_run(
        {
            "prompt": req.prompt.strip(),
            "platform": req.platform,
            "tone": req.tone,
            "model_a": out_a["used_model"],
            "model_b": out_b["used_model"],
            "output_a": out_a["text"],
            "output_b": out_b["text"],
            "latency_a_ms": out_a["latency_ms"],
            "latency_b_ms": out_b["latency_ms"],
        }
    )

    return {
        "duel": saved,
        "a": out_a,
        "b": out_b,
    }


@app.get("/api/duels")
def api_list_duels() -> Dict[str, Any]:
    return {"duels": db.list_duel_runs()}


@app.post("/api/duel/{duel_id}/vote")
def api_vote_duel(duel_id: str, req: DuelVoteRequest) -> Dict[str, Any]:
    updated = db.vote_duel_winner(duel_id, req.winner)
    if not updated:
        raise HTTPException(status_code=404, detail="Duel not found.")
    return {"duel": updated}


# ── Sarvam Prism Hook Lab & Leaderboard ─────────────────────────────────────

@app.post("/api/score-hook")
def score_hook(req: ScoreHookRequest) -> Dict[str, Any]:
    t0 = time.perf_counter()
    client = _get_client()

    scorer_model = "sarvam-prism"
    fallback_used = False
    fallback_reason: Optional[str] = None

    stop_scroll_prob = 0.0
    best_platform = req.platform
    best_platform_confidence = 0.5
    platform_probs: Dict[str, float] = {}
    virality_score = 1.5
    virality_confidence = 0.5
    virality_legend: Dict[str, str] = {str(i): label for i, label in enumerate(VIRALITY_LEVELS)}
    virality_probs: Dict[str, float] = {}

    try:
        prism_resp = client.decisions.create(
            model="sarvam-prism",
            state={
                "draft_hook": req.hook.strip(),
                "intended_platform": req.platform,
                "context": "Developer / AI hackathon build-in-public social media post",
            },
            questions={
                "stop_scroll": {
                    "type": "noul",
                    "instructions": (
                        "Would this opening hook make a busy software developer stop scrolling "
                        "their feed and click/read more?"
                    ),
                    "criteria": {
                        "true": "Specific, curious, concrete tension, crisp rhythm, earns the next line.",
                        "false": "Generic, vague, overly promotional, cliché-heavy, or boring opening.",
                    },
                },
                "best_platform": {
                    "type": "choice",
                    "instructions": "Which platform best fits the tone and structure of this hook?",
                    "criteria": PRISM_PLATFORM_CRITERIA,
                },
                "virality_tier": {
                    "type": "score",
                    "instructions": "Predict the organic share/engagement potential of this hook among builders.",
                    "criteria": VIRALITY_LEVELS,
                },
            },
        )
        answers = prism_resp.answers or {}

        ss_ans = answers.get("stop_scroll")
        if ss_ans is not None and hasattr(ss_ans, "noul"):
            stop_scroll_prob = _clamp_prob(ss_ans.noul)

        bp_ans = answers.get("best_platform")
        if bp_ans is not None and hasattr(bp_ans, "choice"):
            best_platform = str(bp_ans.choice)
            best_platform_confidence = _clamp_prob(getattr(bp_ans, "confidence", 0.5))
            raw_bp_probs = dict(getattr(bp_ans, "probabilities", {}) or {})
            platform_probs = _normalize_probs(raw_bp_probs, list(PRISM_PLATFORM_CRITERIA.keys()))

        vt_ans = answers.get("virality_tier")
        if vt_ans is not None and hasattr(vt_ans, "score"):
            virality_score = round(float(vt_ans.score), 2)
            virality_confidence = _clamp_prob(getattr(vt_ans, "confidence", 0.5))
            raw_legend = dict(getattr(vt_ans, "legend", {}) or {})
            if raw_legend:
                virality_legend = {str(k): str(v) for k, v in raw_legend.items()}
            raw_vt_probs = dict(getattr(vt_ans, "probabilities", {}) or {})
            virality_probs = _normalize_probs(
                {str(k): v for k, v in raw_vt_probs.items()},
                list(virality_legend.keys()),
            )
    except Exception as exc:
        fallback_used = True
        scorer_model = FALLBACK_MODEL
        fallback_reason = f"Sarvam Prism unavailable ({_short_err(exc)}); estimated via {FALLBACK_MODEL}."

        fallback_messages = [
            {
                "role": "system",
                "content": (
                    "Evaluate this developer hackathon social hook honestly. Return strictly JSON:\n"
                    "{\n"
                    '  "stop_scroll_prob": 0.0 to 1.0,\n'
                    '  "best_platform": "x" | "linkedin" | "instagram" | "devto",\n'
                    '  "platform_probabilities": {"x": 0.0, "linkedin": 0.0, "instagram": 0.0, "devto": 0.0},\n'
                    '  "virality_tier_score": 0.0 to 3.0,\n'
                    '  "virality_probabilities": {"0": 0.0, "1": 0.0, "2": 0.0, "3": 0.0}\n'
                    "}\n"
                    "Where 0=Scroll-Past, 1=Niche Interest, 2=Strong Share, 3=Breakout Viral."
                ),
            },
            {
                "role": "user",
                "content": f"Platform: {req.platform}\nHook: {req.hook.strip()}",
            },
        ]
        res = _call_chat_with_fallback(
            client=client,
            requested_model=FALLBACK_MODEL,
            messages=fallback_messages,
            temperature=0.2,
            max_tokens=350,
            expect_json=True,
        )
        parsed = _extract_json_object(res["raw"])
        stop_scroll_prob = _clamp_prob(parsed.get("stop_scroll_prob"), 0.55)
        bp_candidate = str(parsed.get("best_platform") or req.platform).lower()
        best_platform = bp_candidate if bp_candidate in PRISM_PLATFORM_CRITERIA else req.platform
        platform_probs = _normalize_probs(
            parsed.get("platform_probabilities") or {}, list(PRISM_PLATFORM_CRITERIA.keys())
        )
        best_platform_confidence = platform_probs.get(best_platform, 0.5)
        try:
            virality_score = max(0.0, min(3.0, round(float(parsed.get("virality_tier_score", 1.5)), 2)))
        except (TypeError, ValueError):
            virality_score = 1.5
        virality_probs = _normalize_probs(
            {str(k): v for k, v in (parsed.get("virality_probabilities") or {}).items()},
            ["0", "1", "2", "3"],
        )
        virality_confidence = max(virality_probs.values()) if virality_probs else 0.5

    tier_idx = max(0, min(len(VIRALITY_LEVELS) - 1, int(round(virality_score))))
    virality_label = virality_legend.get(str(tier_idx), VIRALITY_LEVELS[tier_idx])

    rewrite_data = _generate_hook_rewrite(
        client=client,
        hook=req.hook.strip(),
        platform=req.platform,
        stop_scroll=stop_scroll_prob,
        virality_label=virality_label,
    )

    latency_ms = round((time.perf_counter() - t0) * 1000)

    saved_hook: Optional[Dict[str, Any]] = None
    if req.save:
        saved_hook = db.save_hook_score(
            {
                "campaign_id": req.campaign_id,
                "hook_text": req.hook.strip(),
                "platform": req.platform,
                "stop_scroll_prob": stop_scroll_prob,
                "best_platform": best_platform,
                "virality_tier": virality_label,
                "virality_score": virality_score,
                "rewrite_text": rewrite_data["rewrite"],
                "rewrite_rationale": rewrite_data["rationale"],
                "scorer_model": scorer_model,
                "raw_prism": {
                    "platform_probabilities": platform_probs,
                    "virality_probabilities": virality_probs,
                    "virality_legend": virality_legend,
                },
            }
        )

    return {
        "hook": req.hook.strip(),
        "platform": req.platform,
        "stop_scroll_prob": stop_scroll_prob,
        "best_platform": best_platform,
        "best_platform_confidence": best_platform_confidence,
        "platform_probabilities": platform_probs,
        "virality_tier_score": virality_score,
        "virality_tier_confidence": virality_confidence,
        "virality_tier_label": virality_label,
        "virality_legend": virality_legend,
        "virality_probabilities": virality_probs,
        "rewrite": rewrite_data["rewrite"],
        "rewrite_rationale": rewrite_data["rationale"],
        "scorer_model": scorer_model,
        "fallback_used": fallback_used,
        "fallback_reason": fallback_reason,
        "latency_ms": latency_ms,
        "saved_hook": saved_hook,
    }


@app.get("/api/hooks")
def api_list_hooks(sort: str = Query(default="score")) -> Dict[str, Any]:
    return {"hooks": db.list_hooks(sort_by="recent" if sort == "recent" else "score")}


@app.delete("/api/hooks/{hook_id}")
def api_delete_hook(hook_id: str) -> Dict[str, Any]:
    if not db.delete_hook(hook_id):
        raise HTTPException(status_code=404, detail="Hook not found.")
    return {"deleted": True, "id": hook_id}


# ── Brand Voice Profiles CRUD ───────────────────────────────────────────────

@app.get("/api/voice-profiles")
def api_list_voices() -> Dict[str, Any]:
    return {"profiles": db.list_voice_profiles()}


@app.post("/api/voice-profiles")
def api_create_voice(req: VoiceProfileRequest) -> Dict[str, Any]:
    try:
        profile = db.create_voice_profile(req.model_dump())
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not create profile: {_short_err(exc)}") from exc
    return {"profile": profile}


@app.patch("/api/voice-profiles/{profile_id}")
def api_update_voice(profile_id: str, req: VoiceProfileRequest) -> Dict[str, Any]:
    profile = db.update_voice_profile(profile_id, req.model_dump(exclude_unset=True))
    if not profile:
        raise HTTPException(status_code=404, detail="Voice profile not found.")
    return {"profile": profile}


@app.delete("/api/voice-profiles/{profile_id}")
def api_delete_voice(profile_id: str) -> Dict[str, Any]:
    if not db.delete_voice_profile(profile_id):
        raise HTTPException(status_code=404, detail="Voice profile not found.")
    return {"deleted": True, "id": profile_id}


# ── Mayura Translate + Bulbul TTS (SQLite Cached) ───────────────────────────

@app.post("/api/voiceover")
def generate_voiceover(req: VoiceoverRequest) -> Dict[str, Any]:
    t0 = time.perf_counter()
    lang_code = req.target_language_code if req.target_language_code in LANGUAGE_CODES else "en-IN"
    speaker = req.speaker if req.speaker in SPEAKER_IDS else "shubh"
    original_script = req.script.strip()

    # Check cache first when translation is skipped or target is English
    if not req.bypass_cache and (not req.translate or lang_code == "en-IN"):
        cached = db.get_cached_audio(lang_code, speaker, original_script[:2400].strip())
        if cached:
            latency_ms = round((time.perf_counter() - t0) * 1000)
            db.save_voiceover_record(
                {
                    "campaign_id": req.campaign_id,
                    "script_text": original_script,
                    "translated_text": "",
                    "language_code": lang_code,
                    "speaker": speaker,
                    "pace": req.pace,
                    "translation_model": "",
                    "tts_model": "bulbul:v3",
                    "cache_key": cached["cache_key"],
                }
            )
            return {
                "audio_base64": cached["audio_base64"],
                "mime_type": cached["mime_type"],
                "codec": cached["codec"],
                "tts_model": "bulbul:v3",
                "speaker": speaker,
                "language_code": lang_code,
                "original_script": original_script,
                "spoken_text": original_script[:2400].strip(),
                "translation_used": False,
                "translation_model": None,
                "translation_fallback_reason": None,
                "cache_hit": True,
                "latency_ms": latency_ms,
                "content_studio_hooks": ["client.dubbing", "client.voice_cloning"],
            }

    client = _get_client()
    spoken_text = original_script
    translation_used = False
    translation_model: Optional[str] = None
    translation_fallback_reason: Optional[str] = None

    if req.translate and lang_code != "en-IN":
        translate_input = original_script[:1900]
        try:
            trans = client.text.translate(
                input=translate_input,
                source_language_code="auto",
                target_language_code=lang_code,
                model="mayura:v1",
                mode=req.mode,
            )
            if trans.translated_text and trans.translated_text.strip():
                spoken_text = trans.translated_text.strip()
                translation_used = True
                translation_model = "mayura:v1"
        except Exception as exc:
            first_err = _short_err(exc)
            try:
                trans = client.text.translate(
                    input=translate_input,
                    source_language_code="auto",
                    target_language_code=lang_code,
                    model="sarvam-translate:v1",
                )
                if trans.translated_text and trans.translated_text.strip():
                    spoken_text = trans.translated_text.strip()
                    translation_used = True
                    translation_model = "sarvam-translate:v1"
                    translation_fallback_reason = (
                        f"mayura:v1 fallback to sarvam-translate:v1 ({first_err})"
                    )
            except Exception as exc2:
                translation_fallback_reason = (
                    f"Translation skipped ({_short_err(exc2)}); speaking original script."
                )

    tts_text = spoken_text[:2400].strip()

    # Check SHA-256 audio cache after translation resolves exact spoken_text
    if not req.bypass_cache:
        cached = db.get_cached_audio(lang_code, speaker, tts_text)
        if cached:
            latency_ms = round((time.perf_counter() - t0) * 1000)
            db.save_voiceover_record(
                {
                    "campaign_id": req.campaign_id,
                    "script_text": original_script,
                    "translated_text": tts_text if translation_used else "",
                    "language_code": lang_code,
                    "speaker": speaker,
                    "pace": req.pace,
                    "translation_model": translation_model or "",
                    "tts_model": "bulbul:v3",
                    "cache_key": cached["cache_key"],
                }
            )
            return {
                "audio_base64": cached["audio_base64"],
                "mime_type": cached["mime_type"],
                "codec": cached["codec"],
                "tts_model": "bulbul:v3",
                "speaker": speaker,
                "language_code": lang_code,
                "original_script": original_script,
                "spoken_text": tts_text,
                "translation_used": translation_used,
                "translation_model": translation_model,
                "translation_fallback_reason": translation_fallback_reason,
                "cache_hit": True,
                "latency_ms": latency_ms,
                "content_studio_hooks": ["client.dubbing", "client.voice_cloning"],
            }

    output_codec = "mp3"
    mime_type = "audio/mpeg"
    try:
        tts_resp = client.text_to_speech.convert(
            text=tts_text,
            language_code=lang_code,
            speaker=speaker,
            pace=req.pace,
            model="bulbul:v3",
            output_audio_codec=output_codec,
        )
    except Exception as exc:
        try:
            output_codec = "wav"
            mime_type = "audio/wav"
            tts_resp = client.text_to_speech.convert(
                text=tts_text,
                language_code=lang_code,
                speaker="shubh",
                pace=req.pace,
                model="bulbul:v3",
                output_audio_codec=output_codec,
            )
            speaker = "shubh"
        except Exception as exc2:
            raise HTTPException(
                status_code=502,
                detail=f"Bulbul TTS synthesis failed: {_short_err(exc2)} (initial: {_short_err(exc)})",
            ) from exc2

    audios = tts_resp.audios or []
    if not audios:
        raise HTTPException(status_code=502, detail="Bulbul TTS returned empty audio.")

    cache_key = db.save_cached_audio(
        language_code=lang_code,
        speaker=speaker,
        text=tts_text,
        audio_base64=audios[0],
        mime_type=mime_type,
        codec=output_codec,
    )
    db.save_voiceover_record(
        {
            "campaign_id": req.campaign_id,
            "script_text": original_script,
            "translated_text": tts_text if translation_used else "",
            "language_code": lang_code,
            "speaker": speaker,
            "pace": req.pace,
            "translation_model": translation_model or "",
            "tts_model": "bulbul:v3",
            "cache_key": cache_key,
        }
    )

    latency_ms = round((time.perf_counter() - t0) * 1000)
    return {
        "audio_base64": audios[0],
        "mime_type": mime_type,
        "codec": output_codec,
        "tts_model": "bulbul:v3",
        "speaker": speaker,
        "language_code": lang_code,
        "original_script": original_script,
        "spoken_text": tts_text,
        "translation_used": translation_used,
        "translation_model": translation_model,
        "translation_fallback_reason": translation_fallback_reason,
        "cache_hit": False,
        "latency_ms": latency_ms,
        "content_studio_hooks": ["client.dubbing", "client.voice_cloning"],
    }


@app.get("/api/voiceovers")
def api_list_voiceovers() -> Dict[str, Any]:
    return {"voiceovers": db.list_voiceovers()}


# ── Saaras STT Voice-to-Log Capture ─────────────────────────────────────────

@app.post("/api/transcribe-log")
async def transcribe_log(
    file: UploadFile = File(...),
    mode: str = Form("codemix"),
) -> Dict[str, Any]:
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty audio recording.")
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Audio file exceeds 15 MB limit.")

    filename = file.filename or "build_log.webm"
    content_type = file.content_type or "audio/webm"
    if mode not in ("transcribe", "translate", "verbatim", "translit", "codemix"):
        mode = "codemix"

    client = _get_client()
    t0 = time.perf_counter()
    try:
        response = client.speech_to_text.transcribe(
            file=(filename, io.BytesIO(data), content_type),
            model="saaras:v4",
            mode=mode,
        )
        transcript = str(getattr(response, "transcript", "") or "").strip()
        lang_code = str(getattr(response, "language_code", "") or "unknown")
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Saaras STT transcription failed: {_short_err(exc)}",
        ) from exc

    return {
        "transcript": transcript,
        "language_code": lang_code,
        "mode": mode,
        "model": "saaras:v4",
        "latency_ms": round((time.perf_counter() - t0) * 1000),
    }


# ── Content Calendar & Queue ────────────────────────────────────────────────

@app.get("/api/calendar")
def api_list_calendar() -> Dict[str, Any]:
    return {"items": db.list_calendar()}


@app.post("/api/calendar")
def api_create_calendar(req: CalendarCreateRequest) -> Dict[str, Any]:
    item = db.create_calendar_item(req.model_dump())
    return {"item": item}


@app.patch("/api/calendar/{item_id}")
def api_patch_calendar(item_id: str, req: CalendarPatchRequest) -> Dict[str, Any]:
    item = db.update_calendar_item(item_id, req.model_dump(exclude_unset=True))
    if not item:
        raise HTTPException(status_code=404, detail="Calendar entry not found.")
    return {"item": item}


@app.delete("/api/calendar/{item_id}")
def api_delete_calendar(item_id: str) -> Dict[str, Any]:
    if not db.delete_calendar_item(item_id):
        raise HTTPException(status_code=404, detail="Calendar entry not found.")
    return {"deleted": True, "id": item_id}


# ── Analytics & FTS5 Search ─────────────────────────────────────────────────

@app.get("/api/analytics")
def api_analytics() -> Dict[str, Any]:
    return db.get_analytics()


@app.get("/api/search")
def api_search(q: str = Query(default=""), limit: int = Query(default=20)) -> Dict[str, Any]:
    return {"query": q, "results": db.search_creator(q, limit=min(limit, 40))}


# ── Publish Pack Exports (.md & .json) ──────────────────────────────────────

@app.get("/api/export/markdown/{campaign_id}")
def export_markdown(campaign_id: str) -> PlainTextResponse:
    camp = db.get_campaign(campaign_id)
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    slug = re.sub(r"[^a-z0-9]+", "-", camp["title"].lower()).strip("-") or "kathacast-pack"
    return PlainTextResponse(
        content=_campaign_to_markdown(camp),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{slug}.md"'},
    )


@app.get("/api/export/json/{campaign_id}")
def export_json(campaign_id: str) -> JSONResponse:
    camp = db.get_campaign(campaign_id)
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    slug = re.sub(r"[^a-z0-9]+", "-", camp["title"].lower()).strip("-") or "kathacast-pack"
    return JSONResponse(
        content=camp,
        headers={"Content-Disposition": f'attachment; filename="{slug}.json"'},
    )


# ---------------------------------------------------------------------------
# Advanced Creator OS Endpoints (Pre-Flight Linter, Hook Tournament,
# Smart Auto-Schedule, Live Content Studio, Visual Carousel Deck Export)
# ---------------------------------------------------------------------------

def _lint_campaign_assets(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Run deterministic, platform-specific pre-flight diagnostics on campaign assets."""
    x_thread: List[str] = [str(t or "").strip() for t in (payload.get("x_thread") or []) if str(t or "").strip()]
    linkedin_post: str = str(payload.get("linkedin_post") or "").strip()
    carousel_slides: List[Dict[str, Any]] = list(payload.get("carousel_slides") or [])
    devto_draft: Dict[str, Any] = dict(payload.get("devto_draft") or {})
    reel_script: str = str(payload.get("reel_script") or "").strip()

    checks: List[Dict[str, Any]] = []
    platform_scores: Dict[str, int] = {}

    def add_check(platform: str, label: str, passed: bool, severity: str, detail: str) -> None:
        checks.append({
            "platform": platform,
            "label": label,
            "passed": passed,
            "severity": severity if not passed else "ok",
            "detail": detail,
        })

    # 1. X Thread diagnostics
    x_pts = 0
    if x_thread:
        in_budget = all(len(t) <= 280 for t in x_thread)
        over_tweets = [i + 1 for i, t in enumerate(x_thread) if len(t) > 280]
        add_check(
            "x",
            "280-char tweet budget",
            in_budget,
            "error",
            "All tweets within 280 chars." if in_budget else f"Tweet(s) {over_tweets} exceed 280 chars.",
        )
        x_pts += 35 if in_budget else 10

        good_len = 3 <= len(x_thread) <= 8
        add_check(
            "x",
            "Optimal thread length (3–8 tweets)",
            good_len,
            "warn",
            f"{len(x_thread)} tweets in thread." if good_len else f"{len(x_thread)} tweets (aim for 3–8).",
        )
        x_pts += 25 if good_len else 12

        hook_punchy = len(x_thread[0]) <= 230
        add_check(
            "x",
            "Punchy Tweet #1 hook",
            hook_punchy,
            "warn",
            f"Opening tweet is {len(x_thread[0])} chars." if hook_punchy else "Trim Tweet #1 under 230 chars for higher scroll-stop.",
        )
        x_pts += 20 if hook_punchy else 10

        last_tweet = x_thread[-1].lower()
        has_cta = any(k in last_tweet for k in ("?", "try", "check", "star", "link", "comment", "reply", "repo", "demo", "follow"))
        add_check(
            "x",
            "Closing CTA / engagement prompt",
            has_cta,
            "warn",
            "Final tweet includes a clear call-to-action." if has_cta else "Add a question or link CTA to the last tweet.",
        )
        x_pts += 20 if has_cta else 5
    else:
        add_check("x", "X Thread present", False, "error", "No X thread generated yet.")
    platform_scores["x"] = min(100, x_pts)

    # 2. LinkedIn diagnostics
    li_pts = 0
    if linkedin_post:
        li_ok_len = 180 <= len(linkedin_post) <= 3000
        add_check(
            "linkedin",
            "LinkedIn character budget (180–3000)",
            li_ok_len,
            "error" if len(linkedin_post) > 3000 else "warn",
            f"{len(linkedin_post)} / 3000 chars.",
        )
        li_pts += 35 if li_ok_len else 12

        fold = linkedin_post[:210]
        fold_has_break = "\n" in fold or len(fold) >= 120
        add_check(
            "linkedin",
            "Pre-fold hook (first 210 chars)",
            fold_has_break,
            "warn",
            "Strong opening visible before 'See more' fold." if fold_has_break else "Add a crisp line break in the first 210 chars.",
        )
        li_pts += 35 if fold_has_break else 15

        has_spacing = linkedin_post.count("\n") >= 3
        add_check(
            "linkedin",
            "Mobile-scannable spacing",
            has_spacing,
            "warn",
            f"{linkedin_post.count(chr(10))} line breaks for mobile readability." if has_spacing else "Break dense paragraphs into shorter lines.",
        )
        li_pts += 30 if has_spacing else 10
    else:
        add_check("linkedin", "LinkedIn post present", False, "error", "No LinkedIn post generated yet.")
    platform_scores["linkedin"] = min(100, li_pts)

    # 3. IG Carousel diagnostics
    ig_pts = 0
    if carousel_slides:
        slide_count_ok = 4 <= len(carousel_slides) <= 10
        add_check(
            "instagram",
            "Carousel slide count (4–10 slides)",
            slide_count_ok,
            "warn",
            f"{len(carousel_slides)} slides ready.",
        )
        ig_pts += 45 if slide_count_ok else 20

        word_counts = [
            len((str(s.get("headline", "")) + " " + str(s.get("body", ""))).split())
            for s in carousel_slides
        ]
        dense_slides = [i + 1 for i, wc in enumerate(word_counts) if wc > 42]
        density_ok = len(dense_slides) == 0
        add_check(
            "instagram",
            "Slide copy density (≤ 42 words/slide)",
            density_ok,
            "warn",
            "All slides are crisp and visual-ready." if density_ok else f"Slide(s) {dense_slides} are word-heavy (>42 words).",
        )
        ig_pts += 55 if density_ok else 25
    else:
        add_check("instagram", "IG Carousel present", False, "error", "No carousel slides generated yet.")
    platform_scores["instagram"] = min(100, ig_pts)

    # 4. DEV.to Article diagnostics
    dev_pts = 0
    dev_title = str(devto_draft.get("title") or "").strip()
    dev_md = str(devto_draft.get("markdown") or "").strip()
    if dev_md:
        has_headings = "##" in dev_md or "#" in dev_md
        add_check(
            "devto",
            "Markdown section structure",
            has_headings,
            "warn",
            "Structured with Markdown headings." if has_headings else "Add ## headings for DEV.to scannability.",
        )
        dev_pts += 35 if has_headings else 15

        has_code = "```" in dev_md
        add_check(
            "devto",
            "Technical code/architecture snippet",
            has_code,
            "warn",
            "Includes fenced code or architecture block." if has_code else "Consider adding a ``` code block or snippet.",
        )
        dev_pts += 35 if has_code else 15

        title_ok = 12 <= len(dev_title) <= 95
        add_check(
            "devto",
            "SEO headline length (12–95 chars)",
            title_ok,
            "warn",
            f"Title is {len(dev_title)} chars." if title_ok else "Tune DEV.to title between 12 and 95 chars.",
        )
        dev_pts += 30 if title_ok else 10
    else:
        add_check("devto", "DEV.to article present", False, "error", "No DEV.to markdown draft generated yet.")
    platform_scores["devto"] = min(100, dev_pts)

    # 5. Reel Script diagnostics
    reel_pts = 0
    if reel_script:
        words = len(reel_script.split())
        est_sec = round(words / 2.3)
        pacing_ok = 15 <= est_sec <= 65
        add_check(
            "reel",
            "Spoken reel pacing (15s–65s)",
            pacing_ok,
            "warn",
            f"~{est_sec}s estimated voiceover ({words} words).",
        )
        reel_pts = 100 if pacing_ok else 60
    else:
        add_check("reel", "Reel script present", False, "warn", "No reel voiceover script generated yet.")
    platform_scores["reel"] = min(100, reel_pts)

    overall = round(sum(platform_scores.values()) / max(len(platform_scores), 1))
    grade = "A+" if overall >= 92 else "A" if overall >= 82 else "B" if overall >= 68 else "C"
    passed_count = sum(1 for c in checks if c["passed"])

    return {
        "score": overall,
        "grade": grade,
        "passed": passed_count,
        "total_checks": len(checks),
        "platform_scores": platform_scores,
        "checks": checks,
        "summary": f"{passed_count}/{len(checks)} pre-flight checks passed · Publish Readiness {overall}/100 ({grade})",
    }


@app.post("/api/lint-campaign")
def api_lint_campaign(req: LintCampaignRequest) -> Dict[str, Any]:
    payload = req.model_dump()
    if req.campaign_id and not (
        req.x_thread or req.linkedin_post or req.carousel_slides or req.devto_draft or req.reel_script
    ):
        camp = db.get_campaign(req.campaign_id)
        if not camp:
            raise HTTPException(status_code=404, detail="Campaign not found.")
        payload = camp
    return _lint_campaign_assets(payload)


@app.post("/api/hook-tournament")
def api_hook_tournament(req: HookTournamentRequest) -> Dict[str, Any]:
    t0 = time.perf_counter()
    client = _get_client()

    candidates = [h.strip() for h in req.hooks if h and len(h.strip()) >= 5]
    generated_angles: List[Dict[str, str]] = []

    if len(candidates) < 2 and req.auto_generate:
        source_text = req.build_log.strip()
        if not source_text and req.campaign_id:
            camp = db.get_campaign(req.campaign_id)
            if camp:
                source_text = camp.get("build_log", "")
        if not source_text:
            raise HTTPException(
                status_code=400,
                detail="Provide at least 2 hooks or a build_log to auto-generate tournament contenders.",
            )
        gen_res = _call_chat_with_fallback(
            client=client,
            requested_model=FALLBACK_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Generate 4 distinct, high-contrast social opening hooks for a hackathon build log. "
                        "Return strictly JSON: "
                        '{"hooks": [{"angle": "Contrarian|Metric-Driven|Story|Curiosity", "hook": "..."}]}. '
                        "Keep each hook under 200 characters, punchy, and authentic."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Platform: {req.platform}\nBuild log:\n{source_text[:3000]}",
                },
            ],
            temperature=0.7,
            max_tokens=500,
            expect_json=True,
        )
        parsed = _extract_json_object(gen_res["raw"])
        for item in parsed.get("hooks") or []:
            if isinstance(item, dict) and item.get("hook"):
                h_txt = str(item["hook"]).strip()
                if len(h_txt) >= 5:
                    candidates.append(h_txt)
                    generated_angles.append({
                        "angle": str(item.get("angle") or "Angle"),
                        "hook": h_txt,
                    })

    # Deduplicate while preserving order, cap at 5 contenders
    seen = set()
    unique_hooks: List[str] = []
    for h in candidates:
        key = h.lower()
        if key not in seen:
            seen.add(key)
            unique_hooks.append(h)
        if len(unique_hooks) >= 5:
            break

    if not unique_hooks:
        raise HTTPException(status_code=400, detail="No valid candidate hooks to score.")

    def _score_one(hook_text: str) -> Dict[str, Any]:
        return score_hook(
            ScoreHookRequest(
                hook=hook_text,
                platform=req.platform,
                campaign_id=req.campaign_id,
                save=req.save,
            )
        )

    with ThreadPoolExecutor(max_workers=min(4, len(unique_hooks))) as pool:
        scored_results = list(pool.map(_score_one, unique_hooks))

    angle_lookup = {g["hook"]: g["angle"] for g in generated_angles}
    for r in scored_results:
        r["angle"] = angle_lookup.get(r["hook"], "Custom")

    ranked = sorted(
        scored_results,
        key=lambda x: (x.get("stop_scroll_prob", 0.0), x.get("virality_tier_score", 0.0)),
        reverse=True,
    )
    for idx, item in enumerate(ranked, start=1):
        item["rank"] = idx

    return {
        "winner": ranked[0],
        "ranked_hooks": ranked,
        "total_scored": len(ranked),
        "latency_ms": round((time.perf_counter() - t0) * 1000),
    }


@app.post("/api/calendar/auto-schedule")
def api_calendar_auto_schedule(req: AutoScheduleRequest) -> Dict[str, Any]:
    camp = db.get_campaign(req.campaign_id)
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    base_dt = datetime.now(timezone.utc)
    if req.start_date:
        try:
            base_dt = datetime.strptime(req.start_date[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            pass

    existing = {
        (item.get("campaign_id"), item.get("platform"))
        for item in db.list_calendar()
        if item.get("campaign_id") == req.campaign_id
    }

    cadence = [
        ("x", 0, "09:30", f"{camp['title']} — X Thread Launch", "Auto-scheduled Day 0 launch thread"),
        ("devto", 0, "18:30", f"{camp['title']} — DEV.to Build Log", "Auto-scheduled Day 0 engineering writeup"),
        ("linkedin", 1, "10:00", f"{camp['title']} — LinkedIn Deep Dive", "Auto-scheduled Day +1 founder post"),
        ("instagram", 2, "19:00", f"{camp['title']} — IG Carousel & Reel", "Auto-scheduled Day +2 visual reel"),
    ]

    created: List[Dict[str, Any]] = []
    skipped: List[str] = []
    for platform, day_offset, time_slot, title, note in cadence:
        if (req.campaign_id, platform) in existing:
            skipped.append(platform)
            continue
        pub_date = (base_dt + timedelta(days=day_offset)).strftime("%Y-%m-%d")
        item = db.create_calendar_item({
            "campaign_id": req.campaign_id,
            "platform": platform,
            "title": title[:160],
            "publish_date": pub_date,
            "status": "scheduled",
            "notes": f"{time_slot} · {note}",
        })
        created.append(item)

    return {
        "campaign_id": req.campaign_id,
        "scheduled_items": created,
        "skipped_platforms": skipped,
        "total_created": len(created),
    }


@app.get("/api/content-studio/voices")
def api_list_cloned_voices() -> Dict[str, Any]:
    client = _get_client()
    try:
        resp = client.voice_cloning.list_voices()
        voices = getattr(resp, "voices", None) or getattr(resp, "data", None) or []
        if not isinstance(voices, list):
            voices = list(voices) if voices else []
        serialized = [
            v.model_dump() if hasattr(v, "model_dump") else (dict(v) if isinstance(v, dict) else {"id": str(v)})
            for v in voices
        ]
        return {"voices": serialized, "count": len(serialized)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Voice Cloning list failed: {_short_err(exc)}")


@app.post("/api/content-studio/voices")
async def api_create_cloned_voice(
    name: str = Form(...),
    audio: UploadFile = File(...),
) -> Dict[str, Any]:
    client = _get_client()
    raw_bytes = await audio.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Audio sample file is empty.")
    try:
        bio = io.BytesIO(raw_bytes)
        bio.name = audio.filename or "creator-sample.wav"
        resp = client.voice_cloning.create_voice(name=name.strip(), file=bio)
        data = resp.model_dump() if hasattr(resp, "model_dump") else {"result": str(resp)}
        return {"voice": data}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Voice Cloning create failed: {_short_err(exc)}")


@app.post("/api/content-studio/voices/convert")
def api_convert_cloned_voice(req: VoiceCloneSynthesizeRequest) -> Dict[str, Any]:
    client = _get_client()
    try:
        resp = client.voice_cloning.convert(
            voice_id=req.voice_id,
            text=req.text.strip(),
            target_language_code=req.target_language_code,
        )
        audios = getattr(resp, "audios", None) or []
        audio_b64 = audios[0] if audios else getattr(resp, "audio", "")
        if not audio_b64:
            raise HTTPException(status_code=502, detail="Voice clone conversion returned empty audio.")
        return {
            "voice_id": req.voice_id,
            "target_language_code": req.target_language_code,
            "audio_base64": audio_b64,
            "mime_type": "audio/wav",
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Voice Cloning convert failed: {_short_err(exc)}")


@app.post("/api/content-studio/dubbing/create")
async def api_create_dubbing_job(
    target_language: str = Form("hi-IN"),
    video: UploadFile = File(...),
) -> Dict[str, Any]:
    client = _get_client()
    raw_bytes = await video.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Video/audio file is empty.")
    try:
        bio = io.BytesIO(raw_bytes)
        bio.name = video.filename or "demo.mp4"
        job = client.dubbing.create(target_language=target_language, file=bio)
        data = job.model_dump() if hasattr(job, "model_dump") else {"job": str(job)}
        return {"dubbing_job": data}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Dubbing create failed: {_short_err(exc)}")


@app.get("/api/content-studio/dubbing/{job_id}")
def api_dubbing_job_status(job_id: str) -> Dict[str, Any]:
    client = _get_client()
    try:
        status = client.dubbing.get_live_status(job_id=job_id)
        data = status.model_dump() if hasattr(status, "model_dump") else {"status": str(status)}
        return {"job_id": job_id, "status": data}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Dubbing status failed: {_short_err(exc)}")


@app.get("/api/export/carousel-deck/{campaign_id}")
def export_carousel_deck(campaign_id: str) -> PlainTextResponse:
    camp = db.get_campaign(campaign_id)
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    slides = camp.get("carousel_slides") or []
    title_esc = html.escape(camp.get("title") or "KathaCast Carousel")
    slug = re.sub(r"[^a-z0-9]+", "-", (camp.get("title") or "carousel").lower()).strip("-") or "kathacast-carousel"

    cards_html = []
    total = max(len(slides), 1)
    for idx, slide in enumerate(slides, start=1):
        hl = html.escape(str(slide.get("headline") or f"Slide {idx}"))
        bd = html.escape(str(slide.get("body") or ""))
        cards_html.append(
            f'<section class="slide">'
            f'<div class="slide-top"><span class="badge">SLIDE {idx:02d} / {total:02d}</span>'
            f'<span class="brand">KathaCast Lab</span></div>'
            f'<div class="slide-mid"><h2>{hl}</h2><p>{bd}</p></div>'
            f'<div class="slide-foot"><span>{title_esc}</span><span>@builder</span></div>'
            f'</section>'
        )

    deck_html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>{title_esc} — IG Carousel Deck</title>
<style>
  @page {{ size: 1080px 1350px; margin: 0; }}
  body {{ margin: 0; padding: 32px; background: #0f172a; font-family: system-ui, -apple-system, sans-serif; color: #f8fafc; display: flex; flex-wrap: wrap; gap: 28px; justify-content: center; }}
  .slide {{ width: 540px; height: 675px; background: linear-gradient(145deg, #111827 0%, #1e1b4b 100%); border: 1px solid rgba(99,102,241,.35); border-radius: 24px; padding: 44px; box-sizing: border-box; display: flex; flex-direction: column; justify-content: space-between; page-break-after: always; }}
  .slide-top {{ display: flex; justify-content: space-between; align-items: center; font-size: 13px; letter-spacing: .08em; text-transform: uppercase; color: #a5b4fc; font-weight: 700; }}
  .badge {{ background: rgba(99,102,241,.2); padding: 6px 12px; border-radius: 999px; border: 1px solid rgba(99,102,241,.4); }}
  .slide-mid h2 {{ font-size: 36px; line-height: 1.18; margin: 0 0 20px; color: #ffffff; }}
  .slide-mid p {{ font-size: 20px; line-height: 1.5; margin: 0; color: #cbd5e1; }}
  .slide-foot {{ display: flex; justify-content: space-between; font-size: 13px; color: #94a3b8; border-top: 1px solid rgba(255,255,255,.1); padding-top: 16px; }}
  @media print {{ body {{ padding: 0; background: #111827; }} .slide {{ width: 100vw; height: 100vh; border-radius: 0; border: none; }} }}
</style>
</head>
<body>
{"".join(cards_html)}
</body>
</html>"""

    return PlainTextResponse(
        content=deck_html,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{slug}-carousel-deck.html"'},
    )


# ---------------------------------------------------------------------------
# Static files & Root routes (support both /asset and /static/asset)
# ---------------------------------------------------------------------------

from invention import router as invention_router
app.include_router(invention_router)

if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/styles.css")
def serve_styles() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "styles.css"), media_type="text/css")


@app.get("/app.js")
def serve_app_js() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "app.js"), media_type="application/javascript")


@app.get("/studio.js")
def serve_studio_js() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "studio.js"), media_type="application/javascript")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8007, reload=False)
