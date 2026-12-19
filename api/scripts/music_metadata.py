"""Provider adapters for public music metadata. No user or listening-history endpoints."""
import re
import subprocess
import time
from uuid import UUID

import httpx

if __package__:
    from . import probe_musicbrainz as mb, probe_netease as ncm
    from .probe_export import album_cover, public_entity
else:
    import probe_musicbrainz as mb
    import probe_netease as ncm
    from probe_export import album_cover, public_entity


INCLUDES = {
    "artist": "aliases genres tags url-rels artist-rels",
    "recording": "aliases genres tags artist-rels work-rels work-level-rels url-rels isrcs",
    "release_group": "aliases genres tags url-rels",
    "release": "labels url-rels release-groups",
}
LB = "https://api.listenbrainz.org/1/"
WD = "https://www.wikidata.org/w/api.php"
# Genre, instrument, occupation, label, membership, origin, image, official site,
# languages, dates and MusicBrainz external IDs. Extract values, not editor histories.
PROPERTIES = {
    "P31", "P136", "P1303", "P106", "P264", "P463", "P527", "P495", "P27", "P18",
    "P856", "P407", "P364", "P571", "P576", "P577", "P434", "P436", "P4404", "P5813",
    "P175", "P86", "P676", "P162", "P740", "P1728", "P1953",
}


def select(obj, fields):
    return {key: obj[key] for key in fields.split() if obj.get(key) is not None}


def objects(items):
    if not isinstance(items, list) or not all(isinstance(v, dict) for v in items):
        raise ValueError("预期对象数组")
    return items


def normalize_tags(tags, genres=()):
    by_name = {g["name"]: g["id"] for g in genres}
    result = []
    for item in objects(tags):
        name = item.get("tag") or item.get("name")
        votes = item.get("count")
        if not isinstance(name, str) or not name.strip() or type(votes) is not int:
            raise ValueError("无效标签")
        row = dict(name=name.strip(), votes=votes)
        for field, value in (("genre_mbid", item.get("genre_mbid") or by_name.get(name)),
                             ("artist_mbid", item.get("artist_mbid"))):
            if value:
                row[field] = str(UUID(value))
        result.append(row)
    return result


def aliases(data):
    return [select(a, "name locale type primary sort-name") for a in objects(data.get("aliases", []))
            if isinstance(a.get("name"), str) and a["name"].strip()]


def relations(rows, nested=False):
    result = []
    for item in objects(rows):
        kind = item["target-type"]
        if kind not in {"artist", "url", "work"}:
            continue
        target = item[kind]
        link = select(item, "type direction begin end ended attributes source-credit target-credit")
        link["target"] = kind
        link["entity"] = select(target, "id name title type resource language languages iswcs disambiguation")
        if kind == "work" and not nested:
            link["credits"] = relations(target.get("relations", []), nested=True)
        result.append(link)
    return result


def musicbrainz(kind, key):
    url = mb.BASE + kind.replace("_", "-") + "/" + key
    response = mb.request({"fmt": "json", "inc": INCLUDES[kind]}, 1.2, 2, url)
    response.raise_for_status()
    obj = response.json()
    if obj.get("id") != key or not (obj.get("name") or obj.get("title")):
        raise ValueError("MusicBrainz 实体不匹配")
    data = select(obj, "name title sort-name disambiguation type country area begin-area end-area "
                       "life-span first-release-date isrcs video length primary-type secondary-types "
                       "barcode packaging text-representation label-info date status cover-art-archive")
    data["relations"] = relations(obj["relations"])
    if kind != "release":
        data["tags"] = normalize_tags(obj["tags"], objects(obj["genres"]))
        data["aliases"] = aliases(obj)
    else:
        data["release_group_mbid"] = obj["release-group"]["id"]
    return data


def wikidata_ids(data):
    ids = set()
    for link in data.get("relations", []):
        if link.get("type") == "wikidata" and link.get("target") == "url":
            match = re.fullmatch(r"https?://(?:www\.)?wikidata\.org/(?:wiki|entity)/(Q[1-9]\d*)",
                                 link["entity"].get("resource", ""))
            if match:
                ids.add(match[1])
    return sorted(ids)


def request(client, url, *, params=None, body=None):
    for attempt in range(3):
        try:
            response = client.request("POST" if body else "GET", url, params=params, json=body)
        except httpx.TransportError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
            continue
        if response.status_code not in (429, 502, 503, 504) or attempt == 2:
            response.raise_for_status()
            return response.json()
        delay = max(2 ** attempt, mb.retry_after(response.headers.get("Retry-After", "")))
        if delay > 60:
            response.raise_for_status()
        time.sleep(delay)


