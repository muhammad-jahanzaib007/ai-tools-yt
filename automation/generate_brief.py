#!/usr/bin/env python3
"""
Phase 1: content engine for a faceless AI-tools YouTube channel.

Free: uses GitHub Models via the Actions GITHUB_TOKEN (no API key, no billing).
Produces a structured "video brief" the render stage (Phase 2) consumes:
title, hook, narration segments (each with a stock b-roll search query),
description, tags, and thumbnail text.

Output: briefs/<slug>.json  (+ advances the topic queue, auto-replenishes).

Run from the repo root. Requires GITHUB_TOKEN (provided inside GitHub Actions).
Model is configurable via BLOG_MODEL (default: openai/gpt-4o-mini).
"""

import os
import re
import sys
import json
import time
import random
import datetime as dt
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "automation"
BRIEFS = ROOT / "briefs"
TOPICS_JSON = DATA / "topics.json"
UNIVERSE_JSON = DATA / "universe.json"
FORMAT = os.environ.get("FORMAT", "insight")  # insight | battle | ranking (top-5 countdown) | comic | news

MODEL = os.environ.get("BLOG_MODEL", "openai/gpt-4o-mini")
ENDPOINT = os.environ.get("MODELS_ENDPOINT", "https://models.github.ai/inference/chat/completions")
TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("MODELS_TOKEN")
# Provider chain: Gemini free tier -> Claude -> free GitHub Models.
ANTHROPIC_KEY = os.environ.get("ANTHROPIC_API_KEY")
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5")
GEMINI_KEYS = [k for k in (os.environ.get("GEMINI_API_KEY"),
                           os.environ.get("GEMINI_API_KEY_2")) if k]
GEMINI_KEY = GEMINI_KEYS[0] if GEMINI_KEYS else None
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
EM_DASH = "—"

SYSTEM = (
    "You are the writer for a faceless YouTube channel about AI tools and AI news, aimed at a "
    "general but curious audience. You are accurate and concrete: never invent product names, "
    "prices, benchmarks, or statistics; if unsure, speak in general terms. The narration must sound "
    "natural when read aloud by a text-to-speech voice: short sentences, plain words, no markdown, "
    "no emojis, no stage directions. CRITICAL: never use an em dash; use commas, colons, or full "
    "stops. Use British English. Always reply with a single valid JSON object and nothing else."
)


def strip_em(s):
    return s.replace(f" {EM_DASH} ", ", ").replace(EM_DASH, "-") if isinstance(s, str) else s


def load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def save(p, obj):
    p.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _gemini_completion(user, max_tokens):
    last = ""
    for attempt in range(3 * max(1, len(GEMINI_KEYS))):
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent",
                params={"key": GEMINI_KEYS[attempt % len(GEMINI_KEYS)]},
                json={
                    "systemInstruction": {"parts": [{"text": SYSTEM}]},
                    "contents": [{"role": "user", "parts": [{"text": user}]}],
                    # thinkingBudget 0: 2.5-flash otherwise spends thinking tokens
                    # from maxOutputTokens and can truncate the JSON mid-object
                    # (suspected cause of the 2026-07-05 news-slot failure).
                    "generationConfig": {"temperature": 0.9, "maxOutputTokens": max_tokens,
                                         "responseMimeType": "application/json",
                                         "thinkingConfig": {"thinkingBudget": 0}},
                },
                timeout=120,
            )
        except requests.RequestException as e:
            last = str(e); time.sleep(2 * (attempt + 1)); continue
        if r.status_code < 400:
            return r.json()["candidates"][0]["content"]["parts"][0]["text"]
        last = f"{r.status_code}: {r.text[:200]}"
        if r.status_code in (429, 500, 502, 503):
            time.sleep(4 * (attempt + 1)); continue
        break
    raise RuntimeError(f"gemini failed ({last})")


def _raw_completion(user, max_tokens):
    if GEMINI_KEY:
        try:
            return _gemini_completion(user, max_tokens)
        except Exception as e:
            print(f"gemini unavailable ({e}); trying next provider", file=sys.stderr)
    if ANTHROPIC_KEY:
        import anthropic
        client = anthropic.Anthropic()
        # Thinking off: on Sonnet 5 adaptive thinking is on by default when the
        # field is omitted, and thinking tokens count against max_tokens, which
        # could truncate the JSON on this short structured task.
        msg = client.messages.create(
            model=CLAUDE_MODEL, max_tokens=max_tokens, system=SYSTEM,
            thinking={"type": "disabled"},
            messages=[{"role": "user", "content": user}],
        )
        return "".join(b.text for b in msg.content if b.type == "text")
    if not TOKEN:
        sys.exit("Set ANTHROPIC_API_KEY (Claude), or run in GitHub Actions (free GitHub Models).")
    last = ""
    for attempt in range(4):
        try:
            resp = requests.post(
                ENDPOINT,
                headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json",
                         "Accept": "application/json"},
                json={
                    "model": MODEL,
                    "messages": [{"role": "system", "content": SYSTEM},
                                 {"role": "user", "content": user}],
                    "temperature": 0.8,
                    "max_tokens": max_tokens,
                    "response_format": {"type": "json_object"},
                },
                timeout=120,
            )
        except requests.RequestException as e:
            last = str(e); time.sleep(2 * (attempt + 1)); continue
        if resp.status_code < 400:
            return resp.json()["choices"][0]["message"]["content"]
        last = f"{resp.status_code}: {resp.text[:300]}"
        if resp.status_code in (429, 500, 502, 503, 504):
            time.sleep(3 * (attempt + 1)); continue
        break
    sys.exit(f"GitHub Models request failed after retries ({last})")


def _extract_first_json_block(text):
    """First balanced {...} block, or None. Handles fenced or prose-wrapped
    model output that plain json.loads rejects. Truncated output (a brace
    that never closes) returns None instead of raising."""
    text = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text)
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


def chat_json(user, max_tokens=3000):
    # One fresh completion retry on unparseable output: the 2026-07-05 17:31
    # failure was a missing comma in otherwise-valid model JSON (confirmed in
    # the job log) — extraction can't fix that, but TTS-style regeneration
    # usually can, and it's far cheaper than failing the whole publish run.
    last = ""
    for attempt in range(2):
        content = _raw_completion(user, max_tokens)
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            pass
        json_text = _extract_first_json_block(content)
        if json_text is not None:
            try:
                return json.loads(json_text)
            except json.JSONDecodeError as e:
                last = f"unparseable ({e}): {json_text[:300]}"
        else:
            last = f"no JSON found: {content[:300]}"
        if attempt == 0:
            print(f"model output {last[:120]}; requesting a fresh completion",
                  file=sys.stderr)
    sys.exit(f"model did not return usable JSON twice: {last}")


