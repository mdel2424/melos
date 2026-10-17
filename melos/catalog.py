"""Portable SQL catalog with immutable evidence and reversible identity review."""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import hashlib
import json
import math

import sqlalchemy as sa
from sqlalchemy import Table, Column, String, Text, JSON, Float, Integer, Boolean, ForeignKey


def now():
    return datetime.now(timezone.utc).isoformat()


def stable_id(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:32]


metadata = sa.MetaData()
entities = Table("entities", metadata,
    Column("id", String(32), primary_key=True), Column("kind", String(32), nullable=False),
    Column("namespace", String(64), nullable=False), Column("external_key", Text, nullable=False),
    Column("name", Text, nullable=False), Column("data", JSON, nullable=False),
    Column("created_at", String(40), nullable=False),
    sa.UniqueConstraint("kind", "namespace", "external_key", name="uq_source_entity"))
evidence = Table("evidence", metadata,
    Column("id", String(32), primary_key=True), Column("source", String(64), nullable=False),
    Column("locator", Text, nullable=False), Column("observed_at", String(40)),
    Column("payload", JSON, nullable=False), Column("created_at", String(40), nullable=False))
relations = Table("relations", metadata,
    Column("id", String(32), primary_key=True), Column("head", ForeignKey("entities.id"), nullable=False),
    Column("tail", ForeignKey("entities.id"), nullable=False), Column("kind", String(64), nullable=False),
    Column("weight", Float), Column("rank", Integer), Column("evidence_id", ForeignKey("evidence.id"), nullable=False),
    Column("data", JSON, nullable=False))
links = Table("identity_links", metadata,
    Column("id", String(32), primary_key=True), Column("source_id", ForeignKey("entities.id"), nullable=False),
    Column("target_id", ForeignKey("entities.id"), nullable=False), Column("role", String(32), nullable=False),
    Column("status", String(24), nullable=False), Column("evidence_id", ForeignKey("evidence.id"), nullable=False),
    Column("reason", Text, nullable=False), Column("updated_at", String(40), nullable=False))
reviews = Table("reviews", metadata,
    Column("id", String(32), primary_key=True), Column("link_id", ForeignKey("identity_links.id"), nullable=False),
    Column("previous_status", String(24), nullable=False), Column("status", String(24), nullable=False),
    Column("reason", Text, nullable=False), Column("actor", Text, nullable=False),
    Column("created_at", String(40), nullable=False))
assets = Table("assets", metadata,
    Column("id", String(64), primary_key=True), Column("recording_id", ForeignKey("entities.id"), nullable=False),
    Column("sha256", String(64), nullable=False), Column("path", Text, nullable=False),
    Column("data", JSON, nullable=False))
features = Table("features", metadata,
    Column("id", String(32), primary_key=True), Column("entity_id", ForeignKey("entities.id"), nullable=False),
    Column("branch", String(24), nullable=False), Column("model", Text, nullable=False),
    Column("revision", Text, nullable=False), Column("config_hash", String(64), nullable=False),
    Column("path", Text, nullable=False), Column("data", JSON, nullable=False))
feature_sets = Table("feature_sets", metadata,
    Column("id", String(32), primary_key=True), Column("model", Text, nullable=False),
    Column("revision", Text, nullable=False), Column("config_hash", String(64), nullable=False),
    Column("active", Boolean, nullable=False), Column("data", JSON, nullable=False),
    Column("created_at", String(40), nullable=False))
runs = Table("runs", metadata,
    Column("id", String(32), primary_key=True), Column("request", JSON, nullable=False),
    Column("slate", JSON, nullable=False), Column("versions", JSON, nullable=False),
    Column("created_at", String(40), nullable=False))
feedback = Table("feedback", metadata,
    Column("id", String(32), primary_key=True), Column("run_id", ForeignKey("runs.id")),
    Column("kind", String(32), nullable=False), Column("scope", String(24), nullable=False),
    Column("interest", Text, nullable=False), Column("session_id", Text, nullable=False),
    Column("payload", JSON, nullable=False), Column("active", Boolean, nullable=False),
    Column("created_at", String(40), nullable=False))
library_files = Table("library_files", metadata,
    Column("id", String(32), primary_key=True), Column("root", Text, nullable=False),
    Column("relative_path", Text, nullable=False), Column("asset_id", ForeignKey("assets.id")),
    Column("size", Integer, nullable=False), Column("mtime_ns", String(32), nullable=False),
    Column("status", String(24), nullable=False), Column("error", Text),
    Column("data", JSON, nullable=False), Column("updated_at", String(40), nullable=False))
jobs = Table("jobs", metadata,
    Column("id", String(32), primary_key=True), Column("kind", String(32), nullable=False),
    Column("status", String(24), nullable=False), Column("config", JSON, nullable=False),
    Column("progress", JSON, nullable=False), Column("error", Text),
    Column("created_at", String(40), nullable=False), Column("updated_at", String(40), nullable=False))
