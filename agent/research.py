import math
import re
import time
import traceback
from collections import Counter
from typing import Any, Dict, List, TypedDict

from . import store
from .llm import generate, model_status
from .youtube import clean_text, collect_video_evidence, search_youtube

try:
    from langgraph.graph import END, StateGraph
except Exception:
    END = None
    StateGraph = None

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "but", "by", "can", "could", "did", "do",
    "does", "for", "from", "had", "has", "have", "how", "i", "if", "in", "into", "is", "it", "its",
    "me", "my", "of", "on", "or", "our", "so", "that", "the", "their", "them", "then", "there", "these",
    "they", "this", "to", "too", "up", "us", "was", "we", "what", "when", "where", "which", "who", "why",
    "will", "with", "you", "your", "about", "using", "use", "used", "get", "got", "new", "video", "videos",
    "just", "like", "know", "going", "go", "really", "thing", "things", "people", "want", "way", "actually",
    "right", "lot", "lots", "yeah", "say", "said", "think", "make", "makes", "making", "need", "needs", "one",
    "ones", "see", "look", "looking", "kind", "sort", "much", "many", "something", "anything", "everything",
    "because", "been", "being", "also", "even", "well", "take", "takes", "come", "comes", "put", "let", "lets",
    "we're", "we're", "it's", "i'm", "you're", "they're", "that's", "there's", "don't", "didn't", "can't", "won't",
    "we'll", "you'll", "they'll", "i've", "we've", "you've", "here", "there", "now", "then", "first", "second",
    "yes", "okay", "ok", "hey", "oh", "wow", "whoops", "whoop", "little", "bit", "bits", "course", "obviously",
    "those", "these", "three", "two", "four", "five", "ten", "every", "either", "neither", "else", "within",
}


def canonical_token(token):
    token = token.strip("'-")
    if len(token) > 5 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


class AgentState(TypedDict, total=False):
    run_id: str
    topic: str
    max_videos: int
    queries: List[str]
    search_results: List[Dict[str, Any]]
    videos: List[Dict[str, Any]]
    evidence: List[Dict[str, Any]]
    report: Dict[str, Any]
    stats: Dict[str, Any]
    errors: List[str]


def words(text):
    tokens = []
    for token in re.findall(r"[a-zA-Z][a-zA-Z0-9'-]{2,}", (text or "").lower()):
        token = canonical_token(token)
        if token not in STOPWORDS:
            tokens.append(token)
    return tokens


def topic_terms(topic):
    return words(topic)


def truncate(value, limit=500):
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "…"
    if isinstance(value, list):
        return [truncate(v, limit) for v in value[:6]]
    if isinstance(value, dict):
        return {k: truncate(v, limit) for k, v in list(value.items())[:12] if k not in {"transcript_entries", "transcript_text", "raw"}}
    return value


def traced_node(name, fn):
    def inner(state):
        run_id = state.get("run_id", "")
        started_iso = store.utcnow()
        input_data = {k: truncate(v) for k, v in state.items() if k in {"topic", "max_videos", "queries", "videos", "stats", "errors"}}
        step_id = store.start_step(run_id, name, input_data)
        started = time.time()
        try:
            output = fn(state) or {}
            store.finish_step(
                step_id,
                {k: truncate(v) for k, v in output.items() if k != "evidence"},
                "completed",
                started_at=started_iso,
            )
            return output
        except Exception as exc:
            error = "%s: %s" % (name, str(exc)[:300])
            store.finish_step(step_id, {"traceback": traceback.format_exc()[-1000:]}, "failed", error, started_iso)
            return {"errors": list(state.get("errors", [])) + [error]}
    return inner


def plan_node(state):
    topic = state["topic"].strip()
    base = clean_text(topic)
    queries = [base]
    lower = base.lower()
    if not any(x in lower for x in ["explained", "tutorial", "guide", "review"]):
        queries.append(base + " explained")
    if not any(x in lower for x in ["tutorial", "course", "walkthrough"]):
        queries.append(base + " tutorial")
    if len(queries) < 3:
        queries.append(base + " deep dive")
    deduped = []
    for query in queries:
        if query not in deduped:
            deduped.append(query)
    return {"queries": deduped[:3], "stats": {"planning": "heuristic query expansion"}}