# Hook styles rotate deterministically across briefs so ~30 videos give a
# comparable sample per style; analytics_report.py joins hook_type back to
# retention so the winning opener can be doubled down on.
HOOK_STYLES = {
    "question": "a sharp QUESTION the viewer needs answered "
                "(e.g. 'Which AI actually writes better ads?')",
    "bold_claim": "a surprising BOLD CLAIM stated flat as fact "
                  "(e.g. 'One of these tools is a waste of money.')",
    "result_first": "the RESULT teased up front without the reasoning "
                    "(e.g. 'The winner shocked me, and it was not ChatGPT.')",
    "conflict_tease": "pure CONFLICT and stakes, movie-trailer style "
                      "(e.g. 'Two AI giants walk in. One limps out.')",
    "pain_point": "the viewer's PAIN named in one line "
                  "(e.g. 'Still paying for the wrong AI writer?')",
}


def pick_hook_style():
    """Rotate through HOOK_STYLES by brief count: even coverage, reproducible."""
    order = sorted(HOOK_STYLES)
    n = len(list(BRIEFS.glob("*.json"))) if BRIEFS.exists() else 0
    return order[n % len(order)]


CLASSIC_BULLETS = (
    "- narration: an array of 9-14 segments. Each segment is an object with "
    '"text" (ONE short spoken sentence, max 14 words, punchy and fast-paced; no filler, '
    'no throat-clearing) and "broll" (a 2-4 word stock-footage search query '
    "that matches the text, e.g. 'person typing laptop', 'data center servers'). The first "
    "segment's text must start with the hook. The FINAL segment must be a short, natural "
    "call-to-action: ask one quick question inviting a comment, then a brief nudge to follow "
    "for daily AI tools. Never the generic 'like, comment, share and subscribe' line.\n"
)

BATTLE_BULLETS = (
    "- battle: REQUIRED (this topic is an X vs Y battle): "
    '{"toolA": "Name", "toolB": "Name", "tagline": "the hook compressed to 8 words or fewer, '
    "shown as big text on the intro card. A CLAIM or RESULT with a concrete specific, never a "
    'polite question (good: \'One writes a blog post in 90 seconds\'; bad: \'Which AI writer '
    "wins?')\", \"rounds\": [EXACTLY 2 items (pick the 2 most surprising, decision-relevant "
    "angles) of {\"title\": \"1-3 words, e.g. Price\", "
    '"aPoint": "toolA in this round, 9 words or fewer", "bPoint": "same for toolB", '
    '"winner": "a" or "b"}], "champion": "a" or "b" (the OVERALL winner of the battle; '
    "rounds may split 1-1, YOU judge the match), "
    '"verdict": "28 words or fewer naming the champion tool as the overall winner and '
    'what the loser is still better for"}.\n'
    "- narration: an array of EXACTLY rounds+2 segments (3 rounds -> 5 segments; 2 rounds -> 4). "
    'Each segment is an object with "text" and "broll" (a 2-4 word stock-footage search query). '
    "The segments map 1:1 onto the video scenes: segment 1 = ONLY the hook, nothing else: "
    "one surprising concrete claim or result from this matchup, max 12 words (plays over the VS "
    "intro card, which must stay SHORT). NEVER announce the matchup ('Today we pit X against Y', "
    "'battle for supremacy'); the on-screen card already shows both tools, and announcing it "
    "wastes the seconds that decide whether the viewer stays. Then ONE segment per round (say what the "
    "round tests, compare both tools concretely, declare the round winner; 2 or 3 FLOWING "
    "sentences that connect naturally, 28-36 words - long connected passages read with "
    "momentum, short fragments sound robotic); final segment = the verdict spoken naturally plus ONE quick "
    "question inviting a comment (e.g. 'Which one would you pick?'), max 25 words total; no "
    "follow/subscribe nudge, it costs retention. "
    'Spoken round winners MUST match the "winner" fields and the spoken verdict MUST match '
    '"verdict". Do not add extra segments. WRITE THE NARRATION LIKE AN EXCITED SPORTS '
    "COMMENTATOR CALLING A MATCH: high energy, short punchy sentences, exclamation marks where "
    "natural, a rhetorical question or two, real reactions ('Ouch.', 'That one hurts.', "
    "'No contest here!'). It must sound spoken, never like an article being read aloud.\n"
)


def _derive_champion(rounds, toolA, toolB, verdict):
    """Overall winner when the model didn't declare one: majority of round
    wins; on a split, the tool named FIRST in the verdict (observed split
    verdicts all open 'X wins ...'); toolA as the last resort."""
    a = sum(1 for r in rounds if r["winner"] == "a")
    b = len(rounds) - a
    if a != b:
        return "a" if a > b else "b"
    v = verdict.lower()
    ia, ib = v.find(toolA.lower()), v.find(toolB.lower())
    if ia >= 0 and (ib < 0 or ia < ib):
        return "a"
    if ib >= 0:
        return "b"
    return "a"


def _clean_battle(bt, narration):
    """Validate the optional battle block. None = unusable -> b-roll fallback."""
    if not isinstance(bt, dict):
        return None
    try:
        rounds = []
        for r in bt.get("rounds") or []:
            w = str(r.get("winner", "")).strip().lower()
            if w not in ("a", "b"):
                raise ValueError("bad winner")
            rounds.append({"title": strip_em(str(r["title"])).strip(),
                           "aPoint": strip_em(str(r["aPoint"])).strip(),
                           "bPoint": strip_em(str(r["bPoint"])).strip(),
                           "winner": w})
        if not 2 <= len(rounds) <= 3:
            raise ValueError(f"{len(rounds)} rounds")
        if len(narration) != len(rounds) + 2:
            raise ValueError(f"narration {len(narration)} segs != rounds+2")
        out = {"toolA": strip_em(str(bt["toolA"])).strip(),
               "toolB": strip_em(str(bt["toolB"])).strip(),
               "tagline": strip_em(str(bt["tagline"])).strip(),
               "rounds": rounds,
               "verdict": strip_em(str(bt["verdict"])).strip()}
        if not all([out["toolA"], out["toolB"], out["tagline"], out["verdict"]]):
            raise ValueError("empty field")
        # overall winner drives the on-screen crown; the round score can't
        # (2-round battles usually split 1-1 and the verdict picks freely)
        champ = str(bt.get("champion", "")).strip().lower()
        if champ not in ("a", "b"):
            champ = _derive_champion(rounds, out["toolA"], out["toolB"],
                                     out["verdict"])
        out["champion"] = champ
        return out
    except (KeyError, ValueError, TypeError) as e:
        print(f"battle block dropped ({e}); render falls back to b-roll", file=sys.stderr)
        return None