sa.Index("ix_entity_kind_name", entities.c.kind, entities.c.name)
sa.Index("ix_relation_head", relations.c.head)
sa.Index("ix_relation_tail", relations.c.tail)
sa.Index("ix_identity_source", links.c.source_id, links.c.status)
sa.Index("ix_feature_model", features.c.branch, features.c.model)
sa.Index("ix_library_root", library_files.c.root, library_files.c.status)

ENTITY_KINDS = {"artist", "person", "persona", "recording", "release", "episode", "show", "curator", "credit"}
RELATION_TYPES = {
    "lastfm_artist_similarity": ({"artist"}, {"artist"}),
    "lastfm_track_similarity": ({"recording"}, {"recording"}),
    "aoty_artist_similarity": ({"artist"}, {"artist"}),
    "aoty_album_similarity": ({"release"}, {"release"}),
    "artist_has_recording": ({"artist"}, {"recording"}),
    "episode_contains_track": ({"episode"}, {"recording"}),
    "listed_track_adjacency": ({"recording"}, {"recording"}),
    "credited_to": ({"recording"}, {"credit", "artist"}),
    "episode_of_show": ({"episode"}, {"show"}),
    "curated_by": ({"episode"}, {"curator"}),
    "persona_related": ({"artist", "persona"}, {"artist", "person"}),
    "recording_on_release": ({"recording"}, {"release"}),
}


