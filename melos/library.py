"""Incremental, read-only local-library import and paginated browsing.

Source credits remain credits. Neither a folder nor a SoundCloud uploader is
silently asserted to be a performer, a like, or proof of cultural relatedness.
"""

from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from pathlib import Path
import os
import re

import mutagen
import sqlalchemy as sa

from scripts.inventory_audio import AUDIO_SUFFIXES, file_hash, provenance_links
from .catalog import assets, entities, evidence, features, feature_sets, library_files, links, now, stable_id


def paths_in(root):
    for directory, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not (Path(directory) / d).is_symlink())
        for name in sorted(names):
            path = Path(directory) / name
            if path.suffix.lower() in AUDIO_SUFFIXES and not path.is_symlink():
                yield path


def inspect(path, root):
    before = path.stat()
    audio = mutagen.File(path, easy=True)
    if audio is None or not getattr(audio.info, "length", 0):
        raise ValueError("No readable audio metadata")
    tags = {}
    for key, values in (audio.tags or {}).items():
        if hasattr(values, "FrameID"):
            # WAV may return raw ID3 even with easy=True. Never stringify
            # embedded artwork or mistake binary frames for artist credits.
            mapped = {"TIT2":"title", "TPE1":"artist", "TALB":"album", "TDRC":"date", "TCON":"genre"}.get(values.FrameID)
            if mapped:
                tags[mapped] = [str(v) for v in getattr(values,"text",[])]
        elif isinstance(values,(list,tuple)):
            tags[str(key)] = [str(v) for v in values if isinstance(v,(str,int,float))]
    raw = mutagen.File(path)
    # ID3 frames expose FrameID; MP4/other containers have a different tag shape.
    frames = {k:v for k,v in (raw.tags or {}).items() if hasattr(v, "FrameID")}
    sha = file_hash(path)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError("File changed while scanning; retry when the download finishes")
    return {"relative_path": str(path.relative_to(root)), "bytes": before.st_size,
            "mtime_ns": str(before.st_mtime_ns), "sha256": sha, "tags": tags,
            "duration_seconds": float(audio.info.length), "sample_rate": getattr(audio.info, "sample_rate", None),
            "source_links": provenance_links(frames), "source_unchanged": True, "metadata_status": "read"}