def generate_brief(topic, hook_style):
    b = _generate_once(topic, hook_style)
    if " vs " in topic.lower() and not b.get("battle"):
        print("battle block missing/invalid; retrying with a stern reminder", file=sys.stderr)
        stern = (
            "\n\nYOUR PREVIOUS ATTEMPT FAILED validation: it was missing a valid "
            '"battle" object, or the narration did not have exactly rounds+2 '
            "segments. This topic IS an X vs Y battle. Return the battle object "
            "AND exactly rounds+2 narration segments (one for the intro, one per "
            "round, one for the verdict). Count the segments before answering."
        )
        b2 = _generate_once(topic, hook_style, extra=stern)
        if b2.get("battle"):
            b = b2
    return b


def _generate_once(topic, hook_style, extra=""):
    is_battle = " vs " in topic.lower()
    user = (
        f'Write the script and metadata for a 60-90 second faceless YouTube video on: "{topic}".\n\n'
        "Return a single JSON object with these keys:\n"
        "- slug: kebab-case, 3-6 words, no dates\n"
        "- title: a clear, honest, clickable YouTube title, <=70 chars, no clickbait lies\n"
        "- hook: the spoken opening line (<=12 words). It must be a scroll-stopping "
        f"pattern-interrupt of this exact style: {HOOK_STYLES[hook_style]}. "
        "It MUST contain one concrete specific from this matchup (a number, a time, a price, "
        "or a named surprising result) — never a generic line that fits any video. "
        "No generic intros like 'In this video'.\n"
        + (BATTLE_BULLETS if is_battle else CLASSIC_BULLETS) +
        "- description: a YouTube description, 2 or 3 sentences. Do NOT list links here.\n"
        "- links: an array of the tools/resources you mention, each an object "
        '{"name": "Tool Name", "url": "https://official-homepage"} using the real official website. '
        "3 to 8 items. Only include tools you actually name in the narration.\n"
        "- tags: an array of 8-12 lowercase search tags (do not include any year)\n"
        "- thumbnail_text: 3-5 punchy words for the thumbnail\n"
        "Keep claims general and accurate. No em dashes anywhere."
        + extra
    )
    b = _clean_common(chat_json(user))
    battle = _clean_battle(b.get("battle"), b["narration"])
    if battle:
        b["battle"] = battle
    else:
        b.pop("battle", None)
    return b


def _clean_comic(cm, narration, uni):
    """Validate the comic block against the universe bible. None = drop
    (render then falls back to the b-roll format, narration still works)."""
    if not isinstance(cm, dict):
        return None
    try:
        by_name = {h["tool"].lower(): h for h in uni["heroes"]}
        heroes = []
        for h in cm.get("heroes") or []:
            base = by_name.get(str(h.get("tool", "")).strip().lower())
            if not base:
                raise ValueError(f"unknown hero {h.get('tool')!r}")
            heroes.append({"tool": base["tool"], "alias": base["alias"],
                           "color": base["color"],
                           "power": strip_em(str(h.get("powerLine") or base["power"])).strip()})
        if not 1 <= len(heroes) <= 2:
            raise ValueError(f"{len(heroes)} heroes")
        if len(narration) != len(heroes) + 2:
            raise ValueError(f"narration {len(narration)} segs != heroes+2")
        threat = strip_em(str(cm["threat"])).strip()
        res = strip_em(str(cm["resolution"])).strip()
        if not threat or not res:
            raise ValueError("empty field")
        return {"threat": threat, "heroes": heroes, "resolution": res}
    except (KeyError, ValueError, TypeError) as e:
        print(f"comic block dropped ({e}); render falls back to b-roll", file=sys.stderr)
        return None


def _clean_common(b):
    """Shared brief cleaning: required keys, narration, links, tags, slug."""
    for k in ("slug", "title", "hook", "description", "thumbnail_text"):
        if k not in b:
            sys.exit(f"brief missing key: {k}")
        b[k] = strip_em(str(b[k]))
    if not isinstance(b.get("narration"), list) or not b["narration"]:
        sys.exit("brief missing narration segments")
    clean = []
    for seg in b["narration"]:
        if isinstance(seg, dict) and seg.get("text"):
            clean.append({"text": strip_em(str(seg["text"])).strip(),
                          "broll": strip_em(str(seg.get("broll", b["title"]))).strip()})
    b["narration"] = clean
    b["tags"] = [strip_em(str(t)).strip().lower() for t in b.get("tags", []) if str(t).strip()]
    links = []
    for it in (b.get("links") or []):
        if isinstance(it, dict) and it.get("name") and str(it.get("url", "")).startswith("http"):
            links.append({"name": strip_em(str(it["name"])).strip(), "url": str(it["url"]).strip()})
    b["links"] = links
    b["slug"] = re.sub(r"[^a-z0-9-]", "", b["slug"].lower().replace(" ", "-")).strip("-")
    if not b["slug"] or not b["narration"]:
        sys.exit("brief unusable after cleaning")
    return b


def generate_comic_brief(villain, uni, hook_style):
    heroes_txt = "\n".join(f"- {h['tool']} ({h['alias']}): {h['power']}" for h in uni["heroes"])
    user = (
        'Write one episode of "The AI Toolverse", a superhero comic told as a 60-90 second '
        f"faceless YouTube Short. Universe: {uni['universe']}\n"
        f"Tonight's villain: {villain['name']}: {villain['menace']}.\n"
        f"The heroes are real AI tools; their powers are their REAL features:\n{heroes_txt}\n\n"
        "Return a single JSON object with these keys:\n"
        "- slug: kebab-case, 3-6 words\n"
        "- title: episode-style, <=70 chars (e.g. 'The Blank Page strikes. Two heroes answer.')\n"
        "- hook: <=14 words, a dramatic opener in this exact style: "
        f"{HOOK_STYLES[hook_style]}\n"
        '- comic: {"threat": "the villain name", "heroes": [1 or 2 of {"tool": "EXACT tool name '
        'from the list", "powerLine": "<=10 words: the move they use, grounded in the real '
        'feature"}], "resolution": "<=25 words: how the day was saved and why that tool"}\n'
        "- narration: EXACTLY heroes+2 segments, each {\"text\", \"broll\" (2-4 word stock query)}. "
        "Segment 1 = NARRATOR: the threat strikes, a REAL relatable creator scenario told like a "
        "movie trailer (2-3 short sentences). One segment per hero = THE HERO SPEAKS, first person, "
        "fully in character (each hero has its own voice actor): announce themselves by alias, name "
        "their real tool, and describe the move they use on the threat, concrete and accurate "
        "(e.g. 'I am Scribe. Watch: Writesonic floods this empty page with copy before the Dragon "
        "can blink.'). Final segment = NARRATOR: victory, one practical takeaway, then ask which "
        "hero viewers want in the next episode and a follow nudge. Max 35 words per segment. Epic "
        "anime-trailer energy, spoken and punchy, never flat.\n"
        "- description: 2-3 sentences. No links in it.\n"
        '- links: the hero tools only, [{"name", "url": official homepage}]\n'
        "- tags: 8-12 lowercase search tags\n"
        "- thumbnail_text: 3-5 punchy words\n"
        "Accurate about what the tools actually do. No em dashes anywhere."
    )
    b = _clean_common(chat_json(user))
    comic = _clean_comic(b.get("comic"), b["narration"], uni)
    if not comic:
        b2 = _clean_common(chat_json(
            user + "\n\nYOUR PREVIOUS ATTEMPT FAILED validation: the comic object was missing/"
            "invalid, a hero was not an EXACT tool name from the list, or narration was not "
            "exactly heroes+2 segments. Fix all of that. Count the segments before answering."))
        comic = _clean_comic(b2.get("comic"), b2["narration"], uni)
        if comic:
            b = b2
    if comic:
        b["comic"] = comic
    else:
        b.pop("comic", None)
    return b


