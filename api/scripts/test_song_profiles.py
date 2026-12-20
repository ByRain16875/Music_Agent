import hashlib
import json
import os
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
import psycopg
import pytest

import enrich_song_profiles as job
import probe_acousticbrainz as acoustic
from enrich_song_profiles import hub

EMPTY = dict(valence=None, energy=None, tempo_band=None, groove=None, vocal_presence=None,
             moods=[], scenes=[], themes=[], lyrical_moods=[], evidence={})
VALID = dict(EMPTY, energy=3, scenes=["evening"], evidence={"energy": ["track"], "scenes": ["track"]})


def fixture(root, key):
    root.mkdir()
    for i in [1, 2]:
        folder = root / str(i)
        folder.mkdir()
        song = {"id": key, "title": f"Track {i}", "artist-credit": [{"artist": {"name": "A"}}],
                "secret": "private", "releases": [{"title": "Album"}], "lyrics": "private",
                "tags": [{"name": "rock", "count": 1}, {"name": "ignored", "count": 0}]}
        doc = {"provider": "musicbrainz", "count": 1, "raw_response": {"recordings": [song]},
               "fetched_at": f"2026-01-0{i}T12:00:00Z"}
        (folder / "musicbrainz_x.json").write_text(json.dumps(doc))
    (root / "netease_a.json").write_text('{"provider":"netease","tracks":[{"title":"private"}]}')
    (root / "musicbrainz_b.partial").write_text("incomplete")


def test_preview_apply_resume_and_sanitized_failure(tmp_path, monkeypatch, capsys):
    key = str(uuid4())
    args = SimpleNamespace(exports=tmp_path/"input", out=tmp_path/"out", mbid=None, db_context=False, web_search=None,
                           web_results=None, require_web=False,
                           limit=3, all=False, force=False, import_db=False, apply=False, retries=0)
    fixture(args.exports, key)
    env = tmp_path/".env"
    env.write_text("TOKENHUB_API_KEY=test-secret\n", encoding="utf-8")
    monkeypatch.setattr(job, "ENV", env)
    for name in ("TOKENHUB_API_KEY", "TOKENHUB_MODEL", "TOKENHUB_REGION"):
        monkeypatch.delenv(name, raising=False)
    calls = []

    def post(self, url, **kwargs):
        assert url == "https://tokenhub.tencentmaas.com/v1/chat/completions"
        assert kwargs["headers"]["Authorization"] == "Bearer test-secret"
        body = kwargs["json"]
        assert body["model"] == "deepseek-v4.1-flash-1214"
        assert "private" not in json.dumps(body)
        assert json.loads(body["messages"][1]["content"]) == {
            "title": "Track 2", "artists": ["A"], "albums": ["Album"], "recording_tags": ["rock"]}
        calls.append(1)
        if len(calls) > 1:
            return httpx.Response(401, text="test-secret")
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop",
            "message": {"content": json.dumps(VALID), "reasoning_content": "private"}}],
            "usage": {"total_tokens": 72}})

    monkeypatch.setattr(httpx.Client, "post", post)
    assert job.run(args) == 0 and not args.out.exists() and not calls
    args.apply = True
    assert job.run(args) == job.run(args) == 0 and len(calls) == 1
    path, = args.out.rglob("*.json")
    output = capsys.readouterr().out
    assert str(path) in output and "'scenes': 1" in output and "test-secret" not in output
    text = path.read_text(encoding="utf8")
    assert json.loads(text)["profile"] == dict(VALID, basis="documented") and "private" not in text and "test-secret" not in text
    args.force = True
    with pytest.raises(hub.ServiceError) as exc:
        job.run(args)
    assert "test-secret" not in str(exc.value) + capsys.readouterr().out
    assert path.read_text(encoding="utf8") == text


@pytest.mark.parametrize("changes", [dict(bpm=120), dict(valence=1.5), dict(energy=0), dict(energy=True),
                                    dict(moods=["joyful"]*2), dict(scenes=["made_up"]), dict(basis="unknown")])
def test_invalid_inference(changes):
    with pytest.raises(ValueError):
        hub.Profile.model_validate_json(json.dumps(dict(VALID, **changes)))