def score_video(video, terms, query_index=0):
    title_words = set(words(video.get("title", "")))
    overlap = len(set(terms) & title_words)
    views = video.get("view_count") or 0
    duration = video.get("duration") or 0
    score = overlap * 8 + min(math.log10(views + 1), 7) if views else overlap * 8
    if duration:
        if 300 <= duration <= 5400:
            score += 4
        elif duration < 90:
            score -= 4
    score -= query_index * 0.4
    return score


def search_node(state):
    queries = state.get("queries") or [state["topic"]]
    limit = max(2, min(int(state.get("max_videos") or 4), 8))
    results = search_youtube(queries, limit)
    terms = topic_terms(state["topic"])
    candidates = {}
    errors = list(state.get("errors", []))
    for query_index, result in enumerate(sorted(results, key=lambda r: queries.index(r.get("query")) if r.get("query") in queries else 99)):
        if result.get("error"):
            errors.append("search %s: %s" % (result.get("query"), result.get("error")))
        for video in result.get("videos", []):
            video["score"] = score_video(video, terms, query_index)
            existing = candidates.get(video["video_id"])
            if not existing or video["score"] > existing.get("score", 0):
                candidates[video["video_id"]] = video
    ranked = sorted(candidates.values(), key=lambda v: v.get("score", 0), reverse=True)[:limit]
    return {"search_results": results, "videos": ranked, "errors": errors}


def public_video(video):
    public = {k: v for k, v in video.items() if k not in {"transcript_entries", "transcript_text"}}
    public["transcript_chars"] = video.get("transcript_chars", 0)
    return public


def retrieve_node(state):
    videos = list(state.get("videos") or [])
    evidence = []
    errors = list(state.get("errors", []))
    if not videos:
        return {"evidence": [], "errors": errors + ["No YouTube results were found"]}
    for video in videos:
        try:
            item = collect_video_evidence(video)
        except Exception as exc:
            item = dict(video)
            item.update({"transcript_entries": [], "transcript_text": "", "transcript_status": "metadata fallback", "transcript_chars": 0, "transcript_error": str(exc)[:160]})
        evidence.append(item)
        store.save_video(state["run_id"], public_video(item))
        time.sleep(0.35)
    order = {video["video_id"]: index for index, video in enumerate(videos)}
    evidence.sort(key=lambda item: order.get(item.get("video_id"), 99))
    return {"evidence": evidence, "videos": [public_video(v) for v in evidence], "errors": errors}


def make_windows(entries, size=9):
    windows = []
    for idx in range(0, len(entries), size):
        chunk = entries[idx:idx + size]
        if not chunk:
            continue
        text = clean_text(" ".join(part.get("text", "") for part in chunk))
        if len(text) < 40:
            continue
        windows.append({"text": text, "start": int(chunk[0].get("start", 0)), "index": idx})
    return windows


def window_score(window, terms):
    window_words = words(window["text"])
    if not window_words:
        return 0
    counts = Counter(window_words)
    overlap = sum(counts.get(term, 0) for term in terms)
    unique_overlap = len(set(terms) & set(window_words))
    density = unique_overlap * 3 + overlap
    length_bonus = 1 if 90 <= len(window["text"]) <= 700 else 0
    return density + length_bonus


def select_highlights(entries, terms, max_points=4):
    windows = make_windows(entries)
    if not windows:
        return []
    scored = sorted(((window_score(w, terms), w) for w in windows), key=lambda x: x[0], reverse=True)
    chosen = []
    for score, window in scored:
        if score < 3 and chosen:
            continue
        if all(abs(window["start"] - other["start"]) > 50 for other in chosen):
            chosen.append(window)
        if len(chosen) >= max_points:
            break
    if not chosen:
        chosen = windows[:max_points]
    chosen.sort(key=lambda w: w["start"])
    return [
        {"text": clean_text(w["text"])[:650], "timestamp": w["start"], "score": window_score(w, terms)}
        for w in chosen
    ]


def top_terms(texts, exclude_terms, limit=8):
    unigrams = Counter()
    bigrams = Counter()
    unigram_support = Counter()
    bigram_support = Counter()
    for text in texts:
        tokens = words(text)
        local_unigrams = Counter(t for t in tokens if t not in exclude_terms and len(t) > 3)
        local_bigrams = Counter(
            first + " " + second
            for first, second in zip(tokens, tokens[1:])
            if first not in exclude_terms and second not in exclude_terms
        )
        unigrams.update(local_unigrams)
        bigrams.update(local_bigrams)
        unigram_support.update(local_unigrams.keys())
        bigram_support.update(local_bigrams.keys())
    mixed = []
    for term, count in bigrams.items():
        support = bigram_support[term]
        if count >= 2:
            mixed.append((term, count * 1.5 + support * 8, support))
    for term, count in unigrams.items():
        support = unigram_support[term]
        if count >= 3:
            mixed.append((term, count + support * 10, support))
    mixed.sort(key=lambda item: item[1], reverse=True)
    return mixed[:limit]


