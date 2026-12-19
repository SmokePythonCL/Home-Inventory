"""Item and location search in three passes, each used only when the previous one finds too little.

1. Word prefix (items_fts, unicode61 without diacritics): "tala" -> "taladro".
2. Substring (items_search_tri, trigram): "aladro" -> "taladro".
3. Typos: candidates sharing trigrams, ranked by string similarity: "taldro" -> "taladro".
"""

import re
import sqlite3
import unicodedata
from difflib import SequenceMatcher
from typing import Any

from app.services.item_rows import enrich_items, items_by_ids
from app.services.locations import get_location_helpers

MIN_RESULTS_BEFORE_FALLBACK = 5
FUZZY_CANDIDATES = 200
FUZZY_MIN_RATIO = 0.72


def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _tokens(q: str) -> list[str]:
    return [t for t in re.split(r"[^\w\-./]+", normalize(q)) if t]


def build_fts_query(raw_q: str) -> str:
    """FTS5 prefix query from the same tokens the other passes use."""
    tokens = _tokens(raw_q)
    safe_tokens = []
    for tok in tokens:
        cleaned = re.sub(r'["\'()*^:]', "", tok)
        if cleaned:
            safe_tokens.append(f'"{cleaned}"*')
    return " ".join(safe_tokens)


def _quote(token: str) -> str:
    return '"' + token.replace('"', "") + '"'


def _fts_ids(db: sqlite3.Connection, q: str, limit: int) -> list[int]:
    query = build_fts_query(q)
    if not query:
        return []
    rows = db.execute(
        "SELECT rowid FROM items_fts WHERE items_fts MATCH ? ORDER BY bm25(items_fts) LIMIT ?",
        (query, limit),
    ).fetchall()
    return [r[0] for r in rows]


def _substring_ids(db: sqlite3.Connection, tokens: list[str], limit: int) -> list[int]:
    long_tokens = [t for t in tokens if len(t) >= 3]
    if not long_tokens:
        return []
    query = " AND ".join(_quote(t) for t in long_tokens)
    rows = db.execute(
        "SELECT rowid FROM items_search_tri WHERE items_search_tri MATCH ? "
        "ORDER BY bm25(items_search_tri) LIMIT ?",
        (query, limit),
    ).fetchall()
    return [r[0] for r in rows]


def _best_word_ratio(token: str, words: list[str]) -> float:
    return max((SequenceMatcher(None, token, w).ratio() for w in words), default=0.0)


def _fuzzy_ids(db: sqlite3.Connection, tokens: list[str], limit: int) -> list[int]:
    long_tokens = [t for t in tokens if len(t) >= 3]
    if not long_tokens:
        return []
    trigrams = {t[i : i + 3] for t in long_tokens for i in range(len(t) - 2)}
    query = " OR ".join(_quote(tri) for tri in sorted(trigrams))
    rows = db.execute(
        f"""
        SELECT i.id, i.name, i.brand, i.model
        FROM items_search_tri t JOIN items i ON i.id = t.rowid
        WHERE items_search_tri MATCH ?
        ORDER BY bm25(items_search_tri)
        LIMIT {FUZZY_CANDIDATES}
        """,
        (query,),
    ).fetchall()

    scored: list[tuple[float, int]] = []
    for r in rows:
        words = _tokens(" ".join(filter(None, (r["name"], r["brand"], r["model"]))))
        # Every query token must resemble some word; the score is the weakest match.
        score = min(_best_word_ratio(tok, words) for tok in long_tokens)
        if score >= FUZZY_MIN_RATIO:
            scored.append((score, r["id"]))
    scored.sort(key=lambda s: -s[0])
    return [iid for _, iid in scored[:limit]]


def matching_item_ids(db: sqlite3.Connection, q: str, limit: int = 500) -> list[int]:
    """Item ids for q, best first."""
    tokens = _tokens(q)
    if not tokens:
        return []
    ids = _fts_ids(db, q, limit)
    passes = (_substring_ids, _fuzzy_ids)
    for search_pass in passes:
        if len(ids) >= MIN_RESULTS_BEFORE_FALLBACK:
            break
        seen = set(ids)
        ids.extend(i for i in search_pass(db, tokens, limit) if i not in seen)
    return ids[:limit]


def search_locations(db: sqlite3.Connection, q: str, limit: int) -> list[dict[str, Any]]:
    needle = normalize(q.strip())
    if not needle:
        return []
    by_id, _, _ = get_location_helpers(db)
    scored: list[tuple[float, dict[str, Any]]] = []
    for loc in by_id.values():
        name = normalize(loc["name"])
        if loc["short_code"].lower() == needle:
            score = 2.0
        elif needle in name:
            score = 1.5 if name.startswith(needle) else 1.2
        else:
            score = _best_word_ratio(needle, _tokens(loc["name"])) if len(needle) >= 3 else 0.0
            if score < FUZZY_MIN_RATIO:
                continue
        scored.append((score, loc))
    scored.sort(key=lambda s: (-s[0], s[1]["full_path"].lower()))
    return [loc for _, loc in scored[:limit]]


def search_all(db: sqlite3.Connection, q: str, limit: int = 8) -> dict[str, Any]:
    return {
        "items": enrich_items(db, items_by_ids(db, matching_item_ids(db, q, limit))),
        "locations": search_locations(db, q, limit),
    }