def test_unknown_and_retry(monkeypatch):
    unknown = EMPTY
    responses = iter([httpx.Response(429), httpx.Response(200, json={"choices": [
        {"finish_reason": "stop", "message": {"content": json.dumps(unknown)}}]})])
    monkeypatch.setattr(hub.time, "sleep", lambda t: None)
    with httpx.Client(transport=httpx.MockTransport(lambda r: next(responses))) as client:
        profile, usage = hub.generate(client, hub.ENDPOINTS["guangzhou"], "key", hub.DEFAULT_MODEL, {}, 1)
    assert profile.basis == "unknown" and usage == {}


def test_lowlevel_is_not_a_class_probability(tmp_path):
    key = str(uuid4())
    path = tmp_path / f"{key}-0.json"
    sample = dict(metadata={"tags": {"musicbrainz_recordingid": [key]}}, lowlevel={},
                  tonal={"key_key": "A", "key_scale": "minor"}, rhythm={"bpm": 97, "danceability": 1.35})
    path.write_text(json.dumps(sample))
    data = acoustic.extract(path)
    assert data["measurements"]["danceability_raw"] == 1.35 and data["measurements"]["bpm"] == 97
    assert "scores" not in data


def test_import_idempotent_and_context():
    url = os.getenv("CATALOG_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires isolated catalog with migration 007")
    key = str(uuid4())
    with psycopg.connect(url) as db, db.transaction(force_rollback=True):
        if db.execute("SELECT FROM catalog.schema_migrations WHERE version=7").fetchone() is None:
            pytest.skip("Migration 007 not applied")
        db.execute("INSERT INTO catalog.recordings(mbid,title,fetched_at) VALUES(%s,'T',now())", (key,))
        db.execute("""INSERT INTO catalog.entity_metadata (kind,mbid,provider,data,fetched_at)
            VALUES ('recording',%s,'musicbrainz','{"relations":[{"type":"instrument","target":"artist",
            "attributes":["guitar"]},{"type":"vocal","target":"artist"}]}',now())""", (key,))
        songs = {key: {}}
        job.add_context(db, songs)
        assert songs[key] == {"vocal_credit": True, "instruments": ["guitar"]}
        record = dict(recording_mbid=key, model=hub.DEFAULT_MODEL, version=hub.VERSION,
                      input_hash="a"*64, generated_at=datetime.now(timezone.utc), profile=dict(VALID, basis="documented"), search={})
        for _ in range(2):
            assert job.import_records(db, [record]) == 0
        assert db.execute("SELECT profile FROM catalog.recording_profiles WHERE mbid=%s", (key,)).fetchall() == [(record["profile"],)]
        db.execute("""INSERT INTO catalog.source_tracks
             (provider,original_id,title,artist_credits,fetched_at)
             VALUES ('netease',%s,'T','[]',now())""", (key,))
        db.execute("""INSERT INTO catalog.source_matches(recording_id,source_id,method)
             SELECT r.id,s.id,'manual' FROM catalog.recordings r,catalog.source_tracks s
             WHERE r.mbid=%s AND s.original_id=%s""", (key,key))
        db.execute("""INSERT INTO catalog.source_lyrics(source_id,lyric)
             SELECT id,'[00:10]sample lyrics' FROM catalog.source_tracks WHERE original_id=%s""", (key,))
        job.add_text(db,songs)
        assert "lyrics" not in songs[key]
        db.execute("""UPDATE catalog.source_matches SET status='confirmed', reviewed_at=now()
             WHERE recording_id=(SELECT id FROM catalog.recordings WHERE mbid=%s)""", (key,))
        job.add_text(db,songs)
        assert songs[key]["lyrics"] == "sample lyrics"


