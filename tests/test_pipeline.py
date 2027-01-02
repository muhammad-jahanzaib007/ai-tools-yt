"""Tests for the pure functions the pipeline has actually been burned by:
JSON extraction (2026-07-05 outage), LLM-output validation, take scoring,
style-leak detection, and news ranking helpers. No network, no audio."""

import sys
import datetime as dt
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "automation"))

import generate_brief as gb
import render_video as rv
import news_sources as ns
import audio_qa as aq
import ig_analytics as iga
import screen_capture as sc
import capture_batch as cbatch
import crosspost as cp
import upload_video as uv


# --- chat_json extraction (the 2026-07-05 outage class) -----------------------

def test_extract_plain_json():
    assert gb._extract_first_json_block('{"a": 1}') == '{"a": 1}'


def test_extract_fenced_json():
    assert gb._extract_first_json_block('```json\n{"a": 1}\n```') == '{"a": 1}'


def test_extract_prose_wrapped_nested():
    got = gb._extract_first_json_block('sure! {"a": {"b": 2}} hope that helps')
    assert got == '{"a": {"b": 2}}'


def test_extract_truncated_returns_none():
    assert gb._extract_first_json_block('{"a": {"b": 2}') is None


def test_extract_no_json_returns_none():
    assert gb._extract_first_json_block("no json here") is None


def test_strip_em_dash():
    assert gb.strip_em("fast — really fast") == "fast, really fast"
    assert gb.strip_em("mid—word") == "mid-word"


# --- battle block validation ---------------------------------------------------

def _battle(rounds=2, winner="a"):
    return {
        "toolA": "ChatGPT", "toolB": "Writesonic", "tagline": "Who writes better?",
        "verdict": "ChatGPT wins overall; Writesonic is still better for ads.",
        "rounds": [{"title": f"R{i}", "aPoint": "fast", "bPoint": "cheap",
                    "winner": winner} for i in range(rounds)],
    }


def _narration(n):
    return [{"text": f"seg {i}", "broll": "laptop"} for i in range(n)]


def test_clean_battle_valid():
    out = gb._clean_battle(_battle(rounds=2), _narration(4))
    assert out and out["toolA"] == "ChatGPT" and len(out["rounds"]) == 2


def test_clean_battle_bad_winner_dropped():
    assert gb._clean_battle(_battle(winner="c"), _narration(4)) is None


def test_clean_battle_wrong_narration_count_dropped():
    assert gb._clean_battle(_battle(rounds=2), _narration(5)) is None


def test_clean_battle_too_few_rounds_dropped():
    assert gb._clean_battle(_battle(rounds=1), _narration(3)) is None


def test_clean_battle_keeps_declared_champion():
    bt = _battle(rounds=2)
    bt["champion"] = "B"                       # case-insensitive
    out = gb._clean_battle(bt, _narration(4))
    assert out["champion"] == "b"


def test_champion_derived_from_majority():
    bt = _battle(rounds=3, winner="b")
    out = gb._clean_battle(bt, _narration(5))
    assert out["champion"] == "b"


def test_champion_split_uses_verdict_first_name():
    # 1-1 split; the verdict opens with the winner's name (toolA here).
    bt = _battle(rounds=2)
    bt["rounds"][1]["winner"] = "b"
    out = gb._clean_battle(bt, _narration(4))
    assert out["champion"] == "a"              # "ChatGPT wins overall; ..."
    bt["verdict"] = "Writesonic wins overall; ChatGPT still better for code."
    out = gb._clean_battle(bt, _narration(4))
    assert out["champion"] == "b"


def test_champion_split_no_name_defaults_a():
    bt = _battle(rounds=2)
    bt["rounds"][1]["winner"] = "b"
    bt["verdict"] = "Both are great, honestly a coin flip for most people."
    out = gb._clean_battle(bt, _narration(4))
    assert out["champion"] == "a"


# --- ranking block validation ----------------------------------------------------

def _ranking(n=5, ranks=None):
    ranks = ranks if ranks is not None else list(range(n, 0, -1))
    return {
        "theme": "Free AI tools that beat paid ones",
        "cta": "Disagree with number one? Comment.",
        "items": [{"rank": r, "name": f"Tool{r}", "reason": "does the job free",
                   "tag": "Free"} for r in ranks],
    }


def test_clean_ranking_valid():
    out = gb._clean_ranking(_ranking(), _narration(7))
    assert out and len(out["items"]) == 5 and out["items"][0]["rank"] == 5
    assert out["items"][-1]["rank"] == 1


def test_clean_ranking_wrong_count_dropped():
    assert gb._clean_ranking(_ranking(n=4), _narration(6)) is None


def test_clean_ranking_wrong_order_dropped():
    assert gb._clean_ranking(_ranking(ranks=[1, 2, 3, 4, 5]), _narration(7)) is None


def test_clean_ranking_wrong_narration_count_dropped():
    assert gb._clean_ranking(_ranking(), _narration(6)) is None


def test_clean_ranking_empty_field_dropped():
    rk = _ranking()
    rk["items"][2]["reason"] = ""
    assert gb._clean_ranking(rk, _narration(7)) is None


# --- news block validation (hard grounding gate) --------------------------------

