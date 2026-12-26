"""SQLite WAL persistence layer + FTS5 search + Audio Cache for KathaCast Lab v2."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

DB_PATH = Path(__file__).resolve().parent / "kathacast.db"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def audio_cache_key(language_code: str, speaker: str, text: str) -> str:
    payload = f"{language_code.strip()}|{speaker.strip().lower()}|{text.strip()}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(str(DB_PATH), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS brand_voice (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                style_rules TEXT NOT NULL DEFAULT '',
                example_post TEXT NOT NULL DEFAULT '',
                forbidden_words TEXT NOT NULL DEFAULT '',
                cta_style TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS campaigns (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                build_log TEXT NOT NULL DEFAULT '',
                tone TEXT NOT NULL DEFAULT 'build-in-public',
                audience TEXT NOT NULL DEFAULT 'builders, AI engineers & indie hackers',
                model_used TEXT NOT NULL DEFAULT 'sarvam-105b-conversations',
                brand_voice_id TEXT,
                target_language TEXT NOT NULL DEFAULT 'en-IN',
                x_thread_json TEXT NOT NULL DEFAULT '[]',
                linkedin_post TEXT NOT NULL DEFAULT '',
                carousel_slides_json TEXT NOT NULL DEFAULT '[]',
                devto_draft_json TEXT NOT NULL DEFAULT '{}',
                reel_script TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'scheduled', 'published')),
                scheduled_date TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (brand_voice_id) REFERENCES brand_voice(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS hooks_lab (
                id TEXT PRIMARY KEY,
                campaign_id TEXT,
                hook_text TEXT NOT NULL,
                platform TEXT NOT NULL DEFAULT 'x',
                stop_scroll_prob REAL NOT NULL DEFAULT 0.0,
                best_platform TEXT NOT NULL DEFAULT 'x',
                virality_tier TEXT NOT NULL DEFAULT 'Niche Interest',
                virality_score REAL NOT NULL DEFAULT 1.5,
                rewrite_text TEXT NOT NULL DEFAULT '',
                rewrite_rationale TEXT NOT NULL DEFAULT '',
                scorer_model TEXT NOT NULL DEFAULT 'sarvam-prism',
                raw_prism_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS content_calendar (
                id TEXT PRIMARY KEY,
                campaign_id TEXT,
                platform TEXT NOT NULL DEFAULT 'x',
                title TEXT NOT NULL,
                publish_date TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'scheduled', 'published')),
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS voiceovers (
                id TEXT PRIMARY KEY,
                campaign_id TEXT,
                script_text TEXT NOT NULL,
                translated_text TEXT NOT NULL DEFAULT '',
                language_code TEXT NOT NULL DEFAULT 'en-IN',
                speaker TEXT NOT NULL DEFAULT 'shubh',
                pace REAL NOT NULL DEFAULT 1.05,
                translation_model TEXT DEFAULT '',
                tts_model TEXT NOT NULL DEFAULT 'bulbul:v3',
                cache_key TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS audio_cache (
                id TEXT PRIMARY KEY,
                cache_key TEXT UNIQUE NOT NULL,
                language_code TEXT NOT NULL,
                speaker TEXT NOT NULL,
                audio_base64 TEXT NOT NULL,
                mime_type TEXT NOT NULL DEFAULT 'audio/mpeg',
                codec TEXT NOT NULL DEFAULT 'mp3',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS duel_runs (
                id TEXT PRIMARY KEY,
                prompt TEXT NOT NULL,
                platform TEXT NOT NULL DEFAULT 'x',
                tone TEXT NOT NULL DEFAULT 'build-in-public',
                model_a TEXT NOT NULL,
                model_b TEXT NOT NULL,
                output_a TEXT NOT NULL,
                output_b TEXT NOT NULL,
                latency_a_ms INTEGER NOT NULL DEFAULT 0,
                latency_b_ms INTEGER NOT NULL DEFAULT 0,
                winner TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_campaigns_status ON campaigns(status);
            CREATE INDEX IF NOT EXISTS idx_campaigns_created ON campaigns(created_at);
            CREATE INDEX IF NOT EXISTS idx_hooks_score ON hooks_lab(stop_scroll_prob DESC);
            CREATE INDEX IF NOT EXISTS idx_calendar_date ON content_calendar(publish_date);
            CREATE INDEX IF NOT EXISTS idx_voiceovers_campaign ON voiceovers(campaign_id);
            """
        )

        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS creator_fts USING fts5(
                entity_type,
                entity_id UNINDEXED,
                campaign_id UNINDEXED,
                title,
                content,
                meta
            );
            """
        )

        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('default_model', 'sarvam-105b-conversations')")
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('default_language', 'hi-IN')")
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme', 'gallery')")
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('weekly_goal_posts', '5')")

        if conn.execute("SELECT COUNT(*) FROM brand_voice").fetchone()[0] == 0:
            _seed_brand_voices(conn)
        if conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 0:
            _seed_demo_workspace(conn)


# ---------------------------------------------------------------------------
# FTS5 helpers
# ---------------------------------------------------------------------------

def _index_fts(
    conn: sqlite3.Connection,
    entity_type: str,
    entity_id: str,
    campaign_id: str,
    title: str,
    content: str,
    meta: str = "",
) -> None:
    conn.execute("DELETE FROM creator_fts WHERE entity_id = ?", (entity_id,))
    conn.execute(
        """
        INSERT INTO creator_fts (entity_type, entity_id, campaign_id, title, content, meta)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (entity_type, entity_id, campaign_id, title, content, meta),
    )


def _delete_fts(conn: sqlite3.Connection, entity_id: str) -> None:
    conn.execute("DELETE FROM creator_fts WHERE entity_id = ?", (entity_id,))


def _safe_fts_query(raw: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9\u0900-\u0D7F]+", raw or "")
    if not tokens:
        return ""
    return " ".join(f'"{t}"*' for t in tokens[:8])