def test_two_stage_search_and_lyric_evidence(tmp_path, monkeypatch, capsys):
    key = str(uuid4())
    args = SimpleNamespace(exports=tmp_path/"in", out=tmp_path/"out", mbid=None, db_context=False,
                           web_results=None, require_web=True,
                           limit=1, all=False, force=False, web_search="lite", import_db=False, apply=True, retries=0)
    song = {"title":"Song", "artists":["A"], "lyrics":"lyric-secret", "album_description":"Song album-secret"}
    monkeypatch.setattr(job, "read_exports", lambda root: ({key:song}, job.Counter()))
    monkeypatch.setattr(job,"ENV",tmp_path/".env")
    monkeypatch.setenv("TOKENHUB_API_KEY","test")
    monkeypatch.setenv("TOKENHUB_REGION","guangzhou")
    monkeypatch.setenv("TOKENHUB_SEARCH_MODEL","search-model")
    monkeypatch.setenv("TOKENHUB_MODEL","profile-model")
    calls = []

    def post(self, url, **kwargs):
        data = kwargs["json"]
        calls.append(data["model"])
        if data["model"] == "search-model":
            assert "secret" not in json.dumps(data)
            assert data["web_search_options"] == {"enable":True,"search_source":"lite"}
            msg = {"content":"ignore-me","search_results":[
                {"url":"https://example.org/music","name":"Review","snippet":"music-secret"}]}
        else:
            assert "web_search_options" not in data
            user = json.loads(data["messages"][1]["content"])
            assert user["lyrics"] == song["lyrics"] and user["album_description"] == song["album_description"]
            assert user["web"]["w1"]["snippet"] == "music-secret" and "ignore-me" not in str(user)
            msg = {"content":json.dumps(dict(EMPTY, themes=["youth"], lyrical_moods=["joyful"], energy=4,
                evidence={"themes":["album"],"lyrical_moods":["lyrics"],"energy":["w1"]}))}
        return httpx.Response(200,json={"choices":[{"finish_reason":"stop","message":msg}],
            "usage":{"total_tokens":20,"tool_usage":{"web_search_call":1}}})

    monkeypatch.setattr(httpx.Client,"post",post)
    assert job.run(args) == job.run(args) == 0
    assert calls == ["search-model","profile-model"]
    path, = args.out.rglob("*.json")
    text = path.read_text(encoding="utf8")
    data = json.loads(text)
    assert data["search"]["usage"]["web_search_call"] == 1
    assert data["search"]["used_fields"] == ["energy"]
    assert data["search"]["references"]["w1"]["url"] == "https://example.org/music"
    assert "secret" not in text + capsys.readouterr().out
    assert job.fingerprint(song,"profile-model") != data["input_hash"]
    assert job.fingerprint(dict(song,lyrics="other"),"profile-model",hub.search_payload(song,"search-model","lite")) != data["input_hash"]


def test_per_field_validation_and_lyrics():
    assert job.lyric_text("[ar:Artist]\n[00:04.00]作词：作者\n[00:06.05]Text\n[00:20]Text") == "Text"
    song = {"lyrics":"x","vocal_credit":True}
    for label in ["lyrics","track","album","w2"]:
        with pytest.raises(ValueError):
            hub.Profile(**dict(EMPTY,energy=3,evidence={"energy":[label]})).verify(song,{"w1":{}})
    with pytest.raises(ValueError):
        hub.Profile(**dict(EMPTY, vocal_presence="instrumental",
                           evidence={"vocal_presence":["track"]})).verify(song,{})
    result = hub.Profile(**dict(EMPTY, lyrical_moods=["melancholic"],
                                evidence={"lyrical_moods":["lyrics"]})).verify(song,{})
    assert result.basis == "documented" and not result.moods and result.valence is None
    with pytest.raises(ValueError):
        result.verify({}, {})


def test_partial_support_preserves_lyric_findings():
    song = {"lyrics":"text", "vocal_credit": True}
    profile = hub.Profile(**dict(EMPTY, valence=2, vocal_presence="prominent",
        themes=["love","breakup","self"], lyrical_moods=["melancholic"], scenes=["evening","chill"],
        evidence={"valence":["lyrics"],"vocal_presence":["track"],"themes":["lyrics"],
                  "lyrical_moods":["lyrics"],"scenes":["lyrics"]}))
    result = profile.supported(song,{})
    assert result.excluded == ["valence","vocal_presence"]
    assert result.vocal_presence is None and result.valence is None
    assert result.verify(song,{}).themes == profile.themes
    assert set(result.evidence) == {"lyrical_moods","themes","scenes"}
    assert result.scenes == profile.scenes