def summarize_video(video, terms):
    entries = video.get("transcript_entries") or []
    highlights = select_highlights(entries, terms)
    if highlights:
        summary = " … ".join(h["text"] for h in highlights[:2])[:850]
    else:
        description = clean_text(video.get("description") or "")
        summary = description[:850] if description else "No transcript or description evidence was available for this video."
        highlights = [{"text": summary[:500], "timestamp": 0, "score": 0}] if summary else []
    return summary, highlights


def fallback_narrative(topic, video_notes, themes, coverage):
    lines = [
        "## Executive brief",
        "",
        "The agent reviewed %d YouTube sources for **%s** with transcript coverage of %.0f%%." % (len(video_notes), topic, coverage * 100),
        "",
    ]
    if themes:
        lines.append("The strongest recurring themes are " + ", ".join(t["theme"] for t in themes[:4]) + ".")
        lines.append("")
    lines.append("## Recommended viewing order")
    lines.append("")
    for idx, note in enumerate(video_notes[:4], 1):
        lines.append("%d. [%s](%s) — %s" % (idx, note["title"], note["url"], note["why"]))
    lines.append("")
    lines.append("## Caveats")
    lines.append("")
    lines.append("This is a lightweight local research pass. Validate important claims against primary sources, especially when transcripts are auto-generated or unavailable.")
    return "\n".join(lines)


def llm_narrative(topic, video_notes, themes, coverage):
    evidence_lines = []
    for idx, note in enumerate(video_notes, 1):
        evidence_lines.append(
            "Source %d: %s | Channel: %s | URL: %s\nKey evidence: %s" % (
                idx,
                note["title"],
                note["channel"],
                note["url"],
                " / ".join(h["text"][:280] for h in note.get("highlights", [])[:2]),
            )
        )
    prompt = (
        "You are a meticulous research analyst. Write a concise markdown research brief about '%s' using only the YouTube evidence below. "
        "Include: executive brief, consensus themes, notable disagreements or gaps, and a recommended viewing order. "
        "Cite sources inline as markdown links. Do not invent facts. Transcript coverage is %.0f%%.\n\n%s"
        % (topic, coverage * 100, "\n\n".join(evidence_lines)[:12000])
    )
    return generate(prompt, timeout=60)