def _news(n_stories=3, category="chips"):
    return {
        "headline": "AI moves fast", "outro": "Follow for tomorrow's brief.",
        "stories": [{"title": f"Story {i}", "source": "TechCrunch",
                     "category": category, "detail": "A concrete line."}
                    for i in range(n_stories)],
    }


def test_clean_news_valid():
    out = gb._clean_news(_news(3), _narration(5))
    assert out and len(out["stories"]) == 3


def test_clean_news_unknown_category_defaults_to_apps():
    out = gb._clean_news(_news(3, category="bananas"), _narration(5))
    assert out and all(s["category"] == "apps" for s in out["stories"])


def test_clean_news_wrong_narration_count_dropped():
    assert gb._clean_news(_news(3), _narration(4)) is None


def test_clean_news_empty_field_dropped():
    bad = _news(3)
    bad["stories"][0]["detail"] = ""
    assert gb._clean_news(bad, _narration(5)) is None


# --- voice take QA helpers -------------------------------------------------------

def test_norm_words():
    assert rv._norm_words("It's FAST, really!") == ["it's", "fast", "really"]


def test_style_leaked_detects_spoken_prompt():
    style = "Say the following like an urgent, confident news anchor:"
    text = "Markets rose sharply today after the announcement."
    hyp = "urgent confident news anchor markets rose sharply today after the announcement"
    assert rv._style_leaked(style, text, hyp) is True


def test_style_leaked_clean_take_passes():
    style = "Say the following like an urgent, confident news anchor:"
    text = "Markets rose sharply today after the announcement."
    assert rv._style_leaked(style, text, text.lower()) is False


def test_take_score_leak_heavily_penalised():
    assert rv._take_score(3.0, 0.0, leaked=True) < rv._take_score(1.0, 0.3, leaked=False)


def test_take_score_intelligibility_dominates_pitch():
    assert rv._take_score(1.0, 0.05) > rv._take_score(6.0, 0.5)


def test_take_score_rushed_take_loses_to_in_pace_peer():
    # Same clarity and liveliness: the in-pace take must win.
    assert rv._take_score(3.0, 0.1, pace=3.4) < rv._take_score(3.0, 0.1, pace=2.8)


def test_take_score_rush_penalty_never_beats_intelligibility():
    # A rushed-but-clear take still outranks a garbled slow one.
    assert rv._take_score(3.0, 0.05, pace=3.6) > rv._take_score(3.0, 0.5, pace=2.8)


def test_pace_from_word_timings():
    words = [("w%d" % i, i * 0.25, i * 0.25 + 0.25) for i in range(16)]
    text = " ".join(w for w, *_ in words)     # 16 words over 4.0s = 4.0 wps
    assert abs(rv._pace(text, words) - 4.0) < 1e-6


def test_pace_short_segment_not_judged():
    words = [("hi", 0.0, 0.2), ("there", 0.2, 0.4)]
    assert rv._pace("hi there", words) is None
    assert rv._pace("some words here", []) is None


# --- news source helpers ----------------------------------------------------------

def test_tokens_drop_stopwords_and_short():
    assert ns._tokens("The AI is on a new GPU") == {"gpu"}


def test_category_chips():
    item = {"title": "Nvidia unveils next-gen GPU for data center compute",
            "summary": ""}
    assert ns._category(item) == "chips"


def test_parse_date_rfc822_and_iso():
    assert ns._parse_date("Mon, 06 Jul 2026 09:00:00 GMT").year == 2026
    d = ns._parse_date("2026-07-06T09:00:00Z")
    assert d is not None and d.tzinfo is not None


def test_parse_date_garbage_none():
    assert ns._parse_date("not a date") is None


def test_align_script_to_timings_fixes_brand_mishears():
    # Whisper mishears "ChatGPT" as "Chachi Pt"; captions must use the script.
    script = "Is ChatGPT better than Claude for coding"
    whisper = [("Is", 0.0, 0.2), ("Chachi", 0.2, 0.5), ("Pt", 0.5, 0.8),
               ("better", 0.8, 1.1), ("than", 1.1, 1.3), ("Claude", 1.3, 1.7),
               ("for", 1.7, 1.9), ("coding", 1.9, 2.3)]
    out = rv._align_script_to_timings(script, whisper)
    assert [w for w, _, _ in out] == script.split()
    assert all(s <= e for _, s, e in out)                 # each word well-formed
    assert [s for _, s, _ in out] == sorted(s for _, s, _ in out)  # non-decreasing


def test_align_drops_hallucinations_and_restores_missed_words():
    script = "Synthesia makes avatars"
    whisper = [("Synthesia", 0.0, 0.4), ("um", 0.4, 0.5), ("makes", 0.5, 0.8)]
    out = rv._align_script_to_timings(script, whisper)
    assert [w for w, _, _ in out] == ["Synthesia", "makes", "avatars"]


def test_align_empty_falls_back():
    assert rv._align_script_to_timings("", [("x", 0.0, 0.1)]) == [("x", 0.0, 0.1)]
    assert rv._align_script_to_timings("hi", []) == []