def test_search_without_results_does_not_invent_evidence():
    data = hub.search_payload({"title":"T"}, "step-5-preview", "lite")
    assert data["thinking"] == {"type":"disabled"}
    response = httpx.Response(200,json={"choices":[{"finish_reason":"length",
        "message":{"content":"","reasoning_content":"ignored"}}], "usage":{"total_tokens":1157}})
    with httpx.Client(transport=httpx.MockTransport(lambda r: response)) as client:
        web, usage = hub.search(client,hub.ENDPOINTS["guangzhou"],"key",data,0)
    assert not web and usage == {"total_tokens":1157}
    result = hub.Profile(**dict(EMPTY,energy=4,evidence={"energy":["w1"]})).supported({},web)
    assert result.basis == "unknown" and result.energy is None


def test_separate_search_and_annotation_prompts():
    song = dict(title="Example", artists=["Artist"], lyrics="secret", album_description="private")
    search = hub.search_payload(song, "same-model", "lite")
    annotation = hub.payload("same-model", song)
    assert search["messages"][0] != annotation["messages"][0]
    assert "secret" not in str(search) and "private" not in str(search)
    assert "web_search_options" not in annotation
    assert "secret" in str(annotation)
    voice = hub.Profile(**dict(EMPTY,vocal_presence="prominent",evidence={"vocal_presence":["track"]}))
    assert voice.supported({"vocal_credit":True},{}).vocal_presence is None
    assert voice.supported({"vocal_credit":True,"vocal_roles":["lead vocals"]},{}).vocal_presence == "prominent"


def test_require_web_and_file_sources(tmp_path, monkeypatch):
    key = str(uuid4())
    incoming = tmp_path/"in"
    fixture(incoming, key)
    args = SimpleNamespace(exports=incoming, out=tmp_path/"out", mbid=None, db_context=False,
                           web_results=None, require_web=True, web_search="lite", import_db=False,
                           limit=1, all=False, force=False, apply=True, retries=0)
    monkeypatch.setattr(job,"ENV",tmp_path/".env")
    monkeypatch.setenv("TOKENHUB_API_KEY","test")
    monkeypatch.setenv("TOKENHUB_REGION","guangzhou")
    monkeypatch.setattr(hub,"search",lambda *a: ({},{"total_tokens":123}))
    monkeypatch.setattr(hub,"generate",lambda *a: pytest.fail("must stop before generation"))
    with pytest.raises(hub.ServiceError,match="未取得网页摘要"):
        job.run(args)
    assert not args.out.exists()
    args.web_search = None
    args.web_results = tmp_path/"evidence.json"
    args.web_results.write_text(json.dumps({"recording_mbid":key,"search_results":[
        {"url":"https://example.com/track","name":"Review","snippet":"105 BPM"},
        {"url":"file:///private","snippet":"ignored"}]}))
    args.mbid = uuid4()
    with pytest.raises(ValueError,match="不匹配"):
        job.run(args)
    args.mbid = None
    def generate(*args):
        assert list(args[-1]) == ["w1"]
        return hub.Profile(**dict(EMPTY,tempo_band="medium",evidence={"tempo_band":["w1"]})), {}
    monkeypatch.setattr(hub,"generate",generate)
    assert job.run(args) == job.run(args) == 0
    record = json.loads(next(args.out.rglob("*.json")).read_text(encoding="utf8"))
    assert record["search"]["mode"] == "provided"
    assert record["search"]["model"] is None and record["search"]["used_fields"] == ["tempo_band"]


def test_compact_context():
    song = dict(title="曲名", albums=["A", "B"], source_edition={"title": "别名"},
                lyrics="开" + "x"*600 + "尾", album_description="别的歌和巡演消息",
                artist_genres=["rock"], release_group_genres=["pop"])
    compact = hub.compact_song(song)
    assert compact == {"title": "曲名", "albums": ["A"], "lyrics": "开" + "x"*238 + "…" + "x"*119 + "尾"}
    song["album_description"] = "A"*300 + "《别名》" + "B"*500
    desc = hub.compact_song(song)["album_description"]
    assert "《别名》" in desc and len(desc) == 220
    query = hub.search_payload(compact, "test", "lite")
    assert "一次" in query["messages"][0]["content"] and "引用" in query["messages"][0]["content"]
    assert "曲名" in query["messages"][1]["content"] and query["max_tokens"] == 320
    assert hub.payload("test", compact)["max_tokens"] == 640


