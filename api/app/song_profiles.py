"""Account-private evidence. A revision also pins the input authorized for a queued job."""
from collections import Counter

from psycopg.types.json import Jsonb

from .accounts import database
from .playlist_model import missing


def sync(scope, songs):
    inputs = [{"external_id": key, "identity_data": {k: value[k] for k in ("title", "artist", "album")},
               "local_tags": value["details"], "state": "pending" if missing(value["details"]) else "completed"}
              for key, value in songs.items()]
    with database() as db:
        db.execute("""INSERT INTO accounts.song_profiles AS p
                (user_id,provider,external_id,identity_data,local_tags,state)
            SELECT %s,'netease',s.* FROM jsonb_to_recordset(%s) AS s(
                external_id text,identity_data jsonb,local_tags jsonb,state text)
            ORDER BY external_id
            ON CONFLICT (user_id,provider,external_id) DO UPDATE SET
                identity_data=excluded.identity_data,local_tags=excluded.local_tags,
                local_updated_at=now(),updated_at=now(),revision=gen_random_uuid(),
                model_tags=CASE WHEN p.identity_data=excluded.identity_data THEN p.model_tags ELSE '{}' END,
                state=CASE WHEN p.identity_data=excluded.identity_data AND p.model_tags<>'{}'
                    THEN 'completed' ELSE excluded.state END,attempts=0,claim=NULL,lease_until=NULL
            WHERE p.identity_data<>excluded.identity_data OR p.local_tags<>excluded.local_tags""",
                   (scope, Jsonb(inputs)))
        db.execute("""UPDATE accounts.song_profiles SET state='failed',claim=NULL,lease_until=NULL,updated_at=now()
            WHERE user_id=%s AND provider='netease' AND external_id=ANY(%s) AND state='processing'
            AND lease_until < now()""", (scope, list(songs)))
        rows = db.execute("""SELECT external_id,model_tags,state,local_updated_at
            FROM accounts.song_profiles WHERE user_id=%s AND provider='netease' AND external_id=ANY(%s)""",
                          (scope, list(songs)))
        for row in rows:
            song = songs[row["external_id"]]
            song["state"] = row["state"]
            for tag in song["details"].values():
                tag["updated_at"] = row["local_updated_at"].isoformat()
            for field in missing(song["details"]):
                tag = row["model_tags"].get(field)
                if tag:
                    song[field] = tag["values"]
                    song["sources"][field] = tag["source"]
                    song["details"][field] = tag


def status(songs, config):
    counts = Counter(song["state"] for song in songs.values())
    return {"configured": bool(config.url), "provider": config.provider, "name": config.model,
            "remaining": counts["pending"], "notice": config.notice, "unique": len(songs),
            "counts": {key: counts[key] for key in ("pending", "processing", "completed", "unknown", "failed")}}