def scan_library(cat, root, progress=None, cancelled=None, workers=4):
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("That music folder does not exist or is not readable")
    if not 1 <= workers <= 8:
        raise ValueError("Use between one and eight scanner workers")
    paths = list(paths_in(root))
    previous = {row["relative_path"]: row for row in cat.rows(library_files, root=str(root))}
    known_entities = {row["id"] for row in cat.execute(sa.select(entities.c.id))}
    known_assets = {row["id"]: row for row in cat.rows(assets)}
    report = {"stage": "scan", "root": str(root), "total": len(paths), "completed": 0,
              "imported": 0, "cached": 0, "failed": 0, "missing": 0, "started_at": now()}
    seen = {str(path.relative_to(root)) for path in paths}

    def task(path):
        if cancelled and cancelled():
            return path, None, "cancelled"
        try:
            stat = path.stat()
            old = previous.get(str(path.relative_to(root)))
            if old and old["status"] == "ready" and old["size"] == stat.st_size and old["mtime_ns"] == str(stat.st_mtime_ns):
                return path, old["data"], "cached"
            return path, inspect(path, root), "imported"
        except Exception as exc:
            return path, None, f"{type(exc).__name__}: {str(exc)[:200]}"

    def entity(kind, namespace, key, name, data):
        item_id = stable_id(kind, namespace, str(key))
        if item_id not in known_entities:
            cat.execute(entities.insert().values(id=item_id, kind=kind, namespace=namespace, external_key=str(key),
                                               name=name, data=data, created_at=now()))
            known_entities.add(item_id)
        return item_id

    # map yields deterministic source ordering; every batch commits independently.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        batch = []
        def commit(rows):
            with cat.transaction():
                for path, row, state in rows:
                    relative = str(path.relative_to(root))
                    file_id = stable_id(str(root), relative)
                    if state == "cached" and row["sha256"] in known_assets and Path(known_assets[row["sha256"]]["path"]).is_file() and known_assets[row["sha256"]].get("data",{}).get("availability") != "unavailable":
                        report["completed"] += 1
                        report["cached"] += 1
                        continue
                    if row is not None:
                        tags = row.get("tags", {})
                        title = (tags.get("title") or [path.stem])[0]
                        year = re.match(r"(19\d\d|20\d\d)", (tags.get("date") or [""])[0])
                        rec = entity("recording", "local_asset", row["sha256"], title,
                                     {"raw_tags": tags, "source_year": int(year[0]) if year else None,
                                      "release_year": None, "date_status":"unreviewed local date tag; may be upload date",
                                      "version_status": "local file; performer unreviewed"})
                        if row["sha256"] not in known_assets:
                            cat.execute(assets.insert().values(id=row["sha256"], recording_id=rec,
                                        sha256=row["sha256"], path=str(path), data=row))
                            known_assets[row["sha256"]] = {"path": str(path), "recording_id": rec, "data":row}
                        elif not Path(known_assets[row["sha256"]]["path"]).is_file() or known_assets[row["sha256"]].get("data",{}).get("availability") == "unavailable":
                            updated_data = {**row,"availability":"ready"}
                            cat.execute(assets.update().where(assets.c.id == row["sha256"]).values(path=str(path), data=updated_data))
                            known_assets[row["sha256"]].update(path=str(path),data=updated_data)
                        if state == "imported" or relative not in previous:
                            ev = cat.observe("local_library", str(path), row)
                            for raw_credit in tags.get("artist", []):
                                credit = entity("credit", "local_tag", raw_credit, raw_credit, {})
                                # Use the catalog validator; only one lookup per new credit edge.
                                cat.relate(rec, credit, "credited_to", ev, data={"role": "unreviewed source credit; may be uploader"})
                        values = {"root": str(root), "relative_path": relative, "asset_id": row["sha256"],
                                  "size": row["bytes"], "mtime_ns": row["mtime_ns"], "status": "ready",
                                  "error": None, "data": row, "updated_at": now()}
                    else:
                        stat = path.stat() if path.exists() else None
                        values = {"root": str(root), "relative_path": relative, "asset_id": None,
                                  "size": stat.st_size if stat else 0, "mtime_ns": str(stat.st_mtime_ns) if stat else "0",
                                  "status": "failed", "error": state, "data": {}, "updated_at": now()}
                    if relative in previous:
                        cat.execute(library_files.update().where(library_files.c.id == file_id).values(**values))
                    else:
                        cat.execute(library_files.insert().values(id=file_id, **values))
                    report["completed"] += 1
                    report[state if state in {"cached", "imported"} else "failed"] += 1
            if progress:
                progress(dict(report))
        for path, row, state in pool.map(task, paths):
            if state == "cancelled" or (cancelled and cancelled()):
                break
            batch.append((path, row, state))
            if len(batch) >= 64:
                commit(batch); batch.clear()
        if batch:
            commit(batch)
    if not cancelled or not cancelled():
        with cat.transaction():
            for relative, old in previous.items():
                if relative not in seen:
                    cat.execute(library_files.update().where(library_files.c.id == old["id"]).values(status="missing", updated_at=now()))
                    report["missing"] += 1
        # Relocations and duplicates can supply another valid copy. An edited
        # file must never play under its previous content hash or embedding.
        locations = {}
        for item in cat.execute(sa.select(library_files.c.asset_id,library_files.c.root,library_files.c.relative_path)
                                 .where(library_files.c.status=="ready")):
            locations.setdefault(item["asset_id"],[]).append(str(Path(item["root"])/item["relative_path"]))
        with cat.transaction():
            for asset_id, asset in known_assets.items():
                if not Path(asset["path"]).is_relative_to(root):
                    continue
                copies = locations.get(asset_id,[])
                if asset["path"] not in copies:
                    if copies:
                        stat = Path(copies[0]).stat()
                        cat.execute(assets.update().where(assets.c.id==asset_id).values(path=copies[0],data={
                            **asset.get("data",{}),"availability":"ready","bytes":stat.st_size,"mtime_ns":str(stat.st_mtime_ns)}))
                    else:
                        cat.execute(assets.update().where(assets.c.id==asset_id).values(data={**asset.get("data",{}),"availability":"unavailable"}))
    report["finished_at"] = now()
    if progress:
        progress(dict(report))
    return report