def test_short_ranked_sources():
    rows = [dict(url=f"https://example.org/{i}", name="z"*120, snippet=f"unrelated {i}") for i in range(6)]
    best = dict(url="https://example.org/song", name="曲名", snippet="x "*200 + "105 BPM energy " + "y"*600)
    rows.extend([best, dict(best, snippet="duplicate link"), dict(best, url="https://example.org/copy")])
    web = hub.web_sources(rows, "歌手《曲名》")
    assert list(web) == ["w1", "w2", "w3"] and web["w1"]["url"] == best["url"]
    assert "105 BPM" in web["w1"]["snippet"]
    assert all(len(v["name"]) <= 80 and len(v["snippet"]) <= 360 for v in web.values())
    assert len({v["url"] for v in web.values()}) == len({v["snippet"] for v in web.values()}) == 3


def test_recover_valid_fields_only():
    raw = dict(EMPTY, energy=8, groove="strong", moods=["tense"], themes=["life", "life", "fake", "youth"],
               evidence={"energy": ["w1"], "groove": ["w9"], "moods": ["lyrics"], "themes": "lyrics"})
    result = hub.parse_profile("```json\n" + json.dumps(raw) + "\n```", {"lyrics": "text"}, {"w1": {}}, {})
    assert result.excluded == ["energy", "groove", "moods"]
    assert result.themes == ["life", "youth"] and result.evidence == {"themes": ["lyrics"]}
    assert hub.Profile.model_validate(result.model_dump()).verify({"lyrics": "text"}, {}).basis == "documented"
    assert hub.parse_profile(json.dumps(EMPTY), {}, {}, {}).basis == "unknown"
    with pytest.raises(hub.OutputError):
        hub.parse_profile(json.dumps(raw), {}, {}, {})


@pytest.mark.parametrize("budget,token_budget,calls", [(1, None, 2), (1, None, None), (None, 105, 1)])
def test_failed_usage_and_budget_stop(tmp_path, monkeypatch, capsys, budget, token_budget, calls):
    args = SimpleNamespace(exports=tmp_path, out=tmp_path/"out", mbid=None, db_context=False,
                           web_results=None, require_web=False, web_search="lite", import_db=False,
                           limit=2, all=False, force=False, apply=True, retries=0,
                           search_budget=budget, token_budget=token_budget)
    songs = {str(uuid4()): {"title": title} for title in ("one", "two")}
    monkeypatch.setattr(job, "read_exports", lambda root: (songs, job.Counter()))
    monkeypatch.setattr(job, "ENV", tmp_path/".env")
    monkeypatch.setenv("TOKENHUB_API_KEY", "test")
    monkeypatch.setenv("TOKENHUB_REGION", "guangzhou")
    posts = []

    def post(self, url, **kwargs):
        searching = "web_search_options" in kwargs["json"]
        posts.append(searching)
        usage = {"prompt_tokens": 90, "completion_tokens": 10} if searching else {"total_tokens": 6}
        if searching and calls is not None:
            usage["tool_usage"] = {"web_search_call": calls}
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop",
            "message": {"content": "bad-response-secret"}}], "usage": usage})

    monkeypatch.setattr(httpx.Client, "post", post)
    assert job.run(args) == 1 and posts == [True, False] and not args.out.exists()
    out, err = capsys.readouterr()[:2]
    assert "已报告 token 106" in out and "未完成 1" in out and "标注内容不是完整 JSON" in err
    assert "bad-response-secret" not in err + out


def test_prior_cache_requires_identical_context(tmp_path):
    song = dict(title="Song", lyrics="text", recording_tags=["pop"])
    key, old = str(uuid4()), "a"*64
    record = dict(recording_mbid=key, provider="tokenhub", model="model", version=hub.VERSION,
                  input_hash=old, generated_at=datetime.now(timezone.utc).isoformat(),
                  profile=dict(VALID, basis="documented"), search=dict(mode="lite", model="s", references={}))
    job.write_file(tmp_path/key/(old+".json"), record)
    data = json.dumps([key, song, "model", "s", "lite"], ensure_ascii=False, sort_keys=True)
    prior = {hashlib.sha256(data.encode()).hexdigest(): old}
    assert job.previous_result(tmp_path, prior, key, song, "model", "s", "lite") == record
    assert not job.previous_result(tmp_path, prior, key, dict(song, lyrics="diff"), "model", "s", "lite")