NEWS_CATEGORIES = ("chips", "models", "apps", "money", "policy", "research")


def _clean_news(nw, narration):
    """Validate the news block. None = unusable (caller aborts: a news video
    with hallucinated stories must never ship)."""
    if not isinstance(nw, dict):
        return None
    try:
        stories = []
        for s in nw.get("stories") or []:
            cat = str(s.get("category", "")).strip().lower()
            if cat not in NEWS_CATEGORIES:
                cat = "apps"
            stories.append({"title": strip_em(str(s["title"])).strip(),
                            "source": strip_em(str(s["source"])).strip(),
                            "category": cat,
                            "detail": strip_em(str(s["detail"])).strip()})
        if not 3 <= len(stories) <= 5:
            raise ValueError(f"{len(stories)} stories")
        if len(narration) != len(stories) + 2:
            raise ValueError(f"narration {len(narration)} segs != stories+2")
        out = {"headline": strip_em(str(nw["headline"])).strip(),
               "outro": strip_em(str(nw["outro"])).strip(),
               "stories": stories}
        if not out["headline"] or not out["outro"]:
            raise ValueError("empty field")
        if any(not (s["title"] and s["source"] and s["detail"]) for s in stories):
            raise ValueError("empty story field")
        return out
    except (KeyError, ValueError, TypeError) as e:
        print(f"news block invalid ({e})", file=sys.stderr)
        return None


def generate_news_brief(stories, hook_style):
    """Script today's AI-news Short, grounded ONLY in the fetched stories."""
    lines = []
    for i, s in enumerate(stories, 1):
        lines.append(f"{i}. [{s['category']}] {s['title']} (sources: {', '.join(s['sources'])})\n"
                     f"   {s['summary'][:320]}")
    feed = "\n".join(lines)
    user = (
        "Script a 60-90 second faceless 'Daily AI News' YouTube Short from TODAY'S real "
        "stories below. Pick the 4 most impactful, varied stories (avoid two takes on the "
        "same theme; prefer different categories).\n\n"
        f"TODAY'S STORIES (your ONLY permitted facts):\n{feed}\n\n"
        "CRITICAL GROUNDING RULE: every claim in the narration and every story field must "
        "come from the summaries above. Do NOT add numbers, product names, dates or details "
        "that are not in them. If a summary is thin, stay general. Attribute each story to "
        "its source by name in the narration (e.g. 'TechCrunch reports').\n\n"
        "Return a single JSON object with these keys:\n"
        "- slug: kebab-case, 3-6 words, no dates\n"
        "- title: a clickable YouTube title for today's AI news roundup, <=70 chars, "
        "name the single biggest story in it\n"
        "- hook: the spoken opening line (<=14 words), a scroll-stopping pattern-interrupt "
        f"of this exact style: {HOOK_STYLES[hook_style]}\n"
        '- news: {"headline": "the day\'s biggest angle for the intro card, <=12 words", '
        '"stories": [EXACTLY the 4 chosen, in the order you cover them, each '
        '{"title": "display headline <=9 words", "source": "the outlet name", '
        '"category": "one of chips|models|apps|money|policy|research", '
        '"detail": "one concrete display line from the summary: a complete capitalised '
        'sentence <=14 words, readable on its own"}], '
        '"outro": "a follow call-to-action <=12 words"}\n'
        "- narration: EXACTLY stories+2 segments, each {\"text\", \"broll\" (2-4 word stock "
        "query)}. Segment 1 = the hook plus a one-line tease of the biggest story (plays over "
        "the intro card). Then ONE segment per story in the same order as news.stories: what "
        "happened, why it matters, source named; 2-3 short sentences, max 32 words. Final "
        "segment = quick sign-off, ask viewers which story matters most to them in the "
        "comments, and nudge a follow for tomorrow's brief. READ LIKE AN ENERGETIC NEWS "
        "ANCHOR: urgent, crisp, confident. Short punchy sentences. It must sound spoken.\n"
        "- description: 2-3 sentences summarising today's brief. No links.\n"
        '- links: [] (news videos have no tool links)\n'
        "- tags: 8-12 lowercase search tags (do not include any year)\n"
        "- thumbnail_text: 3-5 punchy words\n"
        "No em dashes anywhere."
    )
    b = _clean_common(chat_json(user, max_tokens=4000))
    news = _clean_news(b.get("news"), b["narration"])
    if not news:
        b = _clean_common(chat_json(
            user + "\n\nYOUR PREVIOUS ATTEMPT FAILED validation: the news object was "
            "missing/invalid or narration was not exactly stories+2 segments. Return "
            "3-5 stories and count the narration segments before answering.",
            max_tokens=4000))
        news = _clean_news(b.get("news"), b["narration"])
    if not news:
        sys.exit("news brief failed validation twice; not risking a hallucinated news video")
    b["news"] = news
    return b


def _clean_ranking(rk, narration):
    """Validate the ranking block. None = unusable -> b-roll fallback."""
    if not isinstance(rk, dict):
        return None
    try:
        items = []
        for it in rk.get("items") or []:
            items.append({
                "rank": int(it["rank"]),
                "name": strip_em(str(it["name"])).strip(),
                "reason": strip_em(str(it["reason"])).strip(),
                "tag": strip_em(str(it["tag"])).strip(),
            })
        if len(items) != 5:
            raise ValueError(f"{len(items)} items")
        if [it["rank"] for it in items] != [5, 4, 3, 2, 1]:
            raise ValueError("ranks not 5..1 countdown order")
        if any(not it["name"] or not it["reason"] or not it["tag"] for it in items):
            raise ValueError("empty item field")
        if len(narration) != len(items) + 2:
            raise ValueError(f"narration {len(narration)} segs != items+2")
        return {"theme": strip_em(str(rk["theme"])).strip(),
                "items": items,
                "cta": strip_em(str(rk["cta"])).strip()}
    except (KeyError, ValueError, TypeError) as e:
        print(f"ranking block dropped ({e}); render falls back to b-roll", file=sys.stderr)
        return None