def test_margin_at_picks_window():
    margins = [(5.0, 10.0, 830), (12.0, 20.0, 830)]
    assert rv._margin_at(0.0, margins) == 0       # intro: style default
    assert rv._margin_at(5.0, margins) == 830     # window start inclusive
    assert rv._margin_at(9.9, margins) == 830
    assert rv._margin_at(10.0, margins) == 0      # window end exclusive
    assert rv._margin_at(15.0, margins) == 830
    assert rv._margin_at(25.0, margins) == 0
    assert rv._margin_at(3.0, None) == 0


def test_scene_cuts_exclude_next_word_onset():
    # Two scenes, 0.6s pause between them. The old midpoint cut put the
    # front 0.3s of the pause (breath + next-word pre-voicing) in scene 0.
    scenes = [[("hello", 0.0, 0.5), ("world", 0.6, 1.0)],
              [("next", 1.6, 2.0), ("scene", 2.1, 2.5)]]
    pts = _scene_cut_points_helper(scenes, 3.0)
    (s0, e0), (s1, e1) = pts
    assert s0 == 0.0
    assert e0 == 1.0 + 0.12          # short tail only, not (1.0+1.6)/2
    assert s1 == 1.6 - 0.10          # short lead keeps the word's own onset
    assert e0 < s1                   # clips never overlap
    assert e1 == 3.0                 # last scene keeps trailing audio


def test_scene_cuts_tiny_gap_no_overlap():
    # 0.1s gap: tail/lead shrink to 30% of the gap each.
    scenes = [[("a", 0.0, 1.0)], [("b", 1.1, 2.0)]]
    (s0, e0), (s1, e1) = _scene_cut_points_helper(scenes, 2.4)
    assert abs(e0 - 1.03) < 1e-9
    assert abs(s1 - 1.07) < 1e-9
    assert e0 <= s1


def test_scene_cuts_negative_gap_clamps():
    # Whisper drift can overlap word timings across the boundary.
    scenes = [[("a", 0.0, 1.2)], [("b", 1.1, 2.0)]]
    (s0, e0), (s1, e1) = _scene_cut_points_helper(scenes, 2.4)
    assert e0 == 1.2                 # no tail into the next word
    assert s1 == 1.1                 # no lead into the previous word
    assert e1 == 2.4


def test_scene_cuts_min_clip_length():
    scenes = [[("a", 0.0, 0.05)], [("b", 5.0, 5.5)]]
    (s0, e0), _ = _scene_cut_points_helper(scenes, 6.0)
    assert e0 - s0 >= 0.20


def _scene_cut_points_helper(scenes, full_dur):
    return rv._scene_cut_points(scenes, full_dur)


def test_karaoke_ass_lifts_captions_in_windows(tmp_path):
    words = [("intro", 0.0, 0.5), ("word", 0.6, 1.0),
             ("rank", 6.0, 6.4), ("scene", 6.5, 7.0)]
    out = tmp_path / "subs.ass"
    rv.build_karaoke_ass(words, out, group=2, margins=[(5.0, 10.0, 830)])
    lines = [l for l in out.read_text(encoding="utf-8").splitlines()
             if l.startswith("Dialogue:")]
    assert ",0,0,0,," in lines[0]      # intro chunk keeps style margin
    assert ",0,0,830,," in lines[1]    # rank-scene chunk lifted above block


# --- audio QA take ordering (2026-07-22 wer=0.51 false-GARBLED incident) ------

def test_sorted_takes_numeric_not_lexicographic():
    # A 13-segment b-roll-fallback narration produces a0..a12.mp3. String sort
    # puts 'a10'/'a11'/'a12' before 'a2'..'a9', scrambling the transcript order
    # that script_wer() compares word-for-word against the sequential script.
    names = [f"a{i}.mp3" for i in (0, 1, 10, 11, 12, 2, 3, 4, 5, 6, 7, 8, 9)]
    paths = [Path(n) for n in names]
    out = [p.name for p in aq._sorted_takes(paths)]
    assert out == [f"a{i}.mp3" for i in range(13)]


def test_sorted_takes_single_digit_unaffected():
    paths = [Path(f"a{i}.mp3") for i in (2, 0, 1, 4, 3)]
    out = [p.name for p in aq._sorted_takes(paths)]
    assert out == ["a0.mp3", "a1.mp3", "a2.mp3", "a3.mp3", "a4.mp3"]


# --- IG insights metric-rejection parsing (2026-07-22 stale-retry incident) ---

def test_drop_rejected_metric_allowed_values_form():
    # Meta's actual 2026-07-22 error shape: no per-metric phrase, just an
    # allowed-values list. The old phrase-matching check never fired on this.
    metrics = ["reach", "views", "ig_reels_avg_watch_time",
               "ig_reels_video_view_total_count", "saved", "shares",
               "likes", "comments"]
    body = ('{"error":{"message":"(#100) metric[3] must be one of the '
            'following values: impressions, reach, replies, saved, likes, '
            'comments, shares, total_interactions"}}')
    out = iga._drop_rejected_metric(metrics, body)
    assert out == ["reach", "saved", "shares", "likes", "comments"]


def test_drop_rejected_metric_named_phrase_form():
    metrics = ["reach", "plays", "saved"]
    body = '{"error":{"message":"plays does not support this operation"}}'
    assert iga._drop_rejected_metric(metrics, body) == ["reach", "saved"]


def test_drop_rejected_metric_no_match_returns_none():
    assert iga._drop_rejected_metric(["reach"], "totally unrelated 500 error") is None