def search_creator(query: str, limit: int = 20) -> List[Dict[str, Any]]:
    q = _safe_fts_query(query)
    if not q:
        return []
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT entity_type, entity_id, campaign_id, title,
                   snippet(creator_fts, 4, '<mark>', '</mark>', '…', 22) AS snippet,
                   meta, rank
            FROM creator_fts
            WHERE creator_fts MATCH ?
            ORDER BY rank
            LIMIT ?
            """,
            (q, max(1, min(limit, 40))),
        ).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------

def _row_to_campaign(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    try:
        x_thread = json.loads(d.get("x_thread_json") or "[]")
    except json.JSONDecodeError:
        x_thread = []
    try:
        carousel_slides = json.loads(d.get("carousel_slides_json") or "[]")
    except json.JSONDecodeError:
        carousel_slides = []
    try:
        devto_draft = json.loads(d.get("devto_draft_json") or "{}")
    except json.JSONDecodeError:
        devto_draft = {}
    return {
        "id": d["id"],
        "title": d["title"],
        "build_log": d["build_log"],
        "tone": d["tone"],
        "audience": d["audience"],
        "model_used": d["model_used"],
        "brand_voice_id": d.get("brand_voice_id"),
        "target_language": d.get("target_language") or "en-IN",
        "x_thread": x_thread if isinstance(x_thread, list) else [],
        "linkedin_post": d["linkedin_post"] or "",
        "carousel_slides": carousel_slides if isinstance(carousel_slides, list) else [],
        "devto_draft": devto_draft if isinstance(devto_draft, dict) else {"title": d["title"], "tags": [], "body_md": ""},
        "reel_script": d["reel_script"] or "",
        "status": d["status"],
        "scheduled_date": d.get("scheduled_date"),
        "created_at": d["created_at"],
        "updated_at": d["updated_at"],
    }


def _row_to_hook(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    try:
        raw_prism = json.loads(d.get("raw_prism_json") or "{}")
    except json.JSONDecodeError:
        raw_prism = {}
    d["raw_prism"] = raw_prism
    return d


# ---------------------------------------------------------------------------
# Seeding
# ---------------------------------------------------------------------------

def _seed_brand_voices(conn: sqlite3.Connection) -> None:
    now = utc_now_iso()
    voices = [
        {
            "id": "voice_indie_hacker",
            "name": "Sharp Indie Hacker",
            "style_rules": (
                "Short punchy lines. Lead with the exact tradeoff, bug, or metric. "
                "Prefer concrete nouns over adjectives. Sound like a builder DM'ing a friend at 2 AM."
            ),
            "example_post": (
                "We deleted 420 lines of prompt scaffolding and latency fell from 2.8s to 640ms.\n\n"
                "Turns out our best optimization was trusting the model less and SQLite more."
            ),
            "forbidden_words": "thrilled, excited to announce, game-changer, revolutionize, synergy, buckle up, delve",
            "cta_style": "Ask one crisp technical question builders actually want to debate in replies.",
        },
        {
            "id": "voice_tech_educator",
            "name": "Technical Educator",
            "style_rules": (
                "Clear cause-and-effect framing. Explain the mental model before the API call. "
                "Use crisp numbered takeaways and honest edge-case notes."
            ),
            "example_post": (
                "Before reaching for a vector database, run this 60-second check:\n\n"
                "1. How many docs do you actually have?\n"
                "2. Are users searching exact terms?\n"
                "3. Does SQLite FTS5 return in <5ms locally?\n\nStart simple. Scale when pain is real."
            ),
            "forbidden_words": "magic, effortlessly, 10x your life, secret hack, mind-blowing, paradigm shift",
            "cta_style": "Invite readers to bookmark the checklist or share their favorite simple primitive.",
        },
        {
            "id": "voice_warm_storyteller",
            "name": "Warm Storyteller",
            "style_rules": (
                "Open inside a vivid moment with real human texture. Show the small stumble before the win. "
                "Keep rhythm conversational and grounded—especially for Hinglish reels and founder posts."
            ),
            "example_post": (
                "Outside the venue at 11 PM, a chai vendor glanced at our prototype and smiled.\n\n"
                "'Bhai, yeh English mein mat bolo.'\n\n"
                "One sentence rewrote our entire roadmap for the night."
            ),
            "forbidden_words": "disrupt, crush it, hustle harder, leverage, unlock value, best-in-class",
            "cta_style": "End with a gentle reflection that makes listeners think of a moment from their own craft.",
        },
    ]
    for v in voices:
        conn.execute(
            """
            INSERT INTO brand_voice (id, name, style_rules, example_post, forbidden_words, cta_style, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (v["id"], v["name"], v["style_rules"], v["example_post"], v["forbidden_words"], v["cta_style"], now),
        )
        _index_fts(
            conn,
            "brand_voice",
            v["id"],
            "",
            v["name"],
            f"{v['style_rules']} {v['example_post']} Avoid: {v['forbidden_words']}",
            "brand_voice",
        )