def analyze_node(state):
    topic = state["topic"]
    terms = topic_terms(topic)
    evidence = list(state.get("evidence") or [])
    video_notes = []
    texts = []
    for video in evidence:
        summary, highlights = summarize_video(video, terms)
        video["summary"] = summary
        note = {
            "video_id": video.get("video_id"),
            "title": video.get("title"),
            "channel": video.get("channel"),
            "url": video.get("url"),
            "summary": summary,
            "highlights": [
                dict(h, url=(video.get("url") or "") + ("&t=%ss" % h["timestamp"] if h.get("timestamp") else ""))
                for h in highlights
            ],
            "transcript_status": video.get("transcript_status"),
            "why": "High topical overlap" if highlights and highlights[0].get("score", 0) > 2 else "Relevant search result; inspect manually",
        }
        video_notes.append(note)
        if video.get("transcript_text"):
            texts.append(video["transcript_text"])
        store.save_video(state["run_id"], public_video(video))
    raw_themes = top_terms(texts, set(terms), limit=8)
    theme_rows = []
    for theme, score, support in raw_themes:
        theme_rows.append({"theme": theme, "score": round(score, 1), "support": support})
    transcript_count = sum(1 for v in evidence if v.get("transcript_chars", 0) > 200)
    coverage = transcript_count / float(len(evidence)) if evidence else 0
    channels = len(set((v.get("channel") or "").lower() for v in evidence if v.get("channel")))
    consensus = []
    for row in theme_rows:
        if row["support"] >= 2:
            consensus.append("Multiple sources repeatedly discuss **%s**." % row["theme"])
    if not consensus and theme_rows:
        consensus.append("The clearest recurring signal is **%s**, but source agreement is limited." % theme_rows[0]["theme"])
    caveats = []
    if coverage < 0.5:
        caveats.append("Transcript coverage is low; some conclusions rely on titles, descriptions, and metadata rather than full video content.")
    if len(evidence) < 4:
        caveats.append("The evidence base is intentionally small for speed; increase the source count for deeper research.")
    if channels < max(2, len(evidence) // 2):
        caveats.append("Several results come from the same channels, so perspective diversity may be limited.")
    if not caveats:
        caveats.append("Evidence coverage is good, but important claims should still be checked against primary sources.")
    executive = [
        "Reviewed %d YouTube sources across %d channels." % (len(evidence), channels),
        "Transcript coverage was %.0f%%." % (coverage * 100),
    ]
    if theme_rows:
        executive.append("Top recurring themes: " + ", ".join(row["theme"] for row in theme_rows[:4]) + ".")
    next_steps = [
        "Open the recommended videos at the highlighted timestamps before making a decision.",
        "Run a narrower follow-up query for any theme that needs primary-source validation.",
    ]
    narrative = llm_narrative(topic, video_notes, theme_rows, coverage) if video_notes else None
    llm_state = model_status()
    if not narrative:
        narrative = fallback_narrative(topic, video_notes, theme_rows, coverage)
    report = {
        "generated_at": store.utcnow(),
        "executive_summary": executive,
        "key_themes": theme_rows,
        "consensus": consensus,
        "video_notes": video_notes,
        "caveats": caveats,
        "next_steps": next_steps,
        "narrative_markdown": narrative,
        "method": {
            "component_layer": "yt-dlp + youtube-transcript-api + configurable Ollama/OpenAI/OpenRouter model",
            "workflow_layer": "LangGraph state machine (open source)",
            "observability_layer": "local SQLite run/step traces; no hosted LangSmith dependency",
        },
    }
    stats = {
        "videos_analyzed": len(evidence),
        "transcript_coverage": round(coverage, 3),
        "transcript_sources": transcript_count,
        "unique_channels": channels,
        "llm": llm_state,
    }
    return {"report": report, "stats": stats, "videos": [public_video(v) for v in evidence]}


def finalize_node(state):
    stats = dict(state.get("stats") or {})
    stats["architecture"] = {
        "components": "open-source tools and local model runtime",
        "orchestration": "LangGraph",
        "observability": "local trace ledger",
    }
    stats["query_count"] = len(state.get("queries") or [])
    stats["error_count"] = len(state.get("errors") or [])
    return {"stats": stats}


def build_graph():
    if StateGraph is None:
        return None
    graph = StateGraph(AgentState)
    graph.add_node("plan", traced_node("plan", plan_node))
    graph.add_node("search", traced_node("search", search_node))
    graph.add_node("retrieve", traced_node("retrieve", retrieve_node))
    graph.add_node("analyze", traced_node("analyze", analyze_node))
    graph.add_node("finalize", traced_node("finalize", finalize_node))
    graph.set_entry_point("plan")
    graph.add_edge("plan", "search")
    graph.add_edge("search", "retrieve")
    graph.add_edge("retrieve", "analyze")
    graph.add_edge("analyze", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile()


GRAPH = build_graph()


def run_sequential(initial):
    state = dict(initial)
    for name, fn in [
        ("plan", plan_node),
        ("search", search_node),
        ("retrieve", retrieve_node),
        ("analyze", analyze_node),
        ("finalize", finalize_node),
    ]:
        state.update(traced_node(name, fn)(state))
    return state


def execute(initial):
    if GRAPH is not None:
        return GRAPH.invoke(initial)
    return run_sequential(initial)


def run_research(run_id, topic, max_videos=4):
    started = time.time()
    store.update_run(run_id, status="running")
    try:
        result = execute({"run_id": run_id, "topic": topic, "max_videos": max_videos, "errors": []})
        stats = dict(result.get("stats") or {})
        stats["latency_seconds"] = round(time.time() - started, 2)
        report = result.get("report") or {
            "executive_summary": ["The workflow could not produce a report."],
            "key_themes": [],
            "consensus": [],
            "video_notes": [],
            "caveats": result.get("errors") or ["Unknown workflow failure"],
            "next_steps": [],
            "narrative_markdown": "",
            "method": {},
        }
        store.update_run(run_id, status="completed", report=report, stats=stats, error="\n".join(result.get("errors") or []) or None, complete=True)
    except Exception as exc:
        stats = {"latency_seconds": round(time.time() - started, 2)}
        store.update_run(run_id, status="failed", stats=stats, error=str(exc)[:1000], complete=True)