# --- screen-capture demo crop geometry -----------------------------------------

def test_crop_filter_centers_and_targets_916():
    vf = sc._crop_filter(720, 1180)
    # target width = 1180 * 9/16 = 663.75 -> 663; x offset centers it in 720
    assert vf == "crop=663:1180:28:0,scale=1080:1920"


# --- capture-batch prompt selection (local-PC library builder) ----------------

def test_pick_prompts_avoids_used_prompts():
    manifest = {"clips": [{"prompt": cbatch.PROMPT_POOL[0]},
                          {"prompt": cbatch.PROMPT_POOL[1]}]}
    picked = cbatch.pick_prompts(manifest, len(cbatch.PROMPT_POOL) - 2)
    assert cbatch.PROMPT_POOL[0] not in picked
    assert cbatch.PROMPT_POOL[1] not in picked


def test_pick_prompts_falls_back_to_repeats_when_pool_exhausted():
    manifest = {"clips": [{"prompt": p} for p in cbatch.PROMPT_POOL]}
    picked = cbatch.pick_prompts(manifest, 2)
    assert len(picked) == 2
    assert all(p in cbatch.PROMPT_POOL for p in picked)


def test_pick_prompts_respects_count():
    assert len(cbatch.pick_prompts({"clips": []}, 3)) == 3


def test_pick_prompts_pads_with_repeats_when_fresh_is_short(monkeypatch):
    # 2026-07-22 regression: fresh pool smaller than count used to return
    # fewer than requested instead of padding with repeats.
    monkeypatch.setattr(cbatch, "PROMPT_POOL", ["a", "b", "c"])
    manifest = {"clips": [{"prompt": "a"}, {"prompt": "b"}]}   # only "c" fresh
    picked = cbatch.pick_prompts(manifest, 5)
    assert len(picked) == 5
    assert picked[0] == "c"                 # fresh prompt still goes first


def test_fetch_pexels_photo_no_key_returns_false(monkeypatch, tmp_path):
    monkeypatch.setattr(cbatch, "PX_KEY", None)
    assert cbatch.fetch_pexels_photo("dog", tmp_path / "out.jpg") is False


# --- TikTok manual-upload queue (2026-07-22: API rejected, stage-only now) ----

def test_tiktok_queue_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(cp, "TIKTOK_QUEUE", tmp_path / "tiktok_manual_queue.json")
    q = cp.load_tiktok_queue()
    assert q == {"pending": []}
    q["pending"].append({"slug": "demo-vs-thing", "url": "https://example.com/demo.mp4"})
    cp.save_tiktok_queue(q)
    reloaded = cp.load_tiktok_queue()
    assert reloaded["pending"][0]["slug"] == "demo-vs-thing"


def test_tiktok_no_longer_auto_posts():
    # post_tiktok/_tiktok_access_token were removed with the API path (2026-07-22
    # rejection) - guard against either silently reappearing.
    assert not hasattr(cp, "post_tiktok")
    assert not hasattr(cp, "_tiktok_access_token")


# --- insight format (2026-07-23 niche pivot) ------------------------------------

def test_insight_is_the_default_format():
    # publish.yml's Pick-format step now defaults every slot to "insight"
    # (battle/ranking paused, reachable only via explicit override) - the
    # generator's own default must match or a bare `python generate_brief.py`
    # run (no FORMAT env set) silently produces the wrong thing.
    assert gb.FORMAT == "insight" or __import__("os").environ.get("FORMAT")


def test_insight_bullets_require_structure_not_just_a_fact():
    # The whole point of the pivot away from flat "did you know" fact-dumps
    # (see 2026-07-23 session log: YouTube's inauthentic-content policy
    # explicitly targets templated fact-dump Shorts) is that each brief has
    # a real hook -> mechanism -> stakes -> CTA shape, not a single fact.
    for word in ("HOOK", "MECHANISM", "STAKES", "CTA"):
        assert word in gb.INSIGHT_BULLETS


def test_replenish_insights_avoids_medical_advice_framing():
    prompt = gb._insight_ideas_prompt([], [], ["music and rhythm"], 12)
    assert "Do NOT suggest medical, therapy, or mental-health-treatment advice" in prompt


def test_insight_brief_tagged_so_render_skips_the_fallback_marker():
    # generate_insight_brief() must tag brief["format"]="insight" - render_video
    # .py's main() (separate process, no shared env) reads this to know a
    # missing battle/ranking/news/comic block is intentional for this format,
    # not a validation drop worth flagging with a .fallback receipt marker.
    import inspect
    src = inspect.getsource(gb.generate_insight_brief)
    assert 'b["format"] = "insight"' in src
    main_src = inspect.getsource(rv.main)
    assert 'brief.get("format") == "insight"' in main_src
    assert "scene_render = render_insight" in main_src


def test_chunk_words_py_matches_ts_grouping():
    words = [("Your", 1.0, 1.15), ("brain", 1.15, 1.45), ("cancels", 1.45, 1.85),
             ("out", 1.85, 2.0), ("any", 2.0, 2.2)]
    chunks = rv._chunk_words_py(words)
    assert [c["emphasis_word"] for c in chunks] == ["cancels", "out"]
    assert chunks[0]["start"] == 1.0 and chunks[0]["end"] == 1.85