RANKING_BULLETS = (
    "- ranking: REQUIRED: "
    '{"theme": "the hook compressed to 8 words or fewer, shown as big text on the intro card '
    "(a CLAIM, e.g. 'Free AI tools that beat the paid ones', never a polite question)\", "
    '"items": [EXACTLY 5 tools in COUNTDOWN order, rank 5 first then 4, 3, 2, 1, each '
    '{"rank": 5..1, "name": "Tool Name", "reason": "one concrete display line, 10 words or '
    'fewer, why it earns this spot", "tag": "a 1-3 word chip, e.g. Free plan, Paid, '
    'Free trial"}], '
    '"cta": "one line inviting a comment disagreement, 10 words or fewer"}.\n'
    "- narration: an array of EXACTLY 7 segments (intro + one per tool + outro), each an "
    'object with "text" and "broll" (a 2-4 word stock-footage search query). Segment 1 = '
    "ONLY the hook, nothing else: one surprising concrete claim, max 12 words (plays over "
    "the intro card, keep it SHORT). NEVER a plain count or restatement of the theme: "
    "'Five free AI tools', 'Here are the top 5', 'in this video' are DEAD openers that get "
    "skipped instantly. The first sentence must contain a genuine surprise: a number, a "
    "price, or a named result (GOOD: 'Number one writes a week of blog posts in an hour, "
    "free.', 'The best tool on this list costs nothing.'). Then ONE "
    "segment per tool in countdown order 5 to 1: name the tool, give the concrete reason it "
    "earns the spot, and add one vivid detail or comparison; 2 or 3 FLOWING sentences that "
    "connect naturally, 26-34 words (long connected passages read with momentum; short "
    "fragments make the voice restart its energy and sound robotic); build anticipation "
    "toward number 1. Final segment = crown number 1 in one line, then the cta question "
    "inviting a comment; max 25 words total; no follow/subscribe nudge. Spoken order MUST match the "
    "items order and spoken claims MUST match each item's reason. WRITE LIKE AN EXCITED "
    "COUNTDOWN HOST: high energy, short punchy sentences, real reactions. It must sound "
    "spoken, never like an article being read aloud.\n"
)


def generate_ranking_brief(topic, hook_style):
    user = (
        f'Write the script and metadata for a 45-60 second faceless YouTube countdown Short on: "{topic}".\n\n'
        "Return a single JSON object with these keys:\n"
        "- slug: kebab-case, 3-6 words, no dates\n"
        "- title: a clickable YouTube title, <=70 chars. When the topic is phrased first-person "
        "('I Ranked/Tested N ...'), KEEP that phrasing as the title — it is the channel's "
        "best-performing pattern. Otherwise list-style with curiosity or money framing "
        "(e.g. 'Top 5 Free AI Tools That Feel Illegal to Use', '5 Free Alternatives "
        "to Jasper That Actually Work'), honest, no clickbait lies\n"
        "- hook: the spoken opening line (<=12 words). It must be a scroll-stopping "
        f"pattern-interrupt of this exact style: {HOOK_STYLES[hook_style]}. "
        "It MUST contain one concrete specific (a number, a price, or a named surprising "
        "result), never a generic line that fits any video.\n"
        + RANKING_BULLETS +
        "- description: a YouTube description, 2 or 3 sentences. Do NOT list links here.\n"
        "- links: an array of the tools you rank, each an object "
        '{"name": "Tool Name", "url": "https://official-homepage"} using the real official website. '
        "Exactly the 5 ranked tools.\n"
        "- tags: an array of 8-12 lowercase search tags (do not include any year)\n"
        "- thumbnail_text: 3-5 punchy words\n"
        "Keep claims general and accurate: never invent prices or benchmarks. No em dashes anywhere."
    )
    b = _clean_common(chat_json(user))
    ranking = _clean_ranking(b.get("ranking"), b["narration"])
    if not ranking:
        print("ranking block missing/invalid; retrying with a stern reminder", file=sys.stderr)
        b = _clean_common(chat_json(
            user + "\n\nYOUR PREVIOUS ATTEMPT FAILED validation: the ranking object was "
            "missing/invalid (needs EXACTLY 5 items in countdown order, ranks 5,4,3,2,1) "
            "or the narration was not exactly 7 segments. Count both before answering."))
        ranking = _clean_ranking(b.get("ranking"), b["narration"])
    if not ranking:
        sys.exit("ranking brief failed validation twice")
    b["ranking"] = ranking
    return b


def replenish_rankings(topics, want=12):
    try:
        used = topics.get("ranking_published", []) + topics.get("ranking_queue", [])
        user = (
            f"Suggest {want} distinct, specific YouTube countdown Short ideas for a faceless "
            "channel whose format is 'Top 5 AI tools' rankings. THE CHANNEL'S OWN DATA SAYS "
            "(2026-07-16): its one breakout video ('I Ranked 50 AI Tools for YouTube, Only 5 "
            "Are Worth It', 214 views) beat every sibling (0-35 views, same production) by "
            "20-50x, and it was the ONLY video that (a) targeted CREATORS — an audience "
            "natively on YouTube (YouTubers, Shorts/TikTok makers, streamers, podcasters, "
            "faceless channels) — and (b) used first-person effort-plus-survivor framing "
            "('I ranked/tested N, only 5 are worth it / survived'). So: make roughly half "
            "the ideas creator-audience topics in that exact first-person pattern. Remaining "
            "proven angles: free tools that beat paid ones, free alternatives to a famous "
            "paid tool, best tools for one concrete job, tier-list style 'ranked worst to "
            "best'. Use curiosity and money framing ('feel illegal to use', 'tier list', "
            "'free alternatives to', 'better than ChatGPT'), never neutral catalogue "
            "phrasing. Every idea must name a concrete theme, not a vague 'best AI tools'. "
            "Prefer themes where some of "
            "these tools fit naturally: Writesonic, Jasper, Pictory, Synthesia, ElevenLabs, "
            "Speechify, HeyGen, InVideo, Descript, Murf, Copy.ai, Rytr, Gamma, Canva, CapCut. "
            + _trend_lines()
            + "Avoid overlapping these existing ideas:\n- " + "\n- ".join(used or ["(none)"])
            + '\nReturn a single JSON object: {"topics": ["idea 1", ...]}. No em dashes.'
        )
        data = chat_json(user, max_tokens=1200)
        existing = list(used)
        for t in data.get("topics", []):
            t = strip_em(str(t)).strip()
            if t and not is_near_duplicate(t, existing):
                topics.setdefault("ranking_queue", []).append(t)
                existing.append(t)
    except SystemExit:
        raise
    except Exception as e:
        print(f"ranking replenish failed: {e}", file=sys.stderr)


