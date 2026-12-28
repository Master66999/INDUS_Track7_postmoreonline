"""Track 07 Signature Invention: Attention-Decay Hook Seismograph & Drop-Off Patcher."""

from __future__ import annotations

import os
import re
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sarvamai import SarvamAI

router = APIRouter(prefix="/api/invention", tags=["invention"])


class SeismographRequest(BaseModel):
    draft: str = Field(..., min_length=10, max_length=6000)


CURIOSITY_WORDS = {"why", "how", "secret", "mistake", "nobody", "actually", "stopped", "built", "learned", "replaced", "truth", "never", "instead", "twist"}


def _score_sentence(s: str, idx: int) -> dict[str, Any]:
    words = s.split()
    wc = len(words)
    lower = s.lower()
    has_num = bool(re.search(r"\d", s))
    has_q = "?" in s
    curiosity = sum(1 for w in re.findall(r"[a-z]+", lower) if w in CURIOSITY_WORDS)
    length_penalty = 18 if wc > 28 else 8 if wc > 20 else 0
    base = 76 if idx == 0 else 66
    energy = max(18, min(99, base + (14 if has_num else 0) + (10 if has_q else 0) + min(18, curiosity * 8) - length_penalty))
    reasons = []
    if has_num: reasons.append("concrete metric")
    if curiosity: reasons.append("curiosity trigger")
    if has_q: reasons.append("open loop")
    if wc > 24: reasons.append("long — risk of scroll-off")
    if not reasons: reasons.append("add metric or contrast")
    return {"index": idx + 1, "sentence": s[:140], "words": wc, "retention_pct": energy, "signals": reasons}


@router.post("/seismograph")
def seismograph(payload: SeismographRequest) -> dict[str, Any]:
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", payload.draft.strip()) if len(s.strip()) >= 6][:14]
    points = [_score_sentence(s, i) for i, s in enumerate(sents)]
    weakest = min(points, key=lambda x: x["retention_pct"]) if points else None
    avg = round(sum(p["retention_pct"] for p in points) / max(1, len(points)))
    return {
        "invention": "Attention-Decay Hook Seismograph",
        "avg_retention_pct": avg,
        "points": points,
        "dropoff_line": weakest,
    }


@router.post("/patch-dropoff")
def patch_dropoff(payload: SeismographRequest) -> dict[str, Any]:
    sig = seismograph(payload)
    weak = sig["dropoff_line"]
    key = os.environ.get("SARVAM_API_KEY", "").strip()
    if not key or not weak:
        return {**sig, "patches": []}
    try:
        client = SarvamAI(api_subscription_key=key)
        resp = client.chat.completions(
            model="sarvam-105b-conversations",
            messages=[
                {"role": "system", "content": "You are a viral technical editor. Rewrite the weak drop-off sentence into 3 punchy alternatives (1: Contrarian, 2: Metric-Driven, 3: Story Cliffhanger). Return 3 numbered lines only."},
                {"role": "user", "content": f"Weak drop-off line: {weak['sentence']}\nFull draft context:\n{payload.draft[:1200]}"},
            ],
            temperature=0.7,
            max_tokens=300,
        )
        raw = re.sub(r"<think>[\s\S]*?</think>", "", str(resp.choices[0].message.content or ""), flags=re.I).strip()
        patches = [ln.strip() for ln in raw.splitlines() if ln.strip()][:3]
        return {**sig, "patches": patches}
    except Exception as exc:
        return {**sig, "patches": [], "error": str(exc)[:140]}