def test_stage_insight_images_uses_each_segment_broll_term(monkeypatch, tmp_path):
    """2026-07-23 contract: one image PAIR per narration segment, queried by
    that segment's own LLM-chosen `broll` term (relevant to the sentence),
    timed to the segment via the 1:1 script-word alignment. This replaced the
    older "longest non-stopword in each 3-word caption chunk" behaviour; the
    tests asserting that were left behind and had the Tests workflow red from
    2026-08-08 to 2026-09-17."""
    monkeypatch.setattr(rv, "REMOTION_DIR", tmp_path)
    monkeypatch.setattr(rv, "PX_KEY", "fake")
    fetched = []

    def fake_fetch_pair(query, dest_a, dest_b):
        fetched.append(query)
        dest_a.write_bytes(b"x" * 6000)
        dest_b.write_bytes(b"y" * 6000)
        return True, True

    monkeypatch.setattr(rv, "fetch_pexels_photo_pair", fake_fetch_pair)
    segs = [{"text": "it is a", "broll": "library shelves"},
            {"text": "quiet old memory", "broll": "memory"}]
    words = [("it", 0.0, 0.1), ("is", 0.1, 0.2), ("a", 0.2, 0.3),
             ("quiet", 0.3, 0.6), ("old", 0.6, 0.7), ("memory", 0.7, 1.1)]
    staged = rv._stage_insight_images(segs, words)

    assert fetched == ["library shelves", "memory"]
    assert len(staged) == 2
    assert staged[0]["file"] == "kw0a.jpg" and staged[0]["file2"] == "kw0b.jpg"
    # Timing comes from the segment's word span, not from the whole script.
    assert staged[0]["start"] == 0.0 and staged[0]["end"] == 0.3
    assert staged[1]["start"] == 0.3 and staged[1]["end"] == 1.1


def test_stage_insight_images_skips_unsafe_queries(monkeypatch, tmp_path):
    """Brand safety: an unsafe broll term stages nothing for that segment and
    must not abort the safe ones."""
    monkeypatch.setattr(rv, "REMOTION_DIR", tmp_path)
    monkeypatch.setattr(rv, "PX_KEY", "fake")
    fetched = []

    def fake_fetch_pair(query, dest_a, dest_b):
        fetched.append(query)
        dest_a.write_bytes(b"x" * 6000)
        dest_b.write_bytes(b"y" * 6000)
        return True, True

    monkeypatch.setattr(rv, "fetch_pexels_photo_pair", fake_fetch_pair)
    monkeypatch.setattr(rv, "_is_unsafe", lambda q: q == "unsafe term")
    segs = [{"text": "one two", "broll": "unsafe term"},
            {"text": "three four", "broll": "calm lake"}]
    words = [("one", 0.0, 0.2), ("two", 0.2, 0.4),
             ("three", 0.4, 0.6), ("four", 0.6, 0.9)]
    staged = rv._stage_insight_images(segs, words)

    assert fetched == ["calm lake"]
    assert len(staged) == 1


def test_stage_insight_images_no_key_returns_empty(monkeypatch, tmp_path):
    monkeypatch.setattr(rv, "REMOTION_DIR", tmp_path)
    monkeypatch.setattr(rv, "PX_KEY", None)
    segs = [{"text": "memory", "broll": "memory"}]
    words = [("memory", 0.0, 0.5)]
    assert rv._stage_insight_images(segs, words) == []


def test_brief_format_recognises_insight():
    # 2026-07-23: insight briefs have no battle/ranking/comic/news block by
    # design - without the explicit check this fell through to "battle",
    # mislabeling the receipt AND filing every insight upload into the
    # wrong (battle) playlist.
    assert uv.brief_format({"format": "insight", "hook": "x"}) == "insight"
    assert uv.brief_format({"battle": {"a": 1}}) == "battle"
    assert uv.brief_format({"ranking": {"a": 1}}) == "ranking"
    assert uv.brief_format({}) == "battle"


def test_stage_insight_images_prefers_video_clips(monkeypatch, tmp_path):
    """2026-09-17: keyword cards default to MOVING Pexels clips (INSIGHT_MEDIA
    ="video"). Staged filenames must be .mp4 so InsightVideo.tsx picks
    OffthreadVideo over Img."""
    monkeypatch.setattr(rv, "REMOTION_DIR", tmp_path)
    monkeypatch.setattr(rv, "PX_KEY", "fake")
    monkeypatch.setattr(rv, "INSIGHT_MEDIA", "video")

    def fake_clip_pair(query, dest_a, dest_b):
        dest_a.write_bytes(b"v" * 20000)
        dest_b.write_bytes(b"w" * 20000)
        return True, True

    def boom(*a, **k):
        raise AssertionError("photo path must not run when clips succeed")

    monkeypatch.setattr(rv, "fetch_pexels_clip_pair", fake_clip_pair)
    monkeypatch.setattr(rv, "fetch_pexels_photo_pair", boom)
    segs = [{"text": "one two", "broll": "calm lake"}]
    words = [("one", 0.0, 0.2), ("two", 0.2, 0.5)]
    staged = rv._stage_insight_images(segs, words)

    assert len(staged) == 1
    assert staged[0]["file"] == "kw0a.mp4" and staged[0]["file2"] == "kw0b.mp4"