INSIGHT_BULLETS = (
    "- narration: an array of 7-10 segments, each an object with \"text\" (ONE spoken sentence, "
    "max 16 words, natural spoken cadence) and \"broll\" (a 2-4 word stock-footage search query "
    "matching the text; describe a CONCRETE, advertiser-safe scene (everyday objects, nature, "
    "hands, places), NEVER nudity, suggestive or romantic imagery, or violence). This is NOT a "
    "flat fact-dump - it needs real structure, or it reads as "
    "templated filler:\n"
    "  1. HOOK (segment 1 only): one surprising, concrete, specific claim about how the mind "
    "or body works. State it directly as fact - no 'did you know', no meta-announcement.\n"
    "  2. MECHANISM (segments 2-4): explain WHY this actually happens - the real underlying "
    "cause or process. This is what makes it insight instead of trivia: the viewer should "
    "understand something new about how their own mind/body works, not just collect an "
    "isolated fact.\n"
    "  3. STAKES (1-2 segments): why this matters day to day - a concrete way to notice it or "
    "use it.\n"
    "  4. CTA (final segment): 18-26 words, and it MUST ask the viewer to act. This replaces "
    "the old no-nudge rule (owner, 2026-09-30): the channel asked for nothing at all and "
    "converted almost nobody, so every video now asks.\n"
    "     Order the asks cheapest-action-first: (a) a COMMENT prompt tied to the effect, and "
    "where the viewer can test it, tell them to try it and report back ('try it right now and "
    "tell me if it worked on you'), because a test someone just performed produces comments "
    "where an opinion question does not, (b) a LIKE ask tied to the feeling ('like this if it "
    "surprised you'), (c) a SUBSCRIBE ask that says what they GET rather than just the word "
    "subscribe, and (d) a SHARE ask naming who to send it to ('send this to someone who always "
    "does this'), which converts better than 'share this video'.\n"
    "     Write it as ONE flowing spoken line, NEVER a recited list like 'like, comment, share "
    "and subscribe'. It must sound like a person asking, not a YouTuber performing. Stay inside "
    "26 words: this is paid for in watch time, so it has to be tight.\n"
    # 2026-09-27: participation beat. The highest-retention video on the channel (86%) is
    # the one where the viewer can test the effect while watching. Where the topic allows
    # it, invite the test EARLY rather than only at the end, so the viewer has a reason to
    # keep watching rather than just a reason to comment at the end.
    "  PARTICIPATION: if the viewer can experience the effect themselves, invite them to do "
    "it during the MECHANISM section, not only in the CTA. 'Look at the edge of your vision "
    "while you listen' keeps someone watching in a way that a described fact does not. Do "
    "not force this onto topics where it does not honestly apply.\n"
    "LENGTH: the whole script must be 60-75 words TOTAL across all segments. Delivery is about 2.75 words per second, so 75 words is already a 27 second video before the hook card and outro. Going over does not add information, it just makes the voice sprint and the captions flicker. Cut adjectives before you cut ideas.\n"
    "Write it like explaining something fascinating to a friend: confident, a little surprised, "
    "never like a listicle or textbook. Never invent a specific study, statistic, or citation "
    "you cannot be sure is real - describe the mechanism in accurate general terms instead of a "
    "fake percentage or fake study name.\n"
)


def generate_insight_brief(topic, hook_style):
    user = (
        f'Write the script and metadata for a 40-55 second faceless YouTube Short explaining: "{topic}".\n\n'
        "Return a single JSON object with these keys:\n"
        "- slug: kebab-case, 3-6 words, no dates\n"
        "- title: a clear, honest, curiosity-driven YouTube title, <=70 chars, states the surprising "
        "claim or the myth being corrected (e.g. 'Why You Can't Remember Being a Baby', "
        "'The Real Reason Fear Is Contagious'). No clickbait lies, no year. "
        # Measured 2026-09-27: every title in the channel's top five is second person, and the
        # top two are about the viewer's relationship to OTHER people. The bottom of the table
        # is dominated by titles naming an academic effect.
        "Always second person. Where the topic genuinely involves other people, put them in "
        "the title: 'The Real Reason You Mimic People You Admire' outperformed every "
        "internally-framed title on this channel. Never lead with the academic name of the "
        "effect.\n"
        "- hook: the spoken opening line (<=12 words). It must be a scroll-stopping "
        f"pattern-interrupt of this exact style: {HOOK_STYLES[hook_style]}. "
        "It MUST contain one concrete specific detail, never a generic line that fits any topic.\n"
        + INSIGHT_BULLETS +
        "- description: a YouTube description, 2 or 3 sentences. Do NOT list links here.\n"
        "- links: leave as an empty array [] unless a real named source (e.g. a university lab, "
        "a well-known named psychological phenomenon like the Baader-Meinhof effect) makes sense "
        "to link to its Wikipedia page - do not invent one.\n"
        "- tags: an array of 8-12 lowercase search tags (do not include any year)\n"
        "- thumbnail_text: 3-5 punchy words\n"
        "Keep claims general and accurate: never invent a statistic, percentage, or study you "
        "are not confident is real - if unsure, describe the mechanism qualitatively instead. "
        "No em dashes anywhere."
    )
    b = _clean_common(chat_json(user))
    # render_video.py runs as a separate process/step from this one (no
    # shared env), so it can't see FORMAT - it reads this key from the
    # brief itself to know a missing battle/ranking/news/comic block here
    # is BY DESIGN (see the render_video.py main() fallback-marker check),
    # not a validation drop to flag.
    b["format"] = "insight"
    return b


# Words that carry no topic meaning, so two ideas sharing only these are not
# actually related.
_TOPIC_STOP = {
    "why", "you", "your", "the", "and", "that", "this", "with", "from", "about",
    "when", "what", "how", "explaining", "known", "called", "effect", "sometimes",
    "often", "tend", "might", "can", "feel", "felt", "have", "been", "after",
    "their", "them", "more", "than", "into", "some", "even", "just", "does",
    # House phrasing the prompt itself asks for ("people", "test it right now",
    # "spot it in a conversation"). Counted as content, it made unrelated ideas
    # look alike as the published list grew.
    "people", "someone", "test", "try", "spot", "right", "now", "are", "they",
    "not", "for", "without", "noticing", "automatically",
}


def _topic_key(text):
    """Content words of a topic idea, for near-duplicate detection."""
    return {w for w in re.findall(r"[a-z]{3,}", (text or "").lower())
            if w not in _TOPIC_STOP}