class Catalog:
    def __init__(self, url):
        options = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
        if url in {"sqlite://", "sqlite:///:memory:"}:
            options["poolclass"] = sa.pool.StaticPool
        self.engine = sa.create_engine(url, future=True, **options)
        if url.startswith("sqlite"):
            @sa.event.listens_for(self.engine, "connect")
            def sqlite_setup(connection, _):
                connection.execute("PRAGMA foreign_keys=ON")
                connection.execute("PRAGMA journal_mode=WAL")
        metadata.create_all(self.engine)
        # create_all skips indexes on tables that already exist. These additive
        # indexes also migrate earlier pilot databases without rewriting data.
        for table in metadata.tables.values():
            for index in table.indexes:
                index.create(self.engine, checkfirst=True)
        self._transaction = ContextVar("melos_transaction", default=None)

    @contextmanager
    def transaction(self):
        if self._transaction.get() is not None:
            yield self
            return
        with self.engine.begin() as connection:
            token = self._transaction.set(connection)
            try:
                yield self
            finally:
                self._transaction.reset(token)

    def execute(self, statement):
        if self._transaction.get() is not None:
            result = self._transaction.get().execute(statement)
            return [dict(row) for row in result.mappings()] if result.returns_rows else []
        with self.engine.begin() as connection:
            result = connection.execute(statement)
            return [dict(row) for row in result.mappings()] if result.returns_rows else []

    def rows(self, table, **where):
        statement = sa.select(table)
        for key, value in where.items():
            statement = statement.where(table.c[key] == value)
        return self.execute(statement)

    def get(self, table, item_id):
        rows = self.rows(table, id=item_id)
        return rows[0] if rows else None

    def add(self, table, row):
        if not self.get(table, row["id"]):
            self.execute(table.insert().values(**row))
        return row["id"]

    def entity(self, kind, namespace, key, name, data=None):
        if kind not in ENTITY_KINDS:
            raise ValueError("Unsupported entity kind")
        key = str(key)
        item_id = stable_id(kind, namespace, key)
        existing = self.get(entities,item_id)
        if existing and data:
            additions = {k:v for k,v in data.items() if k not in existing["data"] or existing["data"][k] is None}
            if additions:
                self.execute(entities.update().where(entities.c.id==item_id).values(data={**existing["data"],**additions}))
        if existing and namespace=="musicbrainz" and existing["name"].startswith("Unreviewed MusicBrainz ") and not name.startswith("Unreviewed MusicBrainz "):
            self.execute(entities.update().where(entities.c.id==item_id).values(name=name))
        return self.add(entities, {"id": item_id, "kind": kind, "namespace": namespace,
            "external_key": key, "name": name, "data": data or {}, "created_at": now()})

    def observe(self, source, locator, payload, observed_at=None):
        item_id = stable_id(source, locator, payload, observed_at)
        return self.add(evidence, {"id": item_id, "source": source, "locator": locator,
            "payload": payload, "observed_at": observed_at, "created_at": now()})

    def relate(self, head, tail, kind, evidence_id, weight=None, rank=None, data=None):
        if weight is not None and (not math.isfinite(weight) or not 0 <= weight <= 1):
            raise ValueError("Source relationship weights must be finite and in [0, 1]")
        allowed = RELATION_TYPES.get(kind)
        if not allowed or self.get(entities, head)["kind"] not in allowed[0] or self.get(entities, tail)["kind"] not in allowed[1]:
            raise ValueError("Relationship does not match the entity types")
        item_id = stable_id(head, tail, kind, evidence_id, rank, data)
        return self.add(relations, {"id": item_id, "head": head, "tail": tail, "kind": kind,
            "weight": weight, "rank": rank, "evidence_id": evidence_id, "data": data or {}})

    def propose(self, source, target, role, evidence_id, reason, status="proposed"):
        a, b = self.get(entities, source), self.get(entities, target)
        if not a or not b or source == target:
            raise ValueError("Identity review requires two distinct existing entities")
        if role == "identity" and a["kind"] != b["kind"]:
            raise ValueError("Identity links must connect the same entity kind")
        if role == "performer" and (a["kind"] != "recording" or b["kind"] != "artist"):
            raise ValueError("Performer links must connect a recording and an artist")
        if role not in {"identity", "performer"} or status not in {"proposed", "verified", "rejected"}:
            raise ValueError("Invalid identity role or status")
        item_id = stable_id(source, target, role)
        # Importing again must not undo a user's review.
        requested = status
        result = self.add(links, {"id": item_id, "source_id": source, "target_id": target, "role": role,
            "status": "proposed" if status == "verified" else status, "evidence_id": evidence_id, "reason": reason, "updated_at": now()})
        if requested == "verified" and self.get(links, result)["status"] == "proposed":
            self.review(result, "verified", reason, "import")
        return result

    def review(self, link_id, status, reason, actor="listener"):
        if status not in {"proposed", "verified", "rejected"} or not reason.strip():
            raise ValueError("A valid review status and a reason are required")
        with self.transaction():
            link = self.get(links, link_id)
            if not link:
                raise ValueError("Unknown review item")
            if status == "verified" and link["role"] == "identity":
                other = [item for item in self.rows(links, source_id=link["source_id"], role="identity", status="verified") if item["id"] != link_id]
                if other or self.resolve(link["target_id"]) == link["source_id"]:
                    raise ValueError("Verification would create a conflicting or cyclic identity")
            timestamp = now()
            self.add(reviews, {"id": stable_id(link_id, timestamp), "link_id": link_id,
                "previous_status": link["status"], "status": status, "reason": reason,
                "actor": actor, "created_at": timestamp})
            self.execute(links.update().where(links.c.id == link_id).values(status=status, reason=reason, updated_at=timestamp))

    def resolve(self, entity_id):
        seen = set()
        while entity_id not in seen:
            seen.add(entity_id)
            matches = self.rows(links, source_id=entity_id, role="identity", status="verified")
            if not matches:
                return entity_id
            if len(matches) != 1:
                raise ValueError("Conflicting verified identities")
            entity_id = matches[0]["target_id"]
        raise ValueError("Identity cycle")

    def performers(self, recording_id):
        return sorted({self.resolve(link["target_id"]) for link in self.rows(links, source_id=recording_id, role="performer", status="verified")})

    def identity_snapshot(self):
        """Resolve an entire request from one link snapshot, avoiding N+1 reads."""
        verified = self.rows(links, status="verified")
        targets = {}
        for link in verified:
            if link["role"] == "identity":
                if link["source_id"] in targets:
                    raise ValueError("Conflicting verified identities")
                targets[link["source_id"]] = link["target_id"]
        resolved = {}
        def resolve(item):
            if item in resolved:
                return resolved[item]
            seen, current = set(), item
            while current in targets:
                if current in seen:
                    raise ValueError("Identity cycle")
                seen.add(current)
                current = targets[current]
            for source in seen | {item}:
                resolved[source] = current
            return current
        performers = {}
        for link in verified:
            if link["role"] == "performer":
                performers.setdefault(link["source_id"], set()).add(resolve(link["target_id"]))
        return resolve, performers

    def revision(self):
        # Revision checks need identifiers, not every recording's full tag blob.
        return stable_id([(r["id"],r["status"],r["updated_at"]) for r in self.execute(sa.select(
                            links.c.id,links.c.status,links.c.updated_at).order_by(links.c.id))],
                         [r["id"] for r in self.execute(sa.select(relations.c.id).order_by(relations.c.id))],
                         [(r["id"],r["kind"],r["namespace"]) for r in self.execute(sa.select(
                            entities.c.id,entities.c.kind,entities.c.namespace).order_by(entities.c.id,entities.c.kind,entities.c.namespace))])

    def stats(self):
        return {table.name: self.execute(sa.select(sa.func.count()).select_from(table))[0]["count_1"]
                for table in (entities, evidence, relations, links, assets, features, runs, feedback)}