def _seed_demo_workspace(conn: sqlite3.Connection) -> None:
    today = datetime.now().date()
    ts_old = (datetime.now(timezone.utc) - timedelta(days=12)).replace(microsecond=0).isoformat()
    ts_mid = (datetime.now(timezone.utc) - timedelta(days=6)).replace(microsecond=0).isoformat()
    ts_new = (datetime.now(timezone.utc) - timedelta(days=1)).replace(microsecond=0).isoformat()

    campaigns = [
        {
            "id": "camp_9_sarvam_apps",
            "title": "Day 1: Building 9 Sarvam Apps",
            "build_log": (
                "- Committed to shipping 9 local-first creator & productivity tools in one hackathon sprint\n"
                "- Standardized every track on FastAPI + stdlib SQLite WAL + zero-build vanilla JS\n"
                "- Wired Token Factory (chat.completions_v2) for live model swaps + Sarvam Prism for calibrated scoring\n"
                "- Cut TTS latency to near-zero with SHA-256 SQLite audio_cache for Bulbul v3\n"
                "- Biggest lesson: sharing one clean OS architecture let us ship features instead of boilerplate"
            ),
            "tone": "build-in-public",
            "audience": "builders, AI engineers & indie hackers",
            "model_used": "sarvam-105b-conversations",
            "brand_voice_id": "voice_indie_hacker",
            "target_language": "hi-IN",
            "status": "published",
            "scheduled_date": (today - timedelta(days=2)).isoformat(),
            "created_at": ts_old,
            "updated_at": ts_mid,
            "x_thread": [
                "We didn't build 1 hackathon app.\n\nWe shipped 9 focused Sarvam AI apps on one boring stack: FastAPI + SQLite WAL + zero-build HTML/JS.\n\nHere's the architecture shortcut that kept Day 1 sane:",
                "Most teams lose 6 hours configuring bundlers, ORMs, and vector infra before calling a single model.\n\nWe made one rule: every track runs in one command, stores everything in one local .db file, and stays readable in 20 minutes.",
                "Our Sarvam AI spine stayed consistent across tracks:\n• Token Factory (`chat.completions_v2`) to swap 6 models live\n• Sarvam Prism (`decisions.create`) for typed probabilities\n• Mayura + Bulbul v3 with SHA-256 audio caching\n• Saaras v4 for Hinglish voice capture",
                "The unexpected win?\n\nSHA-256 caching `lang|speaker|text` inside SQLite turned repeated reel playback from ~1.8s API calls into instant 4ms local replay — zero extra infra.",
                "If you're starting a weekend sprint, copy a boring template that lets you spend 80% of your energy on UX.\n\nWhich part of your hackathon stack slows you down most?"
            ],
            "linkedin_post": (
                "Day 1 of building 9 Sarvam AI apps taught us something counterintuitive:\n\n"
                "Speed doesn't come from clever abstractions. It comes from picking one boring, reliable spine and refusing to argue with it.\n\n"
                "Across every track we kept the exact same foundation:\n"
                "→ FastAPI backend with graceful fallbacks\n"
                "→ Stdlib SQLite in WAL mode with FTS5 instant search\n"
                "→ Token Factory for live multi-model switching\n"
                "→ Sarvam Prism for calibrated judgment calls instead of fragile regex\n"
                "→ Mayura + Bulbul v3 backed by a SHA-256 audio cache\n\n"
                "Because boilerplate vanished, we spent our real hours on craft: Neo-Editorial typography, instant ⌘K search, keyboard workflows, and voice-first Hinglish capture.\n\n"
                "If you were rebuilding your favorite side project in 48 hours, what layer would you delete first?"
            ),
            "carousel_slides": [
                {"heading": "9 Sarvam Apps. 1 Boring Stack.", "body": "How we avoided hackathon setup fatigue and shipped faster."},
                {"heading": "The 6-Hour Trap", "body": "Teams burn half a weekend configuring build pipelines, ORMs, and unused cloud queues."},
                {"heading": "Our Local-First Spine", "body": "FastAPI + SQLite WAL + FTS5 + vanilla JS. Opens instantly, zero Docker required."},
                {"heading": "Smart Caching Win", "body": "SHA-256 hashing `lang|speaker|text` made Bulbul v3 voice replay instantaneous."},
                {"heading": "Steal This Rule", "body": "Keep infra boring so 80% of your craft goes into UX and real Indian-language flows."}
            ],
            "devto_draft": {
                "title": "Day 1: The Boring Architecture Behind 9 Sarvam AI Hackathon Apps",
                "tags": ["hackathon", "sarvam", "sqlite", "buildinpublic"],
                "body_md": (
                    "## The Constraint\n\nWhen you want to ship 9 distinct AI tools—from a literary memory vault to a creator publishing OS—fancy setup becomes the enemy.\n\n"
                    "## The Shared Spine\n\n- **Persistence**: Local SQLite with `PRAGMA journal_mode=WAL`, foreign keys enforced, and FTS5 for instant cross-workspace search.\n"
                    "- **Multi-Model Generation**: `client.chat.completions_v2` via Sarvam Token Factory with an automatic fallback to `sarvam-105b-conversations`.\n"
                    "- **Calibrated Decisions**: `client.decisions.create(model=\"sarvam-prism\")` returning typed `noul`, `choice`, and `score` probabilities.\n"
                    "- **Cached Voice**: `bulbul:v3` audio stored as base64 in SQLite keyed by SHA-256 of `lang|speaker|text`.\n\n"
                    "## Why It Worked\n\nEvery app feels custom-crafted because we stopped reinventing plumbing and focused on domain UX."
                ),
            },
            "reel_script": (
                "We didn't build one hackathon app. We built nine on a single boring stack. FastAPI, SQLite in WAL mode, and zero bundler setup. "
                "That freed us up to wire Sarvam Token Factory for live model switching, Prism for calibrated hook scoring, and Bulbul v3 with an instant SHA-256 audio cache. "
                "Stop spending half your weekend on infrastructure nobody sees. Keep the spine simple and pour your time into the experience."
            ),
        },
        {
            "id": "camp_sqlite_fts5",
            "title": "Why SQLite FTS5 Beats Over-Engineered Vector DBs",
            "build_log": (
                "- Almost spun up a managed vector DB for searching 200 campaigns, hooks, and brand voice notes\n"
                "- Benchmarked stdlib SQLite FTS5 BM25 on the same corpus -> 1.4ms median query time\n"
                "- Zero API embedding cost, zero cold starts, works 100% offline in a single .db file\n"
                "- Exact keyword matches for API names like 'bulbul:v3' and 'saaras:v4' beat noisy cosine similarity\n"
                "- Rule of thumb: use FTS5 until you truly need cross-lingual semantic recall at scale"
            ),
            "tone": "technical",
            "audience": "backend engineers & AI app builders",
            "model_used": "deepseekv4.1-flash-1017",
            "brand_voice_id": "voice_tech_educator",
            "target_language": "en-IN",
            "status": "scheduled",
            "scheduled_date": (today + timedelta(days=1)).isoformat(),
            "created_at": ts_mid,
            "updated_at": ts_mid,
            "x_thread": [
                "Unpopular opinion for AI app builders:\n\nYour app with 200 notes does NOT need a managed vector database.\n\nSQLite FTS5 returned every match in 1.4ms — zero embeddings, zero billing, zero cold starts.",
                "We almost added an embedding pipeline to KathaCast Lab just to power ⌘K search across campaigns, hooks, and brand voice profiles.\n\nThen we tested exact queries like `bulbul:v3` and `saaras:v4`.",
                "Vector search blurred model IDs and returned polite near-misses.\n\nFTS5 with prefix tokenization (`\"bulbul\"*`) nailed exact symbols, returned highlighted `<mark>` snippets, and ran in-process inside `kathacast.db`.",
                "Bonus perk: zero extra deployment surface.\n• No API key rotation\n• No sync drift between primary DB and index\n• Atomic updates inside the same SQLite transaction",
                "When DO you need vectors? When users ask fuzzy conceptual questions across tens of thousands of docs or multiple languages.\n\nUntil then, FTS5 is undefeated. What's the simplest DB feature that saved your app?"
            ],
            "linkedin_post": (
                "Before adding a vector database to your next AI app, run this 3-question check:\n\n"
                "1. How many searchable items do users actually store? (Under 10,000?)\n"
                "2. Do they search exact model IDs, tags, quotes, or product names?\n"
                "3. Do you want zero sync drift between your main DB and search index?\n\n"
                "In KathaCast Lab v2, our ⌘K command palette indexes campaigns, Prism hooks, brand voice profiles, and reel scripts directly inside SQLite FTS5.\n\n"
                "The result: 1.4ms median latency, highlighted snippets, offline reliability, and atomic transaction safety—all from Python's standard library.\n\n"
                "Start with FTS5. Earn the complexity of embeddings when your recall metrics genuinely demand it."
            ),
            "carousel_slides": [
                {"heading": "Skip the Vector DB (For Now)", "body": "Why SQLite FTS5 crushed it for our ⌘K creator search."},
                {"heading": "The Exact-Match Problem", "body": "Fuzzy embeddings struggle on identifiers like `bulbul:v3` and `saaras:v4`."},
                {"heading": "Zero Sync Drift", "body": "One SQLite transaction updates your table AND your search index together."},
                {"heading": "Built-In Snippets", "body": "Native `snippet()` highlights exact matches in ~1.4ms with zero external calls."},
                {"heading": "When To Upgrade", "body": "Add vectors for large cross-lingual semantic recall—not out of habit."}
            ],
            "devto_draft": {
                "title": "Why We Chose SQLite FTS5 Over a Vector Database in Our Creator OS",
                "tags": ["sqlite", "architecture", "ai", "python"],
                "body_md": (
                    "## The Temptation\n\nEvery AI app template defaults to spinning up an external vector store before writing a single feature.\n\n"
                    "## What We Actually Needed\n\nInstant `⌘K` search across build-log campaigns, scored hooks, brand voices, and reel scripts—with highlighted snippets and exact identifier matching.\n\n"
                    "## The FTS5 Implementation\n\nUsing Python's stdlib `sqlite3`, we created a virtual table `creator_fts` indexing campaigns, hooks, brand voices, and scripts. Every write updates the index atomically inside the same WAL transaction.\n\n"
                    "## Tradeoffs\n\nFTS5 wins on latency, cost, and precision for exact keywords. Once a workspace crosses tens of thousands of fuzzy multilingual notes, hybrid RRF with embeddings becomes worth the operational weight."
                ),
            },
            "reel_script": (
                "Before you spin up a vector database for your next AI project, try SQLite FTS5 first. "
                "When we built command-K search inside KathaCast Lab, we tested exact queries like bulbul v3 and saaras v4. "
                "FTS5 beat embeddings on precision, cost literally zero dollars, and answered inside the same database file in under two milliseconds. "
                "Save vector complexity for the day you genuinely outgrow simple search."
            ),
        },
        {
            "id": "camp_hinglish_ux",
            "title": "Voice-First Hinglish UX Lessons",
            "build_log": (
                "- Tested spoken build-log capture with builders thinking out loud in mixed Hindi + English\n"
                "- Switching Saaras v4 to mode='codemix' preserved technical terms like 'FastAPI' and 'latency' cleanly\n"
                "- Pure translation mode stripped nuance and made creator hooks sound robotic\n"
                "- Pairing Mayura colloquial mode with Bulbul v3 at 1.05x pace sounded like a real Instagram reel\n"
                "- Builders recorded 3x faster than they typed rough bullets after midnight"
            ),
            "tone": "storyteller",
            "audience": "Indian tech creators, founders & voice-AI builders",
            "model_used": "sarvam-105b",
            "brand_voice_id": "voice_warm_storyteller",
            "target_language": "hi-IN",
            "status": "draft",
            "scheduled_date": (today + timedelta(days=3)).isoformat(),
            "created_at": ts_new,
            "updated_at": ts_new,
            "x_thread": [
                "At 1 AM, nobody types a great hackathon story.\n\nBut ask a builder to talk for 30 seconds in Hinglish? Gold.\n\nHere are 3 voice-first UX lessons from wiring Saaras v4 + Mayura + Bulbul v3:",
                "Lesson 1: Never force monolingual speech.\n\nReal Indian engineers say 'latency 600ms pe aa gayi' not formal textbook Hindi. `saaras:v4` with `mode=\"codemix\"` kept API names sharp while honoring natural flow.",
                "Lesson 2: Translation mode matters more than voice quality.\n\nFormal translation turned punchy hooks into press releases. Switching Mayura to `modern-colloquial` / `code-mixed` instantly brought personality back.",
                "Lesson 3: Tune pace slightly up (1.05×).\n\n1.0× sounds great for audiobooks. For Reels and Shorts, 1.05×–1.10× holds scroll attention without sounding rushed.",
                "Result: builders captured raw logs 3× faster by speaking straight into the composer.\n\nDo you think best while typing or talking through your build?"
            ],
            "linkedin_post": (
                "At 1 AM during a hackathon, a tired builder rarely writes a great post.\n\n"
                "Ask them to explain what broke for 30 seconds in natural Hinglish—and suddenly you have a hook people actually want to read.\n\n"
                "Building voice-to-log capture in KathaCast Lab taught us three small UX lessons that made all the difference:\n\n"
                "1. Use `mode=\"codemix\"` with Saaras v4 so technical words like FastAPI and SQLite stay intact alongside Hindi phrasing.\n"
                "2. Default Mayura Translate to colloquial or code-mixed mode—formal prose kills creator warmth.\n"
                "3. Bump Bulbul v3 playback pace to 1.05× for Reels so energy stays crisp.\n\n"
                "Voice isn't just an accessibility toggle for Indian creators. Often, it's the fastest path to sounding like yourself online."
            ),
            "carousel_slides": [
                {"heading": "Builders Think in Hinglish", "body": "3 UX lessons from shipping voice-first build-log capture."},
                {"heading": "Code-Mix Is Default", "body": "`saaras:v4` with `mode=\"codemix\"` preserves dev terms inside natural Hindi sentences."},
                {"heading": "Formal Kills Hooks", "body": "Mayura `modern-colloquial` keeps creator rhythm alive instead of robotic prose."},
                {"heading": "The 1.05× Rule", "body": "A tiny pace bump on Bulbul v3 transforms narration into crisp Reel energy."},
                {"heading": "Speak First, Edit Later", "body": "30 seconds of raw audio beats staring at a blank composer at midnight."}
            ],
            "devto_draft": {
                "title": "3 Voice-First Hinglish UX Lessons From Wiring Saaras v4, Mayura & Bulbul v3",
                "tags": ["voiceai", "hinglish", "sarvam", "ux"],
                "body_md": (
                    "## Why Voice-to-Log\n\nTyping coherent bullets after debugging until midnight creates friction. Speaking a 30-second update directly into the composer removes the blank-page wall.\n\n"
                    "## Three Small Choices That Mattered\n\n1. **Code-mix STT (`saaras:v4`, `mode=\"codemix\"`)**: Preserved identifiers like `FastAPI`, `FTS5`, and `latency` cleanly.\n"
                    "2. **Colloquial translation (`mayura:v1`)**: `modern-colloquial` kept punchy short-form energy.\n"
                    "3. **Reel pacing (`bulbul:v3`, `pace=1.05`)**: Felt closer to a real creator voiceover than default reading speed.\n\n"
                    "## Next Step\n\nThe studio surfaces `client.dubbing` and `client.voice_cloning` hooks for full demo-video localization."
                ),
            },
            "reel_script": (
                "Raat ke ek baje koi bhi builder perfect launch post nahi likhta. Par agar woh bas tees second natural Hinglish mein bol de ki aaj kya break hua aur kaise fix hua, "
                "wahi best story hoti hai. Saaras v4 codemix mode technical terms ko intact rakhta hai, Mayura colloquial tone save karta hai, "
                "aur Bulbul v3 ek point zero paanch speed par real creator jaisa sound karta hai."
            ),
        },
    ]

    for c in campaigns:
        conn.execute(
            """
            INSERT INTO campaigns (
                id, title, build_log, tone, audience, model_used, brand_voice_id,
                target_language, x_thread_json, linkedin_post, carousel_slides_json,
                devto_draft_json, reel_script, status, scheduled_date, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                c["id"],
                c["title"],
                c["build_log"],
                c["tone"],
                c["audience"],
                c["model_used"],
                c["brand_voice_id"],
                c["target_language"],
                json.dumps(c["x_thread"], ensure_ascii=False),
                c["linkedin_post"],
                json.dumps(c["carousel_slides"], ensure_ascii=False),
                json.dumps(c["devto_draft"], ensure_ascii=False),
                c["reel_script"],
                c["status"],
                c["scheduled_date"],
                c["created_at"],
                c["updated_at"],
            ),
        )
        _index_fts(
            conn,
            "campaign",
            c["id"],
            c["id"],
            c["title"],
            f"{c['build_log']} {c['linkedin_post']} {' '.join(c['x_thread'])} {c['devto_draft'].get('body_md', '')}",
            f"{c['tone']} {c['status']} {c['model_used']}",
        )
        _index_fts(
            conn,
            "script",
            f"scr_{c['id']}",
            c["id"],
            f"Reel Script — {c['title']}",
            c["reel_script"],
            c["target_language"],
        )

    # 5 scored hooks in hooks_lab
    hooks = [
        {
            "id": "hook_seed_1",
            "campaign_id": "camp_sqlite_fts5",
            "hook_text": "We ripped out our vector DB 4 hours before demo day — search got 12x faster and more accurate.",
            "platform": "x",
            "stop_scroll_prob": 0.89,
            "best_platform": "x",
            "virality_tier": "Breakout Viral",
            "virality_score": 2.68,
            "rewrite_text": "We deleted our vector DB 4 hours before judging. SQLite FTS5 answered every query in 1.4ms.",
            "rewrite_rationale": "Replaces vague '12x faster' claim with a verifiable 1.4ms concrete measurement.",
            "scorer_model": "sarvam-prism",
            "raw_prism": {
                "platform_probabilities": {"x": 0.56, "linkedin": 0.19, "instagram": 0.11, "devto": 0.14},
                "virality_probabilities": {"0": 0.03, "1": 0.12, "2": 0.34, "3": 0.51},
            },
            "days_ago": 9,
        },
        {
            "id": "hook_seed_2",
            "campaign_id": "camp_9_sarvam_apps",
            "hook_text": "Most hackathon teams lose 6 hours configuring tooling before calling a single AI API.",
            "platform": "linkedin",
            "stop_scroll_prob": 0.79,
            "best_platform": "linkedin",
            "virality_tier": "Strong Share",
            "virality_score": 2.24,
            "rewrite_text": "6 hours into a 24-hour hackathon, half the room is still configuring Docker. We shipped 9 apps on SQLite.",
            "rewrite_rationale": "Sharpens contrast with concrete time stakes and a memorable payoff.",
            "scorer_model": "sarvam-prism",
            "raw_prism": {
                "platform_probabilities": {"x": 0.28, "linkedin": 0.51, "instagram": 0.09, "devto": 0.12},
                "virality_probabilities": {"0": 0.06, "1": 0.19, "2": 0.49, "3": 0.26},
            },
            "days_ago": 7,
        },
        {
            "id": "hook_seed_3",
            "campaign_id": "camp_hinglish_ux",
            "hook_text": "At 1 AM nobody types a great launch post — but ask them to talk in Hinglish for 30 seconds.",
            "platform": "instagram",
            "stop_scroll_prob": 0.84,
            "best_platform": "instagram",
            "virality_tier": "Strong Share",
            "virality_score": 2.41,
            "rewrite_text": "Stop typing hackathon threads at 1 AM. Speak 30 seconds of raw Hinglish—Saaras v4 turns it into gold.",
            "rewrite_rationale": "Adds an immediate imperative verb and names the concrete primitive.",
            "scorer_model": "sarvam-prism",
            "raw_prism": {
                "platform_probabilities": {"x": 0.24, "linkedin": 0.20, "instagram": 0.47, "devto": 0.09},
                "virality_probabilities": {"0": 0.04, "1": 0.15, "2": 0.46, "3": 0.35},
            },
            "days_ago": 5,
        },
        {
            "id": "hook_seed_4",
            "campaign_id": "camp_9_sarvam_apps",
            "hook_text": "SHA-256 caching lang|speaker|text turned Bulbul v3 replays into 4ms local playback.",
            "platform": "devto",
            "stop_scroll_prob": 0.72,
            "best_platform": "devto",
            "virality_tier": "Strong Share",
            "virality_score": 2.02,
            "rewrite_text": "One 6-line SHA-256 cache turned 1.8s TTS calls into 4ms instant replay inside SQLite.",
            "rewrite_rationale": "Highlights the before/after latency delta so even non-TTS devs stop scrolling.",
            "scorer_model": "sarvam-prism",
            "raw_prism": {
                "platform_probabilities": {"x": 0.25, "linkedin": 0.14, "instagram": 0.08, "devto": 0.53},
                "virality_probabilities": {"0": 0.08, "1": 0.27, "2": 0.47, "3": 0.18},
            },
            "days_ago": 3,
        },
        {
            "id": "hook_seed_5",
            "campaign_id": "camp_hinglish_ux",
            "hook_text": "Thrilled to announce our new AI social media tool built with amazing models!",
            "platform": "x",
            "stop_scroll_prob": 0.21,
            "best_platform": "linkedin",
            "virality_tier": "Scroll-Past",
            "virality_score": 0.42,
            "rewrite_text": "We hated our AI launch draft so much we built a tool that bans 'thrilled to announce' and scores hooks instead.",
            "rewrite_rationale": "Kills generic corporate clichés and replaces them with relatable conflict.",
            "scorer_model": "sarvam-prism",
            "raw_prism": {
                "platform_probabilities": {"x": 0.19, "linkedin": 0.46, "instagram": 0.21, "devto": 0.14},
                "virality_probabilities": {"0": 0.66, "1": 0.25, "2": 0.07, "3": 0.02},
            },
            "days_ago": 1,
        },
    ]

    for h in hooks:
        created = (datetime.now(timezone.utc) - timedelta(days=h["days_ago"])).replace(microsecond=0).isoformat()
        conn.execute(
            """
            INSERT INTO hooks_lab (
                id, campaign_id, hook_text, platform, stop_scroll_prob, best_platform,
                virality_tier, virality_score, rewrite_text, rewrite_rationale,
                scorer_model, raw_prism_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                h["id"], h["campaign_id"], h["hook_text"], h["platform"], h["stop_scroll_prob"],
                h["best_platform"], h["virality_tier"], h["virality_score"], h["rewrite_text"],
                h["rewrite_rationale"], h["scorer_model"], json.dumps(h["raw_prism"]), created,
            ),
        )
        _index_fts(
            conn,
            "hook",
            h["id"],
            h["campaign_id"] or "",
            f"Hook ({round(h['stop_scroll_prob'] * 100)}% · {h['virality_tier']})",
            f"{h['hook_text']} Rewrite: {h['rewrite_text']}",
            h["platform"],
        )

    # 14-day content calendar entries
    cal_entries = [
        ("camp_9_sarvam_apps", "x", "Thread: 9 Sarvam Apps on 1 Stack", -5, "published", "Posted with architecture diagram"),
        ("camp_9_sarvam_apps", "linkedin", "Why boring infra wins sprints", -4, "published", "High saves from student founders"),
        ("camp_9_sarvam_apps", "devto", "Boring Architecture Behind 9 Apps", -3, "published", "Include Mermaid diagram"),
        ("camp_9_sarvam_apps", "instagram", "Carousel: 9 Apps, 1 Spine", -2, "published", "5-slide gradient deck"),
        ("camp_9_sarvam_apps", "reel", "Hindi Reel: Boring Stack Win", -1, "published", "Bulbul v3 · shubh @ 1.05x"),
        ("camp_sqlite_fts5", "x", "Hot take: Skip the Vector DB", 0, "scheduled", "Prime 7 PM IST slot"),
        ("camp_sqlite_fts5", "linkedin", "3-question FTS5 vs Vector check", 1, "scheduled", "Attach latency screenshot"),
        ("camp_sqlite_fts5", "devto", "SQLite FTS5 Over Vector DBs", 2, "scheduled", "Share snippet SQL query"),
        ("camp_sqlite_fts5", "instagram", "Carousel: 1.4ms Local Search", 3, "draft", "Polish slide 2 copy"),
        ("camp_sqlite_fts5", "reel", "Voiceover: FTS5 Explained in 30s", 4, "draft", "Generate Tamil & Hindi tracks"),
        ("camp_hinglish_ux", "x", "Thread: Voice-first Hinglish UX", 5, "scheduled", "Lead with 1 AM story"),
        ("camp_hinglish_ux", "reel", "Hinglish Reel: Saaras v4 Codemix", 6, "scheduled", "Test ritu vs shubh speaker"),
        ("camp_hinglish_ux", "linkedin", "Why code-mix beats formal prose", 7, "draft", "Add demo clip link"),
        ("camp_hinglish_ux", "instagram", "Carousel: 3 Hinglish UX Lessons", 8, "draft", "Cross-post to LinkedIn PDF"),
    ]
    for idx, (cid, plat, title, offset, status, notes) in enumerate(cal_entries):
        pdate = (today + timedelta(days=offset)).isoformat()
        created = (datetime.now(timezone.utc) - timedelta(days=max(0, 6 - idx // 2))).replace(microsecond=0).isoformat()
        conn.execute(
            """
            INSERT INTO content_calendar (id, campaign_id, platform, title, publish_date, status, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (f"cal_seed_{idx+1}", cid, plat, title, pdate, status, notes, created),
        )

    # Seed one sample A/B duel so the arena immediately shows history
    conn.execute(
        """
        INSERT INTO duel_runs (
            id, prompt, platform, tone, model_a, model_b, output_a, output_b,
            latency_a_ms, latency_b_ms, winner, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "duel_seed_1",
            "Write a punchy X opener about replacing a slow vector DB with SQLite FTS5 during a hackathon.",
            "x",
            "build-in-public",
            "sarvam-105b-conversations",
            "deepseekv4.1-flash-1017",
            "We tore out our managed vector DB 4 hours before demo day.\n\nSQLite FTS5 returned exact matches in 1.4ms—zero embeddings, zero cold starts.",
            "Hot take: your 200-note AI app doesn't need a vector DB.\n\nWe swapped to SQLite FTS5 and cut search latency to 1.4ms inside one file.",
            890,
            610,
            "model_a",
            ts_mid,
        ),
    )


# ---------------------------------------------------------------------------
# Brand Voices CRUD
# ---------------------------------------------------------------------------

def list_voice_profiles() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM brand_voice ORDER BY created_at ASC").fetchall()
        return [dict(r) for r in rows]


def get_voice_profile(profile_id: str) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM brand_voice WHERE id = ?", (profile_id,)).fetchone()
        return dict(row) if row else None


def create_voice_profile(payload: Dict[str, Any]) -> Dict[str, Any]:
    vid = new_id("voice")
    now = utc_now_iso()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO brand_voice (id, name, style_rules, example_post, forbidden_words, cta_style, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                vid,
                payload["name"].strip(),
                payload.get("style_rules", "").strip(),
                payload.get("example_post", "").strip(),
                payload.get("forbidden_words", "").strip(),
                payload.get("cta_style", "").strip(),
                now,
            ),
        )
        _index_fts(
            conn,
            "brand_voice",
            vid,
            "",
            payload["name"].strip(),
            f"{payload.get('style_rules', '')} {payload.get('example_post', '')} {payload.get('forbidden_words', '')}",
            "brand_voice",
        )
        row = conn.execute("SELECT * FROM brand_voice WHERE id = ?", (vid,)).fetchone()
        return dict(row)


def update_voice_profile(profile_id: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    allowed = ("name", "style_rules", "example_post", "forbidden_words", "cta_style")
    updates = {k: str(v).strip() for k, v in payload.items() if k in allowed and v is not None}
    if not updates:
        return get_voice_profile(profile_id)
    with get_conn() as conn:
        existing = conn.execute("SELECT * FROM brand_voice WHERE id = ?", (profile_id,)).fetchone()
        if not existing:
            return None
        sets = ", ".join(f"{k} = ?" for k in updates)
        conn.execute(f"UPDATE brand_voice SET {sets} WHERE id = ?", [*updates.values(), profile_id])
        row = conn.execute("SELECT * FROM brand_voice WHERE id = ?", (profile_id,)).fetchone()
        _index_fts(
            conn,
            "brand_voice",
            profile_id,
            "",
            row["name"],
            f"{row['style_rules']} {row['example_post']} {row['forbidden_words']}",
            "brand_voice",
        )
        return dict(row)


def delete_voice_profile(profile_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM brand_voice WHERE id = ?", (profile_id,))
        _delete_fts(conn, profile_id)
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Campaigns CRUD
# ---------------------------------------------------------------------------

def list_campaigns(status: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        if status and status in ("draft", "scheduled", "published"):
            rows = conn.execute(
                "SELECT * FROM campaigns WHERE status = ? ORDER BY updated_at DESC",
                (status,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM campaigns ORDER BY updated_at DESC").fetchall()
        return [_row_to_campaign(r) for r in rows]


def get_campaign(campaign_id: str) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
        return _row_to_campaign(row) if row else None


def create_campaign(data: Dict[str, Any]) -> Dict[str, Any]:
    cid = data.get("id") or new_id("camp")
    now = utc_now_iso()
    title = (data.get("title") or "").strip() or "Untitled Build Campaign"
    x_thread = data.get("x_thread") or []
    carousel = data.get("carousel_slides") or []
    devto = data.get("devto_draft") or {"title": title, "tags": [], "body_md": ""}
    status = data.get("status") if data.get("status") in ("draft", "scheduled", "published") else "draft"

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO campaigns (
                id, title, build_log, tone, audience, model_used, brand_voice_id,
                target_language, x_thread_json, linkedin_post, carousel_slides_json,
                devto_draft_json, reel_script, status, scheduled_date, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cid,
                title,
                data.get("build_log", ""),
                data.get("tone", "build-in-public"),
                data.get("audience", "builders, AI engineers & indie hackers"),
                data.get("model_used", "sarvam-105b-conversations"),
                data.get("brand_voice_id") or None,
                data.get("target_language", "en-IN"),
                json.dumps(x_thread, ensure_ascii=False),
                data.get("linkedin_post", ""),
                json.dumps(carousel, ensure_ascii=False),
                json.dumps(devto, ensure_ascii=False),
                data.get("reel_script", ""),
                status,
                data.get("scheduled_date") or None,
                now,
                now,
            ),
        )
        _index_fts(
            conn,
            "campaign",
            cid,
            cid,
            title,
            f"{data.get('build_log', '')} {data.get('linkedin_post', '')} {' '.join(x_thread)} {devto.get('body_md', '')}",
            f"{data.get('tone', '')} {status} {data.get('model_used', '')}",
        )
        if (data.get("reel_script") or "").strip():
            _index_fts(
                conn,
                "script",
                f"scr_{cid}",
                cid,
                f"Reel Script — {title}",
                data["reel_script"],
                data.get("target_language", "en-IN"),
            )
        row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (cid,)).fetchone()
        return _row_to_campaign(row)


def update_campaign(campaign_id: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    col_map = {
        "title": "title",
        "build_log": "build_log",
        "tone": "tone",
        "audience": "audience",
        "model_used": "model_used",
        "brand_voice_id": "brand_voice_id",
        "target_language": "target_language",
        "linkedin_post": "linkedin_post",
        "reel_script": "reel_script",
        "status": "status",
        "scheduled_date": "scheduled_date",
    }
    updates: Dict[str, Any] = {}
    for k, col in col_map.items():
        if k in data and data[k] is not None:
            if k == "status" and data[k] not in ("draft", "scheduled", "published"):
                continue
            updates[col] = data[k]
    if "x_thread" in data and data["x_thread"] is not None:
        updates["x_thread_json"] = json.dumps(data["x_thread"], ensure_ascii=False)
    if "carousel_slides" in data and data["carousel_slides"] is not None:
        updates["carousel_slides_json"] = json.dumps(data["carousel_slides"], ensure_ascii=False)
    if "devto_draft" in data and data["devto_draft"] is not None:
        updates["devto_draft_json"] = json.dumps(data["devto_draft"], ensure_ascii=False)

    with get_conn() as conn:
        existing = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
        if not existing:
            return None
        updates["updated_at"] = utc_now_iso()
        sets = ", ".join(f"{k} = ?" for k in updates)
        conn.execute(f"UPDATE campaigns SET {sets} WHERE id = ?", [*updates.values(), campaign_id])
        row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
        camp = _row_to_campaign(row)
        _index_fts(
            conn,
            "campaign",
            camp["id"],
            camp["id"],
            camp["title"],
            f"{camp['build_log']} {camp['linkedin_post']} {' '.join(camp['x_thread'])} {camp['devto_draft'].get('body_md', '')}",
            f"{camp['tone']} {camp['status']} {camp['model_used']}",
        )
        if camp["reel_script"].strip():
            _index_fts(
                conn,
                "script",
                f"scr_{camp['id']}",
                camp["id"],
                f"Reel Script — {camp['title']}",
                camp["reel_script"],
                camp["target_language"],
            )
        return camp


def delete_campaign(campaign_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM campaigns WHERE id = ?", (campaign_id,))
        _delete_fts(conn, campaign_id)
        _delete_fts(conn, f"scr_{campaign_id}")
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Hooks Lab CRUD
# ---------------------------------------------------------------------------

def save_hook_score(data: Dict[str, Any]) -> Dict[str, Any]:
    hid = new_id("hook")
    now = utc_now_iso()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO hooks_lab (
                id, campaign_id, hook_text, platform, stop_scroll_prob, best_platform,
                virality_tier, virality_score, rewrite_text, rewrite_rationale,
                scorer_model, raw_prism_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                hid,
                data.get("campaign_id") or None,
                data["hook_text"],
                data.get("platform", "x"),
                float(data.get("stop_scroll_prob", 0.0)),
                data.get("best_platform", "x"),
                data.get("virality_tier", "Niche Interest"),
                float(data.get("virality_score", 1.5)),
                data.get("rewrite_text", ""),
                data.get("rewrite_rationale", ""),
                data.get("scorer_model", "sarvam-prism"),
                json.dumps(data.get("raw_prism") or {}, ensure_ascii=False),
                now,
            ),
        )
        _index_fts(
            conn,
            "hook",
            hid,
            data.get("campaign_id") or "",
            f"Hook ({round(float(data.get('stop_scroll_prob', 0.0)) * 100)}% · {data.get('virality_tier', '')})",
            f"{data['hook_text']} Rewrite: {data.get('rewrite_text', '')}",
            data.get("platform", "x"),
        )
        row = conn.execute("SELECT * FROM hooks_lab WHERE id = ?", (hid,)).fetchone()
        return _row_to_hook(row)


def list_hooks(sort_by: str = "score") -> List[Dict[str, Any]]:
    order = "stop_scroll_prob DESC, created_at DESC" if sort_by == "score" else "created_at DESC"
    with get_conn() as conn:
        rows = conn.execute(f"SELECT * FROM hooks_lab ORDER BY {order} LIMIT 100").fetchall()
        return [_row_to_hook(r) for r in rows]


def delete_hook(hook_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM hooks_lab WHERE id = ?", (hook_id,))
        _delete_fts(conn, hook_id)
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Content Calendar CRUD
# ---------------------------------------------------------------------------

def list_calendar() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT cc.*, c.title AS campaign_title
            FROM content_calendar cc
            LEFT JOIN campaigns c ON c.id = cc.campaign_id
            ORDER BY cc.publish_date ASC, cc.created_at ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def create_calendar_item(data: Dict[str, Any]) -> Dict[str, Any]:
    iid = new_id("cal")
    now = utc_now_iso()
    status = data.get("status") if data.get("status") in ("draft", "scheduled", "published") else "draft"
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO content_calendar (id, campaign_id, platform, title, publish_date, status, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                iid,
                data.get("campaign_id") or None,
                data.get("platform", "x"),
                data["title"].strip(),
                data.get("publish_date") or today_str(),
                status,
                data.get("notes", "").strip(),
                now,
            ),
        )
        row = conn.execute(
            """
            SELECT cc.*, c.title AS campaign_title
            FROM content_calendar cc
            LEFT JOIN campaigns c ON c.id = cc.campaign_id
            WHERE cc.id = ?
            """,
            (iid,),
        ).fetchone()
        return dict(row)


def update_calendar_item(item_id: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    allowed = ("platform", "title", "publish_date", "status", "notes", "campaign_id")
    updates = {}
    for k in allowed:
        if k in data and data[k] is not None:
            if k == "status" and data[k] not in ("draft", "scheduled", "published"):
                continue
            updates[k] = data[k]
    if not updates:
        return None
    with get_conn() as conn:
        exists = conn.execute("SELECT id FROM content_calendar WHERE id = ?", (item_id,)).fetchone()
        if not exists:
            return None
        sets = ", ".join(f"{k} = ?" for k in updates)
        conn.execute(f"UPDATE content_calendar SET {sets} WHERE id = ?", [*updates.values(), item_id])
        row = conn.execute(
            """
            SELECT cc.*, c.title AS campaign_title
            FROM content_calendar cc
            LEFT JOIN campaigns c ON c.id = cc.campaign_id
            WHERE cc.id = ?
            """,
            (item_id,),
        ).fetchone()
        return dict(row)


def delete_calendar_item(item_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM content_calendar WHERE id = ?", (item_id,))
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Voiceovers & Audio Cache
# ---------------------------------------------------------------------------

def get_cached_audio(language_code: str, speaker: str, text: str) -> Optional[Dict[str, Any]]:
    key = audio_cache_key(language_code, speaker, text)
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM audio_cache WHERE cache_key = ?", (key,)).fetchone()
        return dict(row) if row else None


def save_cached_audio(
    language_code: str,
    speaker: str,
    text: str,
    audio_base64: str,
    mime_type: str = "audio/mpeg",
    codec: str = "mp3",
) -> str:
    key = audio_cache_key(language_code, speaker, text)
    now = utc_now_iso()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO audio_cache (id, cache_key, language_code, speaker, audio_base64, mime_type, codec, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                audio_base64 = excluded.audio_base64,
                mime_type = excluded.mime_type,
                codec = excluded.codec
            """,
            (new_id("aud"), key, language_code, speaker, audio_base64, mime_type, codec, now),
        )
    return key


def save_voiceover_record(data: Dict[str, Any]) -> Dict[str, Any]:
    vid = new_id("vo")
    now = utc_now_iso()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO voiceovers (
                id, campaign_id, script_text, translated_text, language_code,
                speaker, pace, translation_model, tts_model, cache_key, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                vid,
                data.get("campaign_id") or None,
                data["script_text"],
                data.get("translated_text", ""),
                data.get("language_code", "en-IN"),
                data.get("speaker", "shubh"),
                float(data.get("pace", 1.05)),
                data.get("translation_model") or "",
                data.get("tts_model", "bulbul:v3"),
                data.get("cache_key", ""),
                now,
            ),
        )
        row = conn.execute("SELECT * FROM voiceovers WHERE id = ?", (vid,)).fetchone()
        return dict(row)


def list_voiceovers(limit: int = 30) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT v.*, c.title AS campaign_title
            FROM voiceovers v
            LEFT JOIN campaigns c ON c.id = v.campaign_id
            ORDER BY v.created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Model Duels
# ---------------------------------------------------------------------------

def save_duel_run(data: Dict[str, Any]) -> Dict[str, Any]:
    did = new_id("duel")
    now = utc_now_iso()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO duel_runs (
                id, prompt, platform, tone, model_a, model_b, output_a, output_b,
                latency_a_ms, latency_b_ms, winner, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                did,
                data["prompt"],
                data.get("platform", "x"),
                data.get("tone", "build-in-public"),
                data["model_a"],
                data["model_b"],
                data["output_a"],
                data["output_b"],
                int(data.get("latency_a_ms", 0)),
                int(data.get("latency_b_ms", 0)),
                data.get("winner", ""),
                now,
            ),
        )
        row = conn.execute("SELECT * FROM duel_runs WHERE id = ?", (did,)).fetchone()
        return dict(row)


def list_duel_runs(limit: int = 20) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM duel_runs ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


def vote_duel_winner(duel_id: str, winner: str) -> Optional[Dict[str, Any]]:
    if winner not in ("model_a", "model_b", "tie"):
        return None
    with get_conn() as conn:
        cur = conn.execute("UPDATE duel_runs SET winner = ? WHERE id = ?", (winner, duel_id))
        if cur.rowcount == 0:
            return None
        row = conn.execute("SELECT * FROM duel_runs WHERE id = ?", (duel_id,)).fetchone()
        return dict(row)


# ---------------------------------------------------------------------------
# Overview & Analytics
# ---------------------------------------------------------------------------

def get_overview() -> Dict[str, Any]:
    with get_conn() as conn:
        total_campaigns = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]
        published = conn.execute("SELECT COUNT(*) FROM campaigns WHERE status='published'").fetchone()[0]
        scheduled = conn.execute("SELECT COUNT(*) FROM campaigns WHERE status='scheduled'").fetchone()[0]
        total_hooks = conn.execute("SELECT COUNT(*) FROM hooks_lab").fetchone()[0]
        avg_hook = conn.execute("SELECT AVG(stop_scroll_prob) FROM hooks_lab").fetchone()[0] or 0.0
        total_voices = conn.execute("SELECT COUNT(*) FROM brand_voice").fetchone()[0]
        total_voiceovers = conn.execute("SELECT COUNT(*) FROM voiceovers").fetchone()[0]
        cached_audios = conn.execute("SELECT COUNT(*) FROM audio_cache").fetchone()[0]
        total_duels = conn.execute("SELECT COUNT(*) FROM duel_runs").fetchone()[0]
        cal_upcoming = conn.execute(
            "SELECT COUNT(*) FROM content_calendar WHERE publish_date >= ? AND status != 'published'",
            (today_str(),),
        ).fetchone()[0]
        return {
            "campaigns": total_campaigns,
            "published": published,
            "scheduled": scheduled,
            "hooks_scored": total_hooks,
            "avg_stop_scroll": round(float(avg_hook) * 100, 1),
            "brand_voices": total_voices,
            "voiceovers": total_voiceovers,
            "cached_audios": cached_audios,
            "duels": total_duels,
            "upcoming_queue": cal_upcoming,
        }


def get_analytics() -> Dict[str, Any]:
    with get_conn() as conn:
        overview = get_overview()

        # Platform distribution from content_calendar
        plat_rows = conn.execute(
            "SELECT platform, COUNT(*) AS cnt FROM content_calendar GROUP BY platform ORDER BY cnt DESC"
        ).fetchall()
        platform_distribution = [{"platform": r["platform"], "count": r["cnt"]} for r in plat_rows]

        # Status breakdown from content_calendar
        status_rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM content_calendar GROUP BY status"
        ).fetchall()
        status_breakdown = {r["status"]: r["cnt"] for r in status_rows}

        # Model usage breakdown (campaigns + duel runs)
        model_counts: Dict[str, int] = {}
        for r in conn.execute("SELECT model_used, COUNT(*) AS cnt FROM campaigns GROUP BY model_used").fetchall():
            model_counts[r["model_used"]] = model_counts.get(r["model_used"], 0) + r["cnt"]
        for r in conn.execute("SELECT model_a, model_b FROM duel_runs").fetchall():
            model_counts[r["model_a"]] = model_counts.get(r["model_a"], 0) + 1
            model_counts[r["model_b"]] = model_counts.get(r["model_b"], 0) + 1
        model_usage = sorted(
            [{"model": k, "count": v} for k, v in model_counts.items()],
            key=lambda x: x["count"],
            reverse=True,
        )

        # Hook score trend (chronological)
        hook_rows = conn.execute(
            """
            SELECT id, hook_text, platform, stop_scroll_prob, virality_tier, created_at
            FROM hooks_lab
            ORDER BY created_at ASC
            LIMIT 24
            """
        ).fetchall()
        hook_trend = [
            {
                "id": r["id"],
                "label": r["hook_text"][:32] + ("…" if len(r["hook_text"]) > 32 else ""),
                "platform": r["platform"],
                "score_pct": round(float(r["stop_scroll_prob"]) * 100, 1),
                "tier": r["virality_tier"],
                "date": r["created_at"][:10],
            }
            for r in hook_rows
        ]

        # 16-week (112-day) posting activity heatmap
        date_counts: Dict[str, int] = {}
        for r in conn.execute("SELECT publish_date, COUNT(*) AS cnt FROM content_calendar GROUP BY publish_date").fetchall():
            date_counts[r["publish_date"]] = date_counts.get(r["publish_date"], 0) + r["cnt"]
        for r in conn.execute("SELECT substr(created_at, 1, 10) AS d, COUNT(*) AS cnt FROM campaigns GROUP BY d").fetchall():
            date_counts[r["d"]] = date_counts.get(r["d"], 0) + r["cnt"]
        for r in conn.execute("SELECT substr(created_at, 1, 10) AS d, COUNT(*) AS cnt FROM hooks_lab GROUP BY d").fetchall():
            date_counts[r["d"]] = date_counts.get(r["d"], 0) + r["cnt"]
        for r in conn.execute("SELECT substr(created_at, 1, 10) AS d, COUNT(*) AS cnt FROM voiceovers GROUP BY d").fetchall():
            date_counts[r["d"]] = date_counts.get(r["d"], 0) + r["cnt"]

        today = datetime.now().date()
        start_day = today - timedelta(days=111)
        heatmap: List[Dict[str, Any]] = []
        for offset in range(112):
            day = start_day + timedelta(days=offset)
            iso = day.isoformat()
            cnt = date_counts.get(iso, 0)
            heatmap.append({"date": iso, "count": cnt, "weekday": day.weekday()})

        # Best publishing streak within last 112 days
        active_days = sum(1 for cell in heatmap if cell["count"] > 0)
        return {
            "overview": overview,
            "platform_distribution": platform_distribution,
            "status_breakdown": status_breakdown,
            "model_usage": model_usage,
            "hook_trend": hook_trend,
            "heatmap": heatmap,
            "active_days": active_days,
        }