def test_stage_insight_images_falls_back_to_photos_per_segment(monkeypatch, tmp_path):
    """A keyword with no safe clip must still get its stills rather than going
    bare, and must not abort the segments that did find clips."""
    monkeypatch.setattr(rv, "REMOTION_DIR", tmp_path)
    monkeypatch.setattr(rv, "PX_KEY", "fake")
    monkeypatch.setattr(rv, "INSIGHT_MEDIA", "video")

    def clip_pair(query, dest_a, dest_b):
        if query == "no clips here":
            return False, False
        dest_a.write_bytes(b"v" * 20000)
        dest_b.write_bytes(b"w" * 20000)
        return True, True

    def photo_pair(query, dest_a, dest_b):
        dest_a.write_bytes(b"x" * 6000)
        dest_b.write_bytes(b"y" * 6000)
        return True, True

    monkeypatch.setattr(rv, "fetch_pexels_clip_pair", clip_pair)
    monkeypatch.setattr(rv, "fetch_pexels_photo_pair", photo_pair)
    segs = [{"text": "one two", "broll": "no clips here"},
            {"text": "three four", "broll": "calm lake"}]
    words = [("one", 0.0, 0.2), ("two", 0.2, 0.4),
             ("three", 0.4, 0.6), ("four", 0.6, 0.9)]
    staged = rv._stage_insight_images(segs, words)

    assert [e["file"] for e in staged] == ["kw0a.jpg", "kw1a.mp4"]


def test_stage_insight_images_photo_mode_skips_clips(monkeypatch, tmp_path):
    """INSIGHT_MEDIA=photo is the documented revert path for the stills look."""
    monkeypatch.setattr(rv, "REMOTION_DIR", tmp_path)
    monkeypatch.setattr(rv, "PX_KEY", "fake")
    monkeypatch.setattr(rv, "INSIGHT_MEDIA", "photo")

    def boom(*a, **k):
        raise AssertionError("clip path must not run in photo mode")

    def photo_pair(query, dest_a, dest_b):
        dest_a.write_bytes(b"x" * 6000)
        dest_b.write_bytes(b"y" * 6000)
        return True, True

    monkeypatch.setattr(rv, "fetch_pexels_clip_pair", boom)
    monkeypatch.setattr(rv, "fetch_pexels_photo_pair", photo_pair)
    segs = [{"text": "one two", "broll": "calm lake"}]
    words = [("one", 0.0, 0.2), ("two", 0.2, 0.5)]
    staged = rv._stage_insight_images(segs, words)

    assert staged[0]["file"] == "kw0a.jpg"


def test_timing_drift_shifts_late_first_word(monkeypatch):
    """A first word 5.5s in blanks the whole opening of the Short (found in
    the published time-perception-crisis.mp4). Correct it back onto the audio."""
    monkeypatch.setattr(rv, "probe_duration", lambda p: 31.5)
    words = [("During", 5.5, 5.8), ("a", 5.8, 6.0), ("crisis", 6.0, 6.5)]
    out = rv._correct_timing_drift(words, "x.mp3")
    assert abs(out[0][1] - 0.25) < 1e-9
    # relative spacing must survive the shift
    assert abs((out[2][1] - out[0][1]) - 0.5) < 1e-9
    assert all(st >= 0 and en >= 0 for _, st, en in out)


def test_timing_drift_leaves_a_normal_start_alone(monkeypatch):
    monkeypatch.setattr(rv, "probe_duration", lambda p: 30.0)
    words = [("During", 0.3, 0.6), ("a", 0.6, 0.8)]
    assert rv._correct_timing_drift(words, "x.mp3") == words


def test_timing_drift_handles_no_words(monkeypatch):
    monkeypatch.setattr(rv, "probe_duration", lambda p: 30.0)
    assert rv._correct_timing_drift([], "x.mp3") == []


def test_align_backfills_words_whisper_missed_at_the_start():
    """ROOT CAUSE of the blank opening (2026-09-21). When Whisper drops the
    opening words, they must be placed BEFORE its first recognised word, not
    stacked on top of it. The old code anchored at whisper_words[0][1], so a
    video whose first recognised word landed at 5.5s rendered nothing at all
    for its first 5.5 seconds while the narration played."""
    script = "During a crisis time often appears to stretch out"
    ww = [("appears", 5.5, 5.9), ("to", 5.9, 6.1),
          ("stretch", 6.1, 6.6), ("out", 6.6, 6.9)]
    out = rv._align_script_to_timings(script, ww)

    assert out[0][0] == "During"
    assert out[0][1] == 0.0, "first script word must start at the top of the audio"
    # the five missed words share [0, 5.5] and stay in order
    assert [w for w, _, _ in out[:5]] == ["During", "a", "crisis", "time", "often"]
    assert out[4][2] <= 5.5 + 1e-9
    starts = [st for _, st, _ in out]
    assert starts == sorted(starts), "timings must stay monotonic"
    # the words Whisper DID hear keep their real times
    assert out[5] == ("appears", 5.5, 5.9)