def wikidata(client, qids):
    result = request(client, WD, params={
        "action": "wbgetentities", "format": "json", "ids": "|".join(sorted(set(qids))),
        "languages": "zh|zh-hans|zh-hant|en|ja|ko", "sitefilter": "zhwiki|enwiki|jawiki|kowiki",
        "props": "labels|descriptions|aliases|claims|sitelinks", "maxlag": 5,
    })
    entities = result["entities"]
    output = {}
    for qid in sorted(set(qids)):
        obj = entities.get(qid) or {}
        canonical = obj.get("id")
        if "missing" in obj or obj.get("type") != "item" or not isinstance(obj.get("claims"), dict):
            continue
        if canonical != qid and (not re.fullmatch(r"Q[1-9]\d*", canonical or "")
                                 or obj.get("redirects") != {"from": qid, "to": canonical}):
            continue
        data = select(obj, "id labels descriptions aliases sitelinks")
        claims = {}
        for prop, statements in obj["claims"].items():
            if prop not in PROPERTIES:
                continue
            values = [s["mainsnak"]["datavalue"]["value"] for s in statements
                      if s.get("rank") != "deprecated" and s["mainsnak"].get("snaktype") == "value"]
            if values:
                claims[prop] = values
        data["claims"] = claims
        output[qid] = data
    # Only resolve categorical claims. Following every band member or credit can
    # turn one album lookup into hundreds of unrelated person lookups.
    refs = {}
    for qid, doc in output.items():
        refs[qid] = {v["id"] for prop in ("P136", "P1303", "P495", "P27", "P407", "P364", "P106")
                     for v in doc["claims"].get(prop, [])
                     if isinstance(v, dict) and re.fullmatch(r"Q[1-9]\d*", v.get("id", ""))}
    keys = sorted(set().union(*refs.values()))
    labels = {}
    for start in range(0, len(keys), 50):
        time.sleep(1)
        result = request(client, WD, params={
            "action": "wbgetentities", "format": "json", "ids": "|".join(keys[start:start+50]),
            "props": "labels", "languages": "zh|zh-hans|en", "maxlag": 5,
        })
        for key, entity in result["entities"].items():
            if entity.get("labels"):
                labels[key] = {lang: v["value"] for lang, v in entity["labels"].items()}
    for qid, ids in refs.items():
        output[qid]["claim_labels"] = {key: labels[key] for key in ids if key in labels}
    return output


def resolve_wikidata(kind, mbid, qids, docs):
    """Require an unambiguous reverse match for redirects or multiple links."""
    prop = {"artist": "P434", "release_group": "P436", "recording": "P4404", "release": "P5813"}[kind]
    matches = {}
    for qid in qids:
        doc = docs.get(qid)
        if not doc:
            continue
        reverse = doc["claims"].get(prop, [])
        if mbid in reverse or (not reverse and len(qids) == 1 and doc["id"] == qid):
            matches[doc["id"]] = doc
    if len(matches) != 1:
        return None
    return dict(next(iter(matches.values())), source_qids=qids)


def listenbrainz(client, kind, ids):
    result = request(client, LB + "metadata/" + kind + "/", params={
        kind + "_mbids": ",".join(ids),
        "inc": "artist tag release" if kind == "recording" else "artist tag",
    })
    if set(result) != set(ids):
        raise ValueError("ListenBrainz 元数据 ID 集合不符")
    output = {}
    for key in ids:
        obj = result[key]
        info = obj[kind]
        if not info.get("name"):
            raise ValueError("ListenBrainz 元数据为空")
        tags = obj["tag"]
        # Release groups for a recording may differ from the local edition.
        data = {kind: info, "tags": normalize_tags(tags[kind])}
        if kind == "recording":
            data.update(select(obj, "release artist"))
            data["artist_tags"] = normalize_tags(tags["artist"])
            if any("artist_mbid" not in t for t in data["artist_tags"]):
                raise ValueError("缺少艺人 MBID")
        output[key] = data
    return output


def popularity(client, kind, ids):
    field = kind + "_mbid"
    rows = request(client, LB + "popularity/" + kind.replace("_", "-"), body={field + "s": ids})
    output = {}
    for row in objects(rows):
        counts = (row["total_user_count"], row["total_listen_count"])
        if any(n is not None and (type(n) is not int or n < 0) for n in counts):
            raise ValueError("无效热度")
        output[row[field]] = dict(listeners=counts[0], listens=counts[1])
    if len(rows) != len(ids) or set(output) != set(ids):
        raise ValueError("ListenBrainz 热度 ID 集合不符")
    return output


def default_cli(stage, *command):
    """Only selected explicitly. Use the normal CLI home without reconfiguring it."""
    proc = subprocess.run(["node", ncm.cli_path(), *command], capture_output=True,
                          encoding="utf-8", errors="replace", timeout=30)
    if proc.returncode:
        ncm.check_error(proc.stdout + proc.stderr, stage, True)
    return ncm.response_json(proc.stdout, stage)


def netease(run, original, encrypted):
    out = run("专辑详情", "album", "get", "--albumId", encrypted, "--descFlag", "true",
              "--output", "json")
    obj = out["data"]
    if (str(obj["originalId"]) != original or obj["id"].upper() != encrypted.upper()
            or not obj["name"].strip()):
        raise ValueError("网易云专辑 ID 或名称异常")
    fields = {"name": "name", "language": "language", "company": "company", "genre": "genre",
              "transName": "translated_name", "aliaName": "alias", "briefDesc": "brief_description",
              "description": "description"}
    data = {column: (obj.get(key) or "").strip() or None for key, column in fields.items()}
    stamp = obj.get("publishTime")
    if stamp is not None and type(stamp) is not int:
        raise ValueError("无效发行时间")
    # Never store subed, extMap, or the raw user-specific CLI response.
    return dict(data, original_id=original, encrypted_id=encrypted.upper(), publish_time_ms=stamp,
                artists=[public_entity(a) for a in objects(obj["artists"])], cover_url=album_cover(obj))