def topic_similarity(candidate, existing):
    """Highest Jaccard overlap between `candidate` and any existing idea.
    1.0 when the candidate has no content words at all."""
    k = _topic_key(candidate)
    if not k:
        return 1.0
    best = 0.0
    for e in existing:
        ke = _topic_key(e)
        if ke:
            best = max(best, len(k & ke) / len(k | ke))
    return best


def is_near_duplicate(candidate, existing, threshold=0.30):
    """True if `candidate` covers the same ground as anything in `existing`.

    The old check was `candidate.lower() not in existing`, an exact match, which
    a paraphrase walks straight past. On 2026-09-27 three of the seven queued
    ideas turned out to be re-writes of already-published videos ("Why you tend
    to focus on negative information more than positive" against the same
    sentence published in August, Jaccard 0.75), so roughly two weeks of the
    schedule was set to re-publish existing content. YouTube reads repetition as
    a quality signal, so this was costing more than the wasted slots.

    Jaccard over content words. 0.30 catches the observed paraphrases (0.67 to
    0.80) while leaving genuinely different ideas that share a domain word
    (0.27 and below) alone.
    """
    return topic_similarity(candidate, existing) >= threshold


# Each refill round is pointed at a random handful of these, so the model has
# somewhere new to go instead of echoing the published list.
INSIGHT_AREAS = [
    "touch and skin illusions", "hearing and sound", "taste and smell",
    "balance and movement", "involuntary reflexes", "how time feels",
    "crowds and queues", "talking to strangers", "couples and attraction",
    "siblings and family", "meetings and workplaces", "laughing and crying",
    "recognising faces and voices", "falling asleep and waking up",
    "hunger and thirst", "feeling hot or cold", "shopping and prices",
    "music and rhythm", "finding your way around", "hands and grip",
    "breathing and heartbeat", "sharing, gifts and favours",
    "gossip and secrets", "sport and competition", "colour and light",
]
REFILL_ROUNDS = 3
# Only used when the queue would otherwise be EMPTY: a loosely related idea
# beats a dead slot, a rewrite of a published video does not.
LAST_RESORT_SIMILARITY = 0.45


def replenish_insights(topics, want=12):
    """Top up insight_queue. Never raises: the caller decides whether an empty
    queue is fatal, so a failed top-up cannot kill a run that already has its
    brief. Every round logs what came back, because the 2026-12-21..27 outage
    was undiagnosable from a log that only said "replenish failed"."""
    queue = topics.setdefault("insight_queue", [])
    existing = topics.get("insight_published", []) + queue
    rejected = []
    added = 0
    for rnd in range(1, REFILL_ROUNDS + 1):
        areas = random.sample(INSIGHT_AREAS, 6)
        try:
            data = chat_json(_insight_ideas_prompt(existing, rejected, areas, want),
                             max_tokens=2000)
            ideas = data.get("topics") if isinstance(data, dict) else None
            ideas = ideas if isinstance(ideas, list) else []
        except (Exception, SystemExit) as e:
            print(f"insight replenish round {rnd} failed: {e}", file=sys.stderr)
            continue
        kept = 0
        for t in ideas:
            t = strip_em(str(t)).strip()
            if not t:
                continue
            if is_near_duplicate(t, existing):
                rejected.append(t)
                continue
            queue.append(t)
            existing.append(t)
            kept += 1
        added += kept
        print(f"insight replenish round {rnd}: {len(ideas)} returned, {kept} kept")
        if added >= want // 2:
            break
    if not queue and rejected:
        best = min(rejected, key=lambda t: topic_similarity(t, existing))
        score = topic_similarity(best, existing)
        if score < LAST_RESORT_SIMILARITY:
            print(f"insight replenish: last resort ({score:.2f}): {best}")
            queue.append(best)
    if not added:
        print(f"insight replenish added nothing; rejected: {rejected[:5]}",
              file=sys.stderr)


def _insight_ideas_prompt(used, rejected, areas, want):
    return (
        f"Suggest {want} distinct, specific video ideas for a faceless YouTube Shorts channel "
        "that explains genuine psychology/neuroscience/body-mechanism insights - real "
        "'why does this happen' explanations, not isolated trivia. Each idea must name the "
        "SPECIFIC phenomenon or mechanism, never a vague 'psychology facts' catch-all, and "
        "must have a real explainable cause rather than being pure trivia. Do NOT suggest "
        "medical, therapy, or mental-health-treatment advice - stick to how the healthy "
        "mind/body works.\n"
        # 2026-09-27: topic selection is now driven by measured performance, not by
        # covering the field evenly. Across 25 videos of identical format, length and
        # voice, views ranged 66 to 952 and two traits separate the top from the bottom.
        "SELECT HARD FOR THESE TWO TRAITS. They are measured, not assumed:\n"
        "  A. ABOUT OTHER PEOPLE (aim for at least half the list). Ideas that explain "
        "someone else's behaviour, or what the viewer unconsciously signals to others, "
        "massively outperform ideas about private internal experience. The two best "
        "performing videos on this channel were about copying people you admire (952 "
        "views) and what your pupils reveal when you find someone interesting (670), "
        "against 66 to 92 views for internal-only topics like filtering one voice in a "
        "crowd or a word stuck on the tip of your tongue. People share what explains "
        "the people around them.\n"
        "  B. TESTABLE WHILE WATCHING (aim for at least a third). If the viewer can try "
        "the effect on themselves in the next ten seconds, say so. The single highest "
        "retention video on the channel, 86 percent, is one where the viewer can hear a "
        "different word by watching a mouth move. Prefer illusions, reflexes, "
        "after-effects and body responses the viewer can trigger on the spot over "
        "concepts that can only be described.\n"
        "AVOID textbook-named effects as the subject line (the cocktail-party effect, "
        "mere exposure, effort justification). Those were the bottom of the table: a "
        "title that has to teach the concept before the viewer can care loses them "
        "first. Describe the experience, not the academic name for it.\n"
        "Only use effects that are well established. Do not claim that one gesture reliably "
        "reveals what a person is thinking.\n"
        + _trend_lines()
        + "ALREADY PUBLISHED, never repeat or reword any of these:\n- "
        + "\n- ".join(used or ["(none)"])
        + ("\nThese were just rejected as repeats, go somewhere different:\n- "
           + "\n- ".join(rejected[-12:]) if rejected else "")
        # The instruction has to come AFTER the list. With 248 published ideas and
        # the list last, Gemini copied the tail of it back verbatim, so every idea
        # was a true duplicate and the queue starved (2026-12-21..27).
        + f"\n\nEnd of the published list. Now write {want} NEW ideas that are not on it, "
        "about two from each of these areas: " + "; ".join(areas) + "."
        + '\nReturn a single JSON object: {"topics": ["idea 1", ...]}. No em dashes.'
    )