def test_align_midstream_gap_still_walks_forward():
    """A miss in the MIDDLE still fills forward from the previous word: only
    the leading case changes."""
    script = "one two three four"
    ww = [("one", 0.0, 0.4), ("four", 2.0, 2.4)]
    out = rv._align_script_to_timings(script, ww)
    assert out[0] == ("one", 0.0, 0.4)
    assert out[1][1] >= 0.4
    assert out[-1] == ("four", 2.0, 2.4)
    starts = [st for _, st, _ in out]
    assert starts == sorted(starts)


def _profile(pairs):
    return list(pairs)


def test_video_qa_flags_a_blank_opening():
    """The real failure: narration plays while the frame is empty. Numbers are
    the measured profile of the published time-perception-crisis.mp4."""
    import video_qa
    prof = [(0.0, 6377), (1.0, 2144), (2.0, 2170), (3.0, 2193), (4.0, 2204)] +            [(float(t), 10800) for t in range(5, 31)]
    ok, reasons, stats = video_qa.analyse(prof)
    assert ok is False
    assert any("blank opening" in r for r in reasons)
    assert stats["open_ratio"] < 0.35


def test_video_qa_passes_a_healthy_video():
    """A momentary dip between the hook card and the first caption is normal
    and must NOT be rejected: a single unlucky frame is what made the earlier
    single-frame check unusable."""
    import video_qa
    prof = [(0.0, 15670), (1.0, 10036), (2.0, 13641), (3.0, 10850)] +            [(float(t), 10000) for t in range(4, 30)]
    prof.insert(12, (12.0, 1928))          # one empty frame mid-video
    ok, reasons, stats = video_qa.analyse(prof)
    assert ok is True, reasons


def test_video_qa_flags_a_long_empty_stretch():
    import video_qa
    prof = [(float(t), 10000) for t in range(0, 10)] +            [(float(t), 900) for t in range(10, 15)] +            [(float(t), 10000) for t in range(15, 30)]
    ok, reasons, stats = video_qa.analyse(prof)
    assert ok is False
    assert any("empty stretch" in r for r in reasons)


def test_video_qa_does_not_block_when_frames_are_unreadable():
    """A frame-extraction failure must not stop a publish: unknown is not bad."""
    import video_qa
    ok, reasons, _ = video_qa.analyse([])
    assert ok is True and reasons == []


def test_near_duplicate_catches_real_paraphrases():
    """Measured 2026-09-27: three of seven queued ideas were re-writes of
    already-published videos, which the old exact-string check let through."""
    published = [
        "Why you tend to focus on negative information more than positive, explaining negativity bias",
        "Why you might struggle to make a decision when faced with too many choices",
        "Why you sometimes doubt a decision immediately after making it, known as post decision dissonance",
    ]
    # the actual queued paraphrases
    assert gb.is_near_duplicate(
        "Why you tend to focus on negative information more than positive, explaining the negativity bias",
        published)
    assert gb.is_near_duplicate(
        "Why you sometimes struggle to make a decision when faced with too many similar choices",
        published)
    assert gb.is_near_duplicate(
        "Why you sometimes doubt a decision immediately after making it, explaining post decision regret",
        published)


def test_near_duplicate_allows_genuinely_different_ideas():
    """A shared domain word must not suppress a distinct idea: these scored
    0.27 and below against the same published set and were kept."""
    published = [
        "Why you tend to focus on negative information more than positive, explaining negativity bias",
        "Why your pupils dilate when you find someone interesting",
    ]
    assert not gb.is_near_duplicate(
        "Why you tend to imitate the facial expressions of people you are talking to", published)
    assert not gb.is_near_duplicate(
        "Why you can feel pain from a limb that has been amputated", published)
    assert not gb.is_near_duplicate(
        "Why you often feel a sense of flow when deeply engrossed in an activity", published)


def test_near_duplicate_rejects_empty():
    assert gb.is_near_duplicate("", ["anything at all"])


def test_pace_factor_slows_a_rushed_take():
    """Measured on the published pupil-dilation-attraction: 86 words over
    26.78s = 3.21 wps. Target 2.75 means slowing to ~0.857 speed."""
    words = [(f"w{i}", i * (26.78 / 86), (i + 1) * (26.78 / 86)) for i in range(86)]
    f = rv.pace_factor(words, target=2.75)
    assert 0.84 < f < 0.87, f
    # and the retimed track actually lands on target
    out = rv.retime_words(words, factor=f)
    wps = len(out) / (out[-1][2] - out[0][1])
    assert abs(wps - 2.75) < 0.05, wps


def test_pace_factor_leaves_a_calm_take_alone():
    """Never speed a take up: slow is a choice, fast is the fault."""
    words = [(f"w{i}", i * 0.5, (i + 1) * 0.5) for i in range(40)]   # 2.0 wps
    assert rv.pace_factor(words, target=2.75) == 1.0


def test_pace_factor_clamps_absurd_corrections():
    """A take timed at 8 wps is broken, not fast. Do not stretch it into a drawl."""
    words = [(f"w{i}", i * 0.125, (i + 1) * 0.125) for i in range(80)]
    assert rv.pace_factor(words, target=2.75, min_factor=0.82) == 0.82


def test_retime_words_offset_keeps_gaps_exact():
    """The hook-card lead-in must shift captions without distorting them."""
    words = [("a", 0.0, 0.4), ("b", 0.5, 0.9)]
    out = rv.retime_words(words, offset=0.9)
    assert out[0][1] == 0.9 and out[1][1] == 1.4
    assert abs((out[1][1] - out[0][2]) - (words[1][1] - words[0][2])) < 1e-9


