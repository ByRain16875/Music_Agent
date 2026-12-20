"""Export a portable, catalog-only snapshot from PostgreSQL and the cover cache."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from zipfile import ZipFile, ZIP_DEFLATED

if __package__:
    from .common import EXPORTS, cli, inside, write_file
else:
    from common import EXPORTS, cli, inside, write_file

from app import covers


def rows(db, query):
    return [row[0] for row in db.execute("SELECT to_jsonb(t) FROM (" + query + ") t")]


def musicbrainz(db):
    """Reconstruct the public MusicBrainz fields consumed by import_catalog."""
    artists = {}
    for a in rows(db, 'SELECT id,mbid,name,sort_name AS "sort-name",artist_type AS type,country,description FROM catalog.artists'):
        artists[a.pop("id")] = a
        a["id"] = a.pop("mbid")
    for a in rows(db, """SELECT artist_id,name,locale,sort_name AS "sort-name",alias_type AS type,is_primary AS "primary"
                          FROM catalog.artist_aliases ORDER BY name,locale"""):
        artists[a.pop("artist_id")].setdefault("aliases", []).append(a)

    def credits(kind):
        result = defaultdict(list)
        for key, artist, name, join in db.execute(
                f"SELECT {kind}_id,artist_id,credited_name,join_phrase FROM catalog.{kind}_artists ORDER BY position"):
            result[str(key)].append({"artist": artists[str(artist)], "name": name, "joinphrase": join})
        return result

    groups = {}
    for group in rows(db, """SELECT id,mbid,title,primary_type AS "primary-type",secondary_types AS "secondary-types",
                              first_release_date AS "first-release-date",description FROM catalog.release_groups"""):
        groups[group.pop("id")] = group
        group["id"] = group.pop("mbid")
    releases = {}
    signed = credits("release")
    for album in rows(db, """SELECT id,mbid,group_id,title,status,country,release_date AS date,
                              release_events AS "release-events",track_count AS "track-count" FROM catalog.releases"""):
        key = album.pop("id")
        album["id"] = album.pop("mbid")
        album["artist-credit"] = signed[key]
        album["release-group"] = groups.get(album.pop("group_id"))
        releases[key] = album
    recordings = {}
    signed = credits("recording")
    for song in rows(db, """SELECT id,mbid,title,disambiguation,duration_ms AS length,is_video AS video,
                             first_release_date AS "first-release-date",fetched_at AS _catalog_fetched_at
                             FROM catalog.recordings ORDER BY mbid"""):
        key = song.pop("id")
        song["id"] = song.pop("mbid")
        song["artist-credit"] = signed[key]
        song["releases"] = []
        recordings[key] = song
    for rid, code in db.execute("SELECT recording_id,isrc FROM catalog.recording_isrcs ORDER BY isrc"):
        recordings[str(rid)].setdefault("isrcs", []).append(code)
    for rid, name, votes in db.execute("SELECT recording_id,name,votes FROM catalog.recording_tags ORDER BY name"):
        recordings[str(rid)].setdefault("tags", []).append(dict(name=name, count=votes))
    for track in rows(db, """SELECT t.recording_id,t.mbid AS id,t.position,t.number,t.title,t.duration_ms AS length,
                              m.release_id,m.mbid AS disc,m.position AS disc_number,m.format,m.track_count
                              FROM catalog.release_tracks t JOIN catalog.media m ON t.medium_id=m.id
                              ORDER BY t.mbid"""):
        song = recordings[track.pop("recording_id")]
        album = releases[track.pop("release_id")]
        medium = {"id": track.pop("disc"), "position": track.pop("disc_number"), "format": track.pop("format"),
                  "track-count": track.pop("track_count"), "track": [track]}
        song["releases"].append(dict(album, media=[medium]))
    return list(recordings.values())


def documents(db):
    stamp = datetime.now(timezone.utc).isoformat()
    songs = musicbrainz(db)
    tracks = rows(db, """SELECT original_id AS "originalId",encrypted_id AS "encryptedId",title,artist_credits,
                          album,duration_ms,isrc,visible,fetched_at AS _catalog_fetched_at
                          FROM catalog.source_tracks WHERE provider='netease' ORDER BY original_id""")
    if db.execute("SELECT 1 FROM catalog.source_tracks WHERE provider <> 'netease' LIMIT 1").fetchone():
        raise ValueError("发现尚未支持的音源平台，停止导出以免遗漏")
    if not songs and not tracks:
        raise ValueError("曲库为空，保留已有导出")
    # A recording snapshot has no place for unattached directory objects.
    # Refuse an incomplete hand-off instead of silently dropping them.
    if db.execute("""
        SELECT 1 FROM catalog.artists a WHERE NOT EXISTS
            (SELECT FROM catalog.recording_artists x WHERE x.artist_id=a.id)
            AND NOT EXISTS (SELECT FROM catalog.release_artists x WHERE x.artist_id=a.id)
        UNION ALL SELECT 1 FROM catalog.release_groups g WHERE NOT EXISTS
            (SELECT FROM catalog.releases e WHERE e.group_id=g.id)
        UNION ALL SELECT 1 FROM catalog.releases e WHERE NOT EXISTS
            (SELECT FROM catalog.media m WHERE m.release_id=e.id)
        UNION ALL SELECT 1 FROM catalog.media m WHERE NOT EXISTS
            (SELECT FROM catalog.release_tracks t WHERE t.medium_id=m.id)
        LIMIT 1
    """).fetchone():
        raise ValueError("存在未关联曲目的艺人、发行组、发行版或盘，请先检查目录关系")
    yield "catalog/musicbrainz_catalog.json", dict(provider="musicbrainz", fetched_at=stamp, count=len(songs),
                                                   raw_response={"recordings": songs})
    yield "catalog/netease_catalog.json", dict(provider="netease", fetched_at=stamp, count=len(tracks), tracks=tracks)
    yield "extra/matches.json", rows(db, """SELECT r.mbid,s.provider,s.original_id,m.status,m.method,m.reason,m.reviewed_at
            FROM catalog.source_matches m JOIN catalog.recordings r ON m.recording_id=r.id
            JOIN catalog.source_tracks s ON m.source_id=s.id ORDER BY r.mbid,s.original_id""")
    yield "extra/releases.json", rows(db, "SELECT mbid,cover_url FROM catalog.releases WHERE cover_url IS NOT NULL ORDER BY mbid")
    yield "extra/metadata.json", rows(db, """SELECT provider,kind,mbid,data,fetched_at FROM catalog.entity_metadata
                                             ORDER BY provider,kind,mbid""")
    yield "extra/popularity.json", rows(db, """SELECT kind,mbid,listeners,listens,fetched_at FROM catalog.listenbrainz_popularity
                                              ORDER BY kind,mbid,day""")
    yield "extra/albums.json", rows(db, "SELECT * FROM catalog.netease_albums ORDER BY original_id")
    yield "lyrics/lyrics.json", rows(db, """SELECT s.provider,s.original_id,l.lyric,l.trans_lyric,l.txt_lyric,
            l.roma_lyric,l.no_lyric,l.pure_music,l.fetched_at FROM catalog.source_lyrics l
            JOIN catalog.source_tracks s ON l.source_id=s.id ORDER BY s.provider,s.original_id""")
    profiles = []
    if db.execute("SELECT to_regclass('catalog.recording_profiles')").fetchone()[0]:
        profiles = rows(db, """SELECT mbid AS recording_mbid, 'tokenhub' AS provider, model,version,input_hash,
                              generated_at,profile,coalesce(to_jsonb(p)->'search_info','{}') AS search
                              FROM catalog.recording_profiles p ORDER BY mbid,model,version""")
    yield "generated/recording_profiles.json", profiles


def pictures(db, root, cache):
    urls = db.execute("""
        SELECT cover_url FROM catalog.releases
        UNION SELECT 'https://coverartarchive.org/release/' || mbid || '/front-250' FROM catalog.releases
        UNION SELECT 'https://coverartarchive.org/release-group/' || mbid || '/front-250' FROM catalog.release_groups
        UNION SELECT album->>'cover_url' FROM catalog.source_tracks
        UNION SELECT cover_url FROM catalog.netease_albums ORDER BY 1
    """)
    count = 0
    for (url,) in urls:
        if not url:
            continue
        key = sha256(url.encode()).hexdigest()
        path = cache / key
        if path.is_symlink() or not path.is_file() or path.stat().st_size > covers.LIMIT:
            continue
        data = path.read_bytes()
        if not covers.image_type(data):
            continue
        target = inside(root, "pics/" + key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        count += 1
        yield "pics/" + key, sha256(data).hexdigest()
    print(f"已导出 {count} 张本地有效封面")


def archive(root, files):
    """Only share files from this run, never .env, sessions, raw probes or partials."""
    target = inside(root, "music_catalog.zip")
    with NamedTemporaryFile(dir=root, delete=False) as handle:
        tmp = Path(handle.name)
    try:
        with ZipFile(tmp, "w", compression=ZIP_DEFLATED) as bundle:
            for name in [*files, "extra/manifest.json"]:
                bundle.write(inside(root, name), "exports/" + name)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    print("离线迁移包", target)


def include_profiles(root, mbids, files):
    folder = Path("generated/song_profiles/scene-v2")
    for src in sorted(inside(EXPORTS, folder).glob("*/*.json")):
        if src.parent.name not in mbids or not re.fullmatch("[a-f0-9]{64}", src.stem):
            continue
        name = src.relative_to(EXPORTS).as_posix()
        data = inside(EXPORTS, name).read_bytes()
        doc = json.loads(data)
        if (doc["recording_mbid"] != src.parent.name or doc["input_hash"] != src.stem
                or doc["version"] != "scene-v2" or doc["provider"] != "tokenhub"):
            raise ValueError(f"标注文件标识不匹配 {name}")
        dest = inside(root, name)
        if dest.resolve() != src.resolve():
            if dest.exists() and dest.read_bytes() != data:
                raise ValueError(f"目标目录已有不同标注 {name}，请换用空目录")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        files[name] = sha256(data).hexdigest()


def export_data(db, root, cache=covers.ROOT, *, zip_file=False):
    files = {}
    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        mbids = {item[0] for item in db.execute("SELECT mbid::text FROM catalog.recordings")}
        for name, doc in documents(db):
            path = inside(root, name)
            write_file(path, doc)
            files[name] = sha256(path.read_bytes()).hexdigest()
            print(name, doc["count"] if isinstance(doc, dict) else len(doc))
        files.update(pictures(db, root, cache))
    include_profiles(root, mbids, files)
    print("本地标注文件", sum(p.startswith("generated/song_profiles/") for p in files))
    write_file(inside(root, "extra/manifest.json"), {"version": 1, "files": files})
    if zip_file:
        archive(root, files)
    print("导出完成", root)


def main(db):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exports", type=Path, default=EXPORTS)
    parser.add_argument("--zip", action="store_true", help="只打包本次导出的文件")
    args = parser.parse_args()
    export_data(db, args.exports.resolve(), zip_file=args.zip)


if __name__ == "__main__":
    cli(main)