def _trend_lines(limit=12):
    """Recent high-performing niche videos from trend_research.py, if present."""
    f = DATA / "trends.json"
    if not f.exists():
        return ""
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        items = data.get("items", [])[:limit]
        if not items:
            return ""
        rows = [f"- {it['title']} ({it['viewsPerDay']} views/day)" for it in items]
        return (
            "\nFor market signal, these videos in the niche performed best over "
            f"the last 30 days (as of {data.get('generated', 'recently')}). Use them "
            "to infer which subjects and angles viewers currently care about; do NOT "
            "copy titles:\n" + "\n".join(rows) + "\n"
        )
    except Exception as e:
        print(f"trends.json ignored: {e}", file=sys.stderr)
        return ""


def replenish(topics, want=12):
    try:
        used = topics["published"] + topics["queue"]
        user = (
            f"Suggest {want} distinct, specific YouTube video ideas for a faceless channel whose "
            "format is AI tool battles: verdict-driven 'X vs Y' comparisons of AI tools, for a "
            "general audience. Every idea must be a specific 'X vs Y' matchup with a concrete "
            "angle (e.g. 'for blog posts', 'on a budget', 'for beginners'). Prefer matchups that "
            "include at least one of: Writesonic, Jasper, Pictory, Synthesia, ElevenLabs, "
            "Speechify, TubeBuddy, HeyGen, InVideo, Descript, Murf, Copy.ai, Rytr. "
            "Practical, evergreen, search-friendly titles. "
            + _trend_lines()
            + "Avoid overlapping these existing ideas:\n- " + "\n- ".join(used)
            + '\nReturn a single JSON object: {"topics": ["idea 1", ...]}. No em dashes.'
        )
        data = chat_json(user, max_tokens=1200)
        existing = {t.lower() for t in used}
        for t in data.get("topics", []):
            t = strip_em(str(t)).strip()
            if t and t.lower() not in existing:
                topics["queue"].append(t)
                existing.add(t.lower())
    except SystemExit:
        raise
    except Exception as e:
        print(f"topic replenish skipped: {e}", file=sys.stderr)


def main():
    hook_style = os.environ.get("HOOK_STYLE") or pick_hook_style()
    if hook_style not in HOOK_STYLES:
        sys.exit(f"unknown HOOK_STYLE {hook_style!r}; options: {', '.join(sorted(HOOK_STYLES))}")
    print(f"Hook style: {hook_style}")
    if FORMAT == "news":
        from news_sources import fetch_news
        print("Fetching today's AI news...")
        stories = fetch_news(limit=8)
        if len(stories) < 3:
            sys.exit(f"only {len(stories)} fresh AI stories found; not enough for a news video")
        for s in stories:
            print(f"  [{s['category']}] {s['title']}  ({', '.join(s['sources'])})")
        topic = "Daily AI news"
        brief = generate_news_brief(stories, hook_style)
        today_d = dt.datetime.now(dt.timezone.utc).date()
        brief["news"]["dateLabel"] = f"{today_d.day} {today_d.strftime('%B %Y')}"
        brief["slug"] = f"ai-news-{today_d.strftime('%Y%m%d')}"
    elif FORMAT == "ranking":
        topics = load(TOPICS_JSON)
        if not topics.get("ranking_queue"):
            replenish_rankings(topics, want=12)
            if not topics.get("ranking_queue"):
                sys.exit("no ranking topics available and replenish failed")
        topic = topics["ranking_queue"].pop(0)
        print(f"Generating ranking brief for: {topic}")
        brief = generate_ranking_brief(topic, hook_style)
        topics.setdefault("ranking_published", []).append(topic)
        if len(topics["ranking_queue"]) < 5:
            replenish_rankings(topics)
        save(TOPICS_JSON, topics)
    elif FORMAT == "insight":
        topics = load(TOPICS_JSON)
        if not topics.get("insight_queue"):
            replenish_insights(topics, want=12)
            if not topics.get("insight_queue"):
                sys.exit("no insight topics available and replenish failed")
        topic = topics["insight_queue"].pop(0)
        print(f"Generating insight brief for: {topic}")
        brief = generate_insight_brief(topic, hook_style)
        topics.setdefault("insight_published", []).append(topic)
        if len(topics["insight_queue"]) < 5:
            replenish_insights(topics)
        save(TOPICS_JSON, topics)
    elif FORMAT == "comic" and UNIVERSE_JSON.exists():
        uni = load(UNIVERSE_JSON)
        used = set(uni.get("published_threats", []))
        pool = [v for v in uni["villains"] if v["name"] not in used]
        if not pool:                                   # season over: start again
            uni["published_threats"], pool = [], list(uni["villains"])
        villain = random.choice(pool)
        topic = f"Toolverse episode: {villain['name']}"
        print(f"Generating comic episode: {villain['name']}")
        brief = generate_comic_brief(villain, uni, hook_style)
        uni.setdefault("published_threats", []).append(villain["name"])
        save(UNIVERSE_JSON, uni)
    else:
        topics = load(TOPICS_JSON)
        if not topics["queue"]:
            replenish(topics, want=12)
            if not topics["queue"]:
                sys.exit("no topics available and replenish failed")
        topic = topics["queue"].pop(0)
        print(f"Generating brief for: {topic}")
        brief = generate_brief(topic, hook_style)
        topics["published"].append(topic)
        if len(topics["queue"]) < 5:
            replenish(topics)
        save(TOPICS_JSON, topics)

    today = os.environ.get("POST_DATE") or dt.datetime.now(dt.timezone.utc).date().isoformat()
    brief["topic"] = topic
    brief["date"] = today
    brief["hook_type"] = hook_style

    BRIEFS.mkdir(exist_ok=True)
    out = BRIEFS / f"{brief['slug']}.json"
    if out.exists():
        # Recycled villains / rematch topics can regenerate an old slug;
        # overwriting would clobber the old brief analytics joins against.
        brief["slug"] += "-" + today.replace("-", "")[4:]
        out = BRIEFS / f"{brief['slug']}.json"
        n = 2
        while out.exists():          # date suffix can still collide (2nd news
            out = BRIEFS / f"{brief['slug']}-{n}.json"   # brief the same day)
            n += 1
        brief["slug"] = out.stem
    save(out, brief)
    (DATA / "latest.txt").write_text(brief["slug"], encoding="utf-8")   # render uses this

    secs = sum(max(2, len(s["text"].split()) / 2.6) for s in brief["narration"])
    print(f"Wrote {out.relative_to(ROOT)}  ({len(brief['narration'])} segments, ~{int(secs)}s)")
    print(f"Title: {brief['title']}")


if __name__ == "__main__":
    main()