def test_retime_words_handles_empty():
    assert rv.retime_words([], factor=0.9, offset=1.0) == []


def test_take_coverage_measures_span_against_audio():
    words = [("a", 0.0, 1.0), ("b", 17.0, 18.4)]
    assert abs(rv.take_coverage(words, 31.8) - 0.5786) < 1e-3
    assert rv.take_coverage([], 30) is None
    assert rv.take_coverage(words, 0) is None


def test_short_coverage_take_loses_to_a_complete_one():
    """The real 2026-09-28 case: a take whose timings stopped at 58% of its
    audio was rejected only by luck, because nothing in the score saw it.
    Note the truncated take here has the BETTER word error rate, so coverage
    has to outweigh clarity for this to work."""
    complete = rv._take_score(ps=3.0, wer=0.10, leaked=False, pace=2.8, coverage=0.99)
    truncated = rv._take_score(ps=3.0, wer=0.05, leaked=False, pace=2.8, coverage=0.58)
    assert truncated < complete, (truncated, complete)


def test_full_coverage_is_not_penalised():
    assert rv._take_score(ps=3.0, wer=0.1, coverage=0.99) == rv._take_score(ps=3.0, wer=0.1)


# --- topic refill (2026-12-21..27 outage: queue starved, nothing published) ---

def _refill_topics():
    return {"insight_queue": [], "insight_published": [
        "why you can't tickle yourself",
        "Why people cross their arms when they feel defensive",
    ]}


def test_house_phrasing_does_not_count_as_overlap():
    assert not gb.is_near_duplicate(
        "Why people copy your accent, and how to test it right now",
        ["Why people yawn together, and how to test it right now"])


def test_refill_retries_when_first_round_is_all_repeats(monkeypatch):
    replies = [{"topics": ["Why you cannot tickle yourself"]},
               {"topics": [f"Why {w}" for w in
                           ("hiccups", "blushing", "goosebumps", "shivering",
                            "sneezing", "stretching")]}]
    prompts = []
    monkeypatch.setattr(gb, "chat_json",
                        lambda p, max_tokens=0: prompts.append(p) or replies[len(prompts) - 1])
    t = _refill_topics()
    gb.replenish_insights(t)
    assert len(t["insight_queue"]) == 6
    assert len(prompts) == 2
    assert "Why you cannot tickle yourself" in prompts[1]


def test_refill_failure_never_raises(monkeypatch):
    def dead(*a, **k):
        raise SystemExit("all providers down")
    monkeypatch.setattr(gb, "chat_json", dead)
    t = _refill_topics()
    gb.replenish_insights(t)
    assert t["insight_queue"] == []


def test_refill_survives_malformed_replies(monkeypatch):
    replies = iter([["not a dict"], {"topics": None}, {"topics": []}])
    monkeypatch.setattr(gb, "chat_json", lambda *a, **k: next(replies))
    t = _refill_topics()
    gb.replenish_insights(t)
    assert t["insight_queue"] == []


def test_refill_never_requeues_a_published_topic(monkeypatch):
    monkeypatch.setattr(gb, "chat_json",
                        lambda *a, **k: {"topics": ["why you can't tickle yourself"]})
    t = _refill_topics()
    gb.replenish_insights(t)
    assert t["insight_queue"] == []


def test_refill_instruction_comes_after_the_published_list():
    """Ending the prompt on the list made the model copy the list back."""
    p = gb._insight_ideas_prompt(["OLD IDEA"], [], ["music and rhythm"], 12)
    assert p.index("OLD IDEA") < p.index("NEW ideas") < p.index("music and rhythm")


def test_insight_never_uses_the_sports_commentator_voice(monkeypatch):
    monkeypatch.setattr(rv, "GEMINI_VOICE", "Puck")
    rv.select_gemini_voice("any-slug", "insight")
    assert rv._gem_voice == rv.INSIGHT_VOICE[0]
    assert "sports" not in rv._gem_style


def test_archive_only_touches_listed_videos_and_restores_original_privacy():
    from unittest.mock import MagicMock
    import archive_videos
    state = {"a": "public", "b": "unlisted", "new": "public"}
    yt = MagicMock()

    def _list(part, id, maxResults):
        items = [{"id": i, "status": {"privacyStatus": state[i], "embeddable": True, "uploadStatus": "processed"}}
                 for i in id.split(",")]
        return MagicMock(execute=lambda: {"items": items})

    def _update(part, body):
        assert body["status"]["embeddable"] is True and "uploadStatus" not in body["status"]
        state[body["id"]] = body["status"]["privacyStatus"]
        return MagicMock()

    yt.videos().list.side_effect = _list
    yt.videos().update.side_effect = _update
    rows = [{"id": "a", "privacy": "public"}, {"id": "b", "privacy": "unlisted"}]
    assert archive_videos.change(yt, rows, "archive", 1) == (1, 1)
    assert archive_videos.change(yt, rows, "archive", 60) == (1, 0)
    assert state == {"a": "private", "b": "private", "new": "public"}
    archive_videos.change(yt, rows, "restore", 60)
    assert state == {"a": "public", "b": "unlisted", "new": "public"}