def browse(cat, q="", offset=0, limit=40, encoded=None, backend="clap", recording_id=None):
    if not 1 <= limit <= 100 or offset < 0 or len(q) > 500:
        raise ValueError("Use a page size of 1–100 and a nonnegative offset")
    # Query in SQL: a 35,000-track collection never becomes a giant HTML select.
    statement = sa.select(assets, entities.c.name, entities.c.data.label("entity_data")).join(entities, assets.c.recording_id == entities.c.id)
    statement = statement.where(sa.or_(assets.c.data["availability"].as_string().is_(None),
                                      assets.c.data["availability"].as_string()!="unavailable"))
    if recording_id is not None:
        statement = statement.where(assets.c.recording_id==recording_id)
    if q.strip():
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        statement = statement.where(sa.or_(entities.c.name.ilike(pattern, escape="\\"),
                                          sa.cast(entities.c.data, sa.Text).ilike(pattern, escape="\\")))
    active = cat.rows(feature_sets, model=backend, active=True)
    covered = sa.select(features.c.entity_id).where(features.c.branch == "audio", features.c.model == backend)
    if active:
        covered = covered.where(features.c.revision == active[0]["revision"], features.c.config_hash == active[0]["config_hash"])
    if encoded is not None:
        clause = assets.c.recording_id.in_(covered)
        statement = statement.where(clause if encoded else ~clause)
    total = cat.execute(sa.select(sa.func.count()).select_from(statement.subquery()))[0]["count_1"]
    rows = cat.execute(statement.order_by(sa.func.lower(entities.c.name), assets.c.id).offset(offset).limit(limit))
    ids = [r["recording_id"] for r in rows]
    ready = {r["entity_id"] for r in cat.execute(sa.select(features.c.entity_id).where(features.c.entity_id.in_(ids), features.c.model == backend,
                  features.c.entity_id.in_(covered)))} if ids else set()
    resolve, performers = cat.identity_snapshot()
    artists = {r["id"]:r["name"] for r in cat.rows(entities, kind="artist")}
    result = []
    for row in rows:
        credits = row["entity_data"].get("raw_tags", {}).get("artist", [])
        verified = sorted(performers.get(row["recording_id"], set()))
        result.append({"id": row["recording_id"], "asset_id": row["id"], "name": row["name"],
                       "credits": credits, "artists": [artists[a] for a in verified], "artist_ids": verified,
                       "duration": row["data"].get("duration_seconds"), "encoded": row["recording_id"] in ready,
                       "available": Path(row["path"]).is_file(), "year": row["entity_data"].get("release_year")})
    return {"items": result, "total": total, "offset": offset, "limit": limit, "has_more": offset + len(rows) < total}


def library_summary(cat):
    counts = cat.execute(sa.select(library_files.c.root, library_files.c.status, sa.func.count().label("count"))
                         .group_by(library_files.c.root, library_files.c.status))
    roots = {}
    for row in counts:
        roots.setdefault(row["root"], {})[row["status"]] = row["count"]
    return {"roots": [{"path":root, **values} for root, values in sorted(roots.items())],
            "files": sum(r["count"] for r in counts), "ready": sum(r["count"] for r in counts if r["status"] == "ready"),
            "failed": sum(r["count"] for r in counts if r["status"] == "failed")}
