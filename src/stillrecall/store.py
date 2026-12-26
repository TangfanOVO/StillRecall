"""Isolated SQLite memory ledger; explicit review is not semantic proof.

Only the standard library is used. Scope predicates are storage boundaries,
not a substitute for authenticating the caller in a production integration.
"""

from .read_phase import memo as _phase_memo, json_memo as _json_memo
from .read_phase import batch as _read_batch
from .read_phase import shared_memo as _shared_memo, active as _phase_active
from .read_phase import input_memo as _input_memo
from .stored_inputs import memo as _stored_input_memo
from types import MappingProxyType

from contextlib import contextmanager
from copy import deepcopy
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import hashlib
import json
import math
import re
import sqlite3
import threading


class _Cursor(sqlite3.Cursor):
    """Direct cursor use is an execution boundary, including saved rollbacks."""
    def execute(self, sql, parameters=(), /):
        from .read_phase import clear
        clear()
        try:return super().execute(sql,parameters)
        finally:clear()

    def executemany(self, sql, parameters, /):
        from .read_phase import clear
        clear()
        try:return super().executemany(sql,parameters)
        finally:clear()

    def executescript(self, sql, /):
        from .read_phase import clear
        clear()
        try:return super().executescript(sql)
        finally:clear()


class _Connection(sqlite3.Connection):
    """Savepoint rollback does not change total_changes: clear read memos."""
    def execute(self, sql, parameters=(), /):
        first=re.match(r'[A-Za-z]+',sql.lstrip()) if type(sql) is str else None
        if first is None or first[0].upper() in {'BEGIN','COMMIT','END','ROLLBACK','SAVEPOINT','RELEASE'}:
            from .read_phase import clear
            clear()
        # The convenience return is also a controlled cursor. Calling the
        # base method here preserves ordinary single-query memo reuse; any
        # subsequent direct cursor execution crosses the boundary above.
        try:return sqlite3.Cursor.execute(self.cursor(),sql,parameters)
        except BaseException:
            # INSERT OR ROLLBACK and similar failures can end a transaction
            # without calling rollback() or increasing total_changes.
            from .read_phase import clear
            clear()
            raise

    def cursor(self, factory=_Cursor):
        if factory is not _Cursor:raise TypeError('Memory connection requires its controlled cursor')
        return super().cursor(factory)

    def executemany(self, sql, parameters, /):
        return self.cursor().executemany(sql,parameters)

    def executescript(self, sql, /):
        return self.cursor().executescript(sql)

    def commit(self):
        from .read_phase import clear
        clear();return super().commit()

    def rollback(self):
        from .read_phase import clear
        clear();return super().rollback()

    def __exit__(self,*args):
        from .read_phase import clear
        try:return super().__exit__(*args)
        finally:clear()


class ValidationError(ValueError):
    pass


class RevisionConflict(ValidationError):
    pass


class ScopeError(ValidationError):
    pass


DOMAINS = {"reality", "dream", "fiction", "hypothetical"}
KINDS = {"fact", "event", "stance", "commitment"}
BASES = {"direct", "reported", "inferred"}
SOURCE_ROLES = {"user", "assistant", "tool", "system"}
SOURCE_ORIGINS = {"message", "confirmed_form"}
_UNSET = object()


def _string(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{label} must be a nonempty string")
    return value


def _integer(value, label, minimum=0):
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValidationError(f"{label} must be an integer >= {minimum}")
    return value


def _dump(value):
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise ValidationError("Value must be finite JSON data") from exc


def _decode_record(table, raw):
    record = json.loads(raw)
    # Compatibility default only; this cannot reconstruct missing provenance.
    # Tombstones intentionally carry no content or source-form assertions.
    if table == "sources" and record.get("status") != "deleted":
        record.setdefault("origin", "message")
    elif table == "claims":
        for ref in record.get("source_refs", []):
            ref.setdefault("origin", "message")
    return record


def _time(value, label, optional=False):
    if value is None and optional:
        return None
    _string(value, label)
    try:
        if len(value) == 10:
            return date.fromisoformat(value).isoformat()
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("timezone required")
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except ValueError as exc:
        raise ValidationError(f"{label} must be an ISO date or timezone-aware datetime") from exc


def _instant(value):
    if len(value) == 10:
        return datetime.combine(date.fromisoformat(value), datetime.min.time(), timezone.utc)
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _calendar_timezone(name):
    try:return ZoneInfo(name)
    except (TypeError,ValueError,ZoneInfoNotFoundError) as exc:
        raise ValidationError('Unknown host calendar timezone') from exc


def _calendar_date(value,zone_name):
    """Interpret a quoted civil date using immutable host source context."""
    zone=_calendar_timezone(zone_name)
    if not isinstance(value,str) or len(value)!=10 or _time(value,'calendar date')!=value:
        raise ValidationError('Calendar boundary requires an exact date')
    day=date.fromisoformat(value)
    midnight=datetime.combine(day,datetime.min.time(),zone)
    # A midnight offset transition can repeat or skip the wall-clock hour.
    # Choose the earliest real start of that date, never a different date.
    choices=[midnight.replace(fold=fold).astimezone(timezone.utc) for fold in (0,1)]
    choices=[point for point in choices if point.astimezone(zone).date()==day]
    if not choices:raise ValidationError('Calendar date does not exist in its source timezone')
    point=min(choices)
    return value if zone_name=='UTC' else point.isoformat().replace('+00:00','Z')


def _consolidation_content_error(review, relation):
    """The same intake-content gate is shown in proposals and enforced on apply."""
    if review.get("requires_consolidation") and (
            review.get("content_supported") is not True
            or review["decision"] != "needs_review"
            or relation not in {"correction", "change", "withdraw"}):
        return "Candidate content or consolidation route remains unresolved"
    allowed_pending = {"correction_requires_review", "change_requires_review"}
    if review["decision"] != "approve" and not (
            review["decision"] == "needs_review" and relation in {"correction", "change", "withdraw"}
            and set(review["reason_codes"]) <= allowed_pending):
        return "Unresolved candidate content cannot be collected by consolidation"
    return None


def _indexed_rows(db, query, parameters, table, index):
    """Exact input query with an optional covering index, never a row filter."""
    if not any(row[1] == index for row in db.execute('PRAGMA index_list('+table+')')):
        return db.execute(query, parameters)
    try:
        return db.execute(query.replace('FROM '+table, 'FROM '+table+' INDEXED BY '+index), parameters)
    except sqlite3.OperationalError as error:
        # Another connection can remove the hint after the inventory read.
        # A broken JSON value or any other query error still propagates.
        if str(error) != 'no such index: '+index:raise
        return db.execute(query, parameters)


class MemoryStore:
    def __init__(self, path=":memory:"):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), isolation_level=None, timeout=5, factory=_Connection,
                                   check_same_thread=False)
        # A host-specific archive requires its own attribution and erasure adapter.
        # Check before changing the schema of an existing database.
        try:
            if self._db.execute(
                "SELECT 1 FROM sqlite_master WHERE lower(name)='migration_archive'"
            ).fetchone():
                raise ValidationError("Open external archives with their original adapter")
        except BaseException:
            self._db.close()
            raise
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys=ON")
        # Erased source material must not remain in SQLite's freed data pages.
        self._db.execute("PRAGMA secure_delete=ON")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS scopes (
                scope_id TEXT PRIMARY KEY, owner_id TEXT NOT NULL,
                revision INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS entities (
                scope_id TEXT NOT NULL REFERENCES scopes(scope_id),
                id TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL,
                PRIMARY KEY(scope_id,id));
            CREATE TABLE IF NOT EXISTS sources (
                scope_id TEXT NOT NULL REFERENCES scopes(scope_id),
                id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(scope_id,id));
            CREATE TABLE IF NOT EXISTS claims (
                scope_id TEXT NOT NULL REFERENCES scopes(scope_id),
                id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(scope_id,id));
            CREATE TABLE IF NOT EXISTS aliases (
                scope_id TEXT NOT NULL REFERENCES scopes(scope_id),
                alias TEXT NOT NULL, entity_id TEXT NOT NULL, source_id TEXT NOT NULL,
                confirmed INTEGER NOT NULL,
                PRIMARY KEY(scope_id,alias,entity_id,source_id));
            CREATE TABLE IF NOT EXISTS embeddings (
                scope_id TEXT NOT NULL, claim_id TEXT NOT NULL, model_id TEXT NOT NULL,
                claim_version INTEGER NOT NULL, vector TEXT NOT NULL,
                PRIMARY KEY(scope_id,claim_id,model_id),
                FOREIGN KEY(scope_id,claim_id) REFERENCES claims(scope_id,id));
            CREATE TABLE IF NOT EXISTS operations (
                scope_id TEXT NOT NULL REFERENCES scopes(scope_id),
                revision INTEGER NOT NULL, operation TEXT NOT NULL,
                object_id TEXT NOT NULL, status TEXT NOT NULL,
                PRIMARY KEY(scope_id,revision));
            CREATE TABLE IF NOT EXISTS review_runs (
                scope_id TEXT NOT NULL REFERENCES scopes(scope_id),
                id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(scope_id,id));
            CREATE TABLE IF NOT EXISTS intake_batches (
                scope_id TEXT NOT NULL REFERENCES scopes(scope_id),
                id TEXT NOT NULL, fingerprint TEXT, data TEXT NOT NULL,
                PRIMARY KEY(scope_id,id), UNIQUE(scope_id,fingerprint));
            CREATE TABLE IF NOT EXISTS memory_levels (
                scope_id TEXT NOT NULL REFERENCES scopes(scope_id),
                claim_id TEXT NOT NULL, data TEXT NOT NULL,
                PRIMARY KEY(scope_id,claim_id));
            CREATE TABLE IF NOT EXISTS workflow_records (
                scope_id TEXT NOT NULL REFERENCES scopes(scope_id),
                id TEXT NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL,
                PRIMARY KEY(scope_id,id));
            CREATE TABLE IF NOT EXISTS recall_holds (
                scope_id TEXT NOT NULL, claim_id TEXT NOT NULL, source_id TEXT NOT NULL,
                PRIMARY KEY(scope_id,claim_id,source_id));
            CREATE TABLE IF NOT EXISTS maintenance_members (
                scope_id TEXT NOT NULL, sweep_id TEXT NOT NULL, claim_id TEXT NOT NULL,
                digest TEXT NOT NULL, status TEXT NOT NULL, page_id TEXT,
                slot_key TEXT, duplicate_key TEXT, previous_id TEXT, revision_mode TEXT,
                PRIMARY KEY(scope_id,sweep_id,claim_id));
            CREATE INDEX IF NOT EXISTS maintenance_pending
                ON maintenance_members(scope_id,sweep_id,status,claim_id);
            CREATE INDEX IF NOT EXISTS maintenance_slots
                ON maintenance_members(scope_id,sweep_id,slot_key);
            CREATE INDEX IF NOT EXISTS workflow_by_kind ON workflow_records(scope_id,kind);
            CREATE INDEX IF NOT EXISTS workflow_by_status
                ON workflow_records(scope_id,kind,json_extract(data,'$.status'));
            CREATE INDEX IF NOT EXISTS workflow_working_jobs
                ON workflow_records(scope_id) WHERE kind='job' AND
                (coalesce(json_extract(data,'$.status'),'') NOT IN ('completed','deleted')
                 OR json_array_length(data,'$.resolved_clarifications')>0);
            CREATE INDEX IF NOT EXISTS sources_with_retired_restrictions
                ON sources(scope_id) WHERE json_type(data,'$.retired_restrictions') IS NOT NULL;
            CREATE INDEX IF NOT EXISTS sources_by_role
                ON sources(scope_id,CASE WHEN json_valid(data)
                    THEN json_extract(data,'$.role') END,id);
            CREATE INDEX IF NOT EXISTS sources_navigation_inputs
                ON sources(scope_id,json_extract(data,'$.text'),json_extract(data,'$.id'),
                    json_extract(data,'$.scope_id'),json_extract(data,'$.occurred_at'),id);
            CREATE INDEX IF NOT EXISTS sources_attention_hint
                ON sources(scope_id,instr(lower(data),'attention')>0,id);
        """)
        from .write_outcomes import install_input_index
        install_input_index(self)
        if 'origin' not in {r['name'] for r in self._db.execute('PRAGMA table_info(entities)')}:
            self._db.execute("ALTER TABLE entities ADD COLUMN origin TEXT NOT NULL DEFAULT 'curated'")
        from .provenance import install as install_provenance
        install_provenance(self)
        from .knowledge_history import install
        install(self)
        from .recent_index import install as install_recent
        install_recent(self)
        from .source_inputs import install as install_source_inputs
        install_source_inputs(self)
        from .workflow_inputs import install as install_workflow_inputs
        install_workflow_inputs(self)
        from .navigation_inputs import install as install_navigation_inputs
        install_navigation_inputs(self)
        from .vector_inputs import install as install_vector_inputs
        install_vector_inputs(self)
        from .stored_inputs import install as install_stored_inputs
        install_stored_inputs(self)

    def close(self):
        with self._lock:
            self._db.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    @contextmanager
    def _transaction(self, scope_id=None, expected_revision=_UNSET):
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                if scope_id is not None:
                    current = self._scope(scope_id)["revision"]
                    if expected_revision is not _UNSET:
                        _integer(expected_revision, "expected_revision")
                        if current != expected_revision:
                            raise RevisionConflict("Scope revision changed")
                yield
                from .provenance import finish as finish_provenance
                finish_provenance(self)
                from .knowledge_history import finish
                finish(self)
                if getattr(self,'_recent_projection_ready',False):
                    from .recent_index import finish as finish_recent
                    finish_recent(self)
                if getattr(self,'_source_inputs_ready',False):
                    from .source_inputs import finish as finish_source_inputs
                    finish_source_inputs(self)
                if getattr(self,'_workflow_inputs_ready',False):
                    from .workflow_inputs import finish as finish_workflow_inputs
                    finish_workflow_inputs(self)
                if getattr(self,'_navigation_inputs_ready',False):
                    from .navigation_inputs import finish as finish_navigation_inputs
                    finish_navigation_inputs(self)
                if getattr(self,'_vector_inputs_ready',False):
                    from .vector_inputs import finish as finish_vector_inputs
                    finish_vector_inputs(self)
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def _scope(self, scope_id):
        _string(scope_id, "scope_id")
        row = self._db.execute("SELECT * FROM scopes WHERE scope_id=?", (scope_id,)).fetchone()
        if row is None:
            raise ScopeError("Scope unavailable")
        return row

    def _bump(self, scope_id, operation, object_id, status):
        self._db.execute("UPDATE scopes SET revision=revision+1 WHERE scope_id=?", (scope_id,))
        rev = self._scope(scope_id)["revision"]
        # Deliberately no assertion, quotation, payload, alias, or review-note text.
        self._db.execute("INSERT INTO operations VALUES (?,?,?,?,?)",
                         (scope_id, rev, operation, object_id, status))
        return rev

    def _entity(self, scope_id, entity_id):
        _string(entity_id, "entity_id")
        row = self._db.execute("SELECT * FROM entities WHERE scope_id=? AND id=?",
                               (scope_id, entity_id)).fetchone()
        if row is None:
            raise ScopeError("Entity unavailable in this scope")
        return row

    def _record(self, table, scope_id, record_id):
        # table is always a literal supplied internally, never user input.
        row = self._db.execute(f"SELECT data FROM {table} WHERE scope_id=? AND id=?",
                               (scope_id, record_id)).fetchone()
        value=_decode_record(table, row["data"]) if row else None
        if table=='claims' and value is not None:
            from .ephemeral import attention_claim
            value=attention_claim(self,scope_id,value)
        return value

    def _source_fields(self, scope_id, source_id, fields):
        """Private canonical metadata, with the original source decoder rules.

        This is not a raw-source/permission API and never applies a RAM view.
        Consumers needing an override check it before using this DB-only path.
        """
        from .workflow import _read_fields
        fields=tuple(dict.fromkeys((*fields,'status','origin')))
        return _read_fields(self,scope_id,source_id,fields,table='sources')

    def _write_claim(self, claim):
        self._db.execute("UPDATE claims SET data=? WHERE scope_id=? AND id=?",
                         (_dump(claim), claim["scope_id"], claim["id"]))

    @_json_memo
    def _claims(self, scope_id):
        from .ephemeral import attention_claim
        return [attention_claim(self,scope_id,_decode_record("claims", row[0])) for row in self._db.execute(
            "SELECT data FROM claims WHERE scope_id=? ORDER BY id", (scope_id,))]

    @_input_memo
    @_stored_input_memo('claims')
    def _claim_source_inputs(self,scope_id):
        """Immutable stored bytes, not permission decisions or mutable claims."""
        self._scope(scope_id);index={};canonical=True
        for cid,raw in self._db.execute('SELECT id,data FROM claims WHERE scope_id=? ORDER BY id',(scope_id,)):
            c=json.loads(raw)
            canonical=canonical and c.get('id')==cid and c.get('scope_id')==scope_id
            for sid in {r['source_id'] for r in c.get('source_refs',[])+c.get('person_split_original_refs',[])}:
                index.setdefault(sid,[]).append((cid,raw))
        return MappingProxyType({sid:tuple(rows) for sid,rows in index.items()}),canonical

    def _claim_source_index(self,scope_id):
        return self._claim_source_inputs(scope_id)[0]

    def _claims_for_sources(self,scope_id,source_ids):
        if not _phase_active():
            return [c for c in self._claims(scope_id) if any(r['source_id'] in source_ids for r in c.get('source_refs',[])+c.get('person_split_original_refs',[]))]
        index=self._claim_source_index(scope_id)
        selected={cid:raw for sid in source_ids for cid,raw in index.get(sid,())}
        return [_decode_record('claims',selected[cid]) for cid in sorted(selected)]

    def create_scope(self, scope_id, owner_id):
        _string(scope_id, "scope_id")
        _string(owner_id, "owner_id")
        with self._transaction():
            if self._db.execute("SELECT 1 FROM scopes WHERE scope_id=?", (scope_id,)).fetchone():
                raise ValidationError("Scope already exists")
            self._db.execute("INSERT INTO scopes VALUES (?,?,0)", (scope_id, owner_id))
            self._bump(scope_id, "create_scope", scope_id, "created")
            from .knowledge_history import start
            start(self,scope_id)

    def revision(self, scope_id):
        with self._lock:
            return self._scope(scope_id)["revision"]

    def assert_revision(self, scope_id, expected_revision):
        _integer(expected_revision, "expected_revision")
        if self.revision(scope_id) != expected_revision:
            raise RevisionConflict("Scope revision changed")

    def add_entity(self, entity_id, scope_id, name, kind="person"):
        for value, label in [(entity_id, "entity_id"), (name, "name"), (kind, "kind")]:
            _string(value, label)
        with self._transaction(scope_id):
            if self._db.execute("SELECT 1 FROM entities WHERE scope_id=? AND id=?",
                                (scope_id, entity_id)).fetchone():
                raise ValidationError("Entity already exists")
            self._db.execute("INSERT INTO entities (scope_id,id,name,kind) VALUES (?,?,?,?)", (scope_id, entity_id, name, kind))
            self._bump(scope_id, "add_entity", entity_id, "created")

    def list_entities(self, scope_id, *, raw=False,include_quiet=False,as_of=None,_only_ids=None):
        with self._lock:
            self._scope(scope_id)
            where='scope_id=?';parameters=[scope_id]
            if _only_ids is not None:
                ids=tuple(_only_ids)
                if not ids:return []
                where+=' AND id IN ('+','.join('?' for _ in ids)+')';parameters.extend(ids)
            rows=[dict(row, entity_id=row["id"]) for row in self._db.execute(
                'SELECT * FROM entities WHERE '+where+' ORDER BY id', parameters)]
            if raw:return rows
            from .introductions import names
            from .identity_lifecycle import project_names
            current=names(self,scope_id,include_quiet=include_quiet,_entity_ids=_only_ids) if any(r['origin']=='source_backed' for r in rows) else {}
            visible=[{**r,'name':current[r['id']]} if r['origin']=='source_backed' else r
                     for r in rows if r['origin']!='source_backed' or r['id'] in current]
            from .person_splits import blocked
            return project_names(self,scope_id,[r for r in visible if r['id'] not in blocked(self,scope_id)],at=as_of)

    def add_source(self, source_id, scope_id, speaker_id, role, text, occurred_at, domain="reality", *, origin="message",calendar_timezone='UTC'):
        """Record source form; confirmed_form is not verbatim chat or stronger proof."""
        _string(source_id, "source_id")
        _string(role, "role")
        if role not in SOURCE_ROLES:
            raise ValidationError("role must be user, assistant, tool, or system")
        _string(origin, "origin")
        if origin not in SOURCE_ORIGINS:
            raise ValidationError("origin must be message or confirmed_form")
        if origin == "confirmed_form" and role != "user":
            raise ValidationError("confirmed_form requires user role")
        _string(text, "text")
        occurred_at = _time(occurred_at, "occurred_at")
        _calendar_timezone(calendar_timezone)
        if domain not in DOMAINS:
            raise ValidationError("Unknown source domain")
        with self._transaction(scope_id):
            self._entity(scope_id, speaker_id)
            if self._record("sources", scope_id, source_id) is not None:
                raise ValidationError("Source ID already exists, including tombstones")
            record = dict(id=source_id, source_id=source_id, scope_id=scope_id,
                          speaker_id=speaker_id, role=role, origin=origin, text=text,
                          occurred_at=occurred_at, domain=domain, version=1, status="active",calendar_timezone=calendar_timezone)
            self._db.execute("INSERT INTO sources VALUES (?,?,?)", (scope_id, source_id, _dump(record)))
            self._bump(scope_id, "add_source", source_id, "active")

    def get_source(self, scope_id, source_id):
        with self._lock:
            self._scope(scope_id)
            from .ephemeral import source_override
            if (overlay:=source_override(self,scope_id,source_id)) is not None:return overlay
            if _phase_active():
                from .assistant_intake import _ordinary_context
                if _ordinary_context(self,scope_id):
                    from .provenance import canonical_source_json, _projecting_state
                    raw=canonical_source_json(self,scope_id,source_id,_projecting_state.get())
                    return json.loads(raw) if raw is not None else None
            source=self._record("sources", scope_id, source_id)
            if source and source.get('provenance'):
                from .provenance import recorded_status
                source['_disclosure_state']=recorded_status(self,scope_id,source)
            return source

    def add_alias(self, scope_id, alias, entity_id, source_id, confirmed=False):
        _string(alias, "alias")
        if type(confirmed) is not bool:
            raise ValidationError("confirmed must be boolean")
        with self._transaction(scope_id):
            self._entity(scope_id, entity_id)
            source = self._record("sources", scope_id, source_id)
            if not source or source["status"] == "deleted":
                raise ScopeError("Alias source unavailable in this scope")
            self._db.execute("INSERT INTO aliases VALUES (?,?,?,?,?) ON CONFLICT(scope_id,alias,entity_id,source_id) "
                             "DO UPDATE SET confirmed=excluded.confirmed",
                             (scope_id, alias, entity_id, source_id, int(confirmed)))
            self._db.execute('INSERT OR IGNORE INTO exposure_dirty VALUES (?,?)',(scope_id,'entity-binding:'+entity_id))
            self._bump(scope_id, "add_alias", source_id, "confirmed" if confirmed else "candidate")

    def list_aliases(self, scope_id):
        with self._lock:
            self._scope(scope_id)
            return [dict(row, confirmed=bool(row["confirmed"])) for row in self._db.execute(
                "SELECT * FROM aliases WHERE scope_id=? ORDER BY alias,entity_id,source_id", (scope_id,))]

    def _validate_claim(self, claim, *, commitment_formation=None):
        if not isinstance(claim, dict):
            raise ValidationError("Claim must be a dict")
        c = json.loads(_dump(claim))
        for key in ("id", "scope_id", "assertion"):
            _string(c.get(key), key)
        scope = c["scope_id"]
        self._scope(scope)
        if c.get("kind") not in KINDS:
            raise ValidationError("Unknown claim kind")
        for field, default in (("basis", "direct"), ("domain", "reality"),
                               ("status", "candidate"), ("version", 1),
                               ("archived", False), ("no_proactive", False),
                               ("dependencies", [])):
            c.setdefault(field, default)
        if c["basis"] not in BASES or c["domain"] not in DOMAINS:
            raise ValidationError("Unknown basis or domain")
        _integer(c["version"], "version", 1)
        for flag in ("archived", "no_proactive"):
            if type(c[flag]) is not bool:
                raise ValidationError(f"{flag} must be boolean")
        for field in ("valid_from", "valid_until", "expires_at"):
            c[field] = _time(c.get(field), field, optional=True)
        if c["valid_from"] and c["valid_until"] and _instant(c["valid_from"]) >= _instant(c["valid_until"]):
            raise ValidationError("valid_until must be after valid_from")
        payload = c.get("payload")
        if not isinstance(payload, dict):
            raise ValidationError("payload must be a dict")
        entity_fields = {
            "stance": ("holder_id", "target_id"), "event": ("actor_id",),
            "fact": ("subject_id",), "commitment": ("promiser_id", "recipient_id"),
        }[c["kind"]]
        for field in entity_fields:
            self._entity(scope, payload.get(field))
        if c["kind"] == "stance":
            if payload.get("polarity") not in {"positive", "negative", "neutral", "mixed", "unknown"}:
                raise ValidationError("Invalid stance polarity")
            reason_ids = payload.get("reason_ids", [])
            if not isinstance(reason_ids, list):
                raise ValidationError("reason_ids must be a list")
            for reason_id in reason_ids:
                _string(reason_id, "reason_id")
                if self._record("claims", scope, reason_id) is None:
                    raise ScopeError("Reason unavailable in this scope")
        elif c["kind"] == "event":
            _string(payload.get("action"), "action")
            for field in ("patient_id", "reporter_id"):
                if payload.get(field) is not None:
                    self._entity(scope, payload[field])
            mentions = payload.get("mentioned_ids", [])
            if not isinstance(mentions, list):
                raise ValidationError("mentioned_ids must be a list")
            for entity_id in mentions:
                self._entity(scope, entity_id)
        elif c["kind"] == "fact":
            _string(payload.get("predicate"), "predicate")
            if 'cardinality' in payload and payload['cardinality'] not in ('single','multiple'):
                raise ValidationError('Invalid fact cardinality')
            if "object" not in payload or isinstance(payload["object"], (dict, list)):
                raise ValidationError("Fact object must be a JSON scalar")
        else:
            _string(payload.get("content"), "content")
            if payload.get("state") not in {"open", "fulfilled", "cancelled", "unknown"}:
                raise ValidationError("Invalid commitment state")
        refs = c.get("source_refs")
        if not isinstance(refs, list) or not refs:
            raise ValidationError("At least one source_ref is required")
        speakers = set()
        for ref in refs:
            if not isinstance(ref, dict):
                raise ValidationError("source_ref must be a dict")
            source_id = _string(ref.get("source_id"), "source_id")
            quote = _string(ref.get("quote"), "quote")
            source = self._record("sources", scope, source_id)
            if not source or source["status"] == "deleted":
                raise ScopeError("Evidence source unavailable in this scope")
            if c["domain"] == "reality" and source["domain"] != "reality":
                raise ValidationError("Explicitly non-reality evidence cannot establish a reality claim")
            if "start" in ref or "end" in ref:
                start = _integer(ref.get("start"), "start")
                end = _integer(ref.get("end"), "end")
                if end <= start or end > len(source["text"]) or source["text"][start:end] != quote:
                    raise ValidationError("Quote does not match exact source span")
            elif quote not in source["text"]:
                raise ValidationError("Quote does not occur verbatim in source")
            from .raw_corrections import overlaps
            if overlaps(source, ref):
                raise ValidationError('Evidence span was corrected before extraction')
            # Source form, role and speaker come from the source, not the model.
            for key in ("role", "speaker_id", "origin"):
                if key in ref and ref[key] != source[key]:
                    raise ValidationError("Source role/speaker/origin mismatch")
                ref[key] = source[key]
            speakers.add(source["speaker_id"])
        if c["basis"] == "direct":
            field = {"stance": "holder_id", "commitment": "promiser_id"}.get(c["kind"])
            if field and payload[field] not in speakers:
                raise ValidationError("Direct holder/promiser must be an evidence speaker")
        if 'reason_gaps' in c:
            gaps=c['reason_gaps']
            if (not isinstance(gaps,list) or not 1<=len(gaps)<=8 or c['domain']!='reality'
                    or not self._has_direct_stance_evidence(c)):
                raise ValidationError('Reason gaps require an independently sourced direct stance')
            for gap in gaps:
                if (not isinstance(gap,dict) or set(gap)!={'batch_id','candidate_key','reason_code'}
                        or gap['reason_code'] not in {'unknown_entity','invalid_candidate_group','reason_rejected',
                                                     'reason_deferred','reason_not_published'}):
                    raise ValidationError('Invalid unresolved reason receipt')
                _string(gap['batch_id'],'reason batch');_string(gap['candidate_key'],'reason candidate')
        if c["kind"] == "commitment":
            from . import commitments
            commitments.validate_payload(payload, refs, {r['source_id']:self.get_source(scope,r['source_id']) for r in refs},formation=commitment_formation)
        if c["kind"] == "commitment" and payload["state"] == "fulfilled":
            completion = payload.get("completion_evidence")
            if not isinstance(completion, list) or not completion:
                raise ValidationError("Fulfilled commitment requires completion evidence")
            evidence_ids = {ref["source_id"] for ref in refs}
            for proof in completion:
                if not isinstance(proof, dict) or proof.get("source_id") not in evidence_ids:
                    raise ValidationError("Completion evidence must reference quoted source_refs")
                source = self._record("sources", scope, proof["source_id"])
                kind = proof.get("kind")
                valid = (kind == "user_confirmation" and source["role"] == "user"
                         and source["speaker_id"] != payload["promiser_id"])
                valid = valid or (kind == "tool_result" and source["role"] == "tool"
                                  and source["speaker_id"] != payload["promiser_id"])
                if kind == 'host_delivery':
                    commitments.host_proof(self,scope,payload,proof)
                    valid = True
                if kind == "user_self_report":
                    speaker_kind = self._entity(scope, source["speaker_id"])["kind"].lower()
                    valid = (source["role"] == "user" and source["speaker_id"] == payload["promiser_id"]
                             and speaker_kind not in {"agent", "assistant", "companion", "bot", "ai"})
                if not valid:
                    raise ValidationError("AI self-report alone cannot prove completion")
        deps = c["dependencies"]
        if not isinstance(deps, list):
            raise ValidationError("dependencies must be a list")
        for dep in deps:
            if not isinstance(dep, dict):
                raise ValidationError("dependency must be a dict")
            dep_id = _string(dep.get("claim_id"), "dependency claim_id")
            _integer(dep.get("version"), "dependency version", 1)
            if dep_id == c["id"]:
                raise ValidationError("Claim cannot depend on itself")
            parent = self._record("claims", scope, dep_id)
            if not parent or parent["status"] != "published" or parent["version"] != dep["version"]:
                raise RevisionConflict("Dependency is unavailable or stale")
            if not self._dependencies_live(parent, {}):
                raise RevisionConflict("Transitive dependency is stale")
        from .introductions import bind_claim
        bind_claim(self,scope,c)
        from .attention_policy import inherit
        return inherit(self,scope,c)

    def add_claim(self, claim):
        if not isinstance(claim, dict):
            raise ValidationError("Claim must be a dict")
        with self._transaction(claim.get("scope_id")):
            c = self._validate_claim(claim)
            if c["status"] != "candidate" or c["version"] != 1:
                raise ValidationError("New claims must be candidate version 1")
            if self._record("claims", c["scope_id"], c["id"]) is not None:
                raise ValidationError("Claim ID already exists, including tombstones")
            self._db.execute("INSERT INTO claims VALUES (?,?,?)", (c["scope_id"], c["id"], _dump(c)))
            self._bump(c["scope_id"], "add_claim", c["id"], "candidate")
            return c

    def _required_claim(self, scope_id, claim_id):
        c = self._record("claims", scope_id, claim_id)
        if not c:
            raise ScopeError("Claim unavailable in this scope")
        return c

    def publish_claim(self, scope_id, claim_id, expected_revision, review_note):
        _string(review_note, "review_note")
        with self._transaction(scope_id, expected_revision):
            c = self._required_claim(scope_id, claim_id)
            if c.get("intake_batch_id"):
                raise ValidationError("Use the intake human-decision boundary for an intake candidate")
            return self._publish_reviewed(c)

    def _publish_reviewed(self, claim):
        if claim["status"] not in {"candidate", "needs_review"}:
            raise ValidationError("Only candidate/needs_review claims can be published")
        c = self._validate_claim(claim)
        c["status"] = "published"
        c["version"] += 1
        self._write_claim(c)
        self._bump(c["scope_id"], "publish_claim", c["id"], "published")
        return c

    def get_claim(self, scope_id, claim_id):
        with self._lock:
            self._scope(scope_id)
            return self._record("claims", scope_id, claim_id)

    def list_claims(self, scope_id):
        with self._lock:
            self._scope(scope_id)
            return self._claims(scope_id)

    def _write_intake(self, batch):
        self._db.execute("UPDATE intake_batches SET data=? WHERE scope_id=? AND id=?",
                         (_dump(batch), batch["scope_id"], batch["batch_id"]))

    def _required_intake(self, scope_id, batch_id):
        _string(batch_id, "batch_id")
        batch = self._record("intake_batches", scope_id, batch_id)
        if batch is None:
            raise ScopeError("Intake batch unavailable in this scope")
        return batch

    def _intake_sources_live(self, batch):
        for sid, version in batch["source_versions"].items():
            source = self._record("sources", batch["scope_id"], sid)
            if not source or source["status"] != "active" or source["version"] != version:
                raise RevisionConflict("Intake source version changed")

    def _begin_intake(self, scope_id, batch_id, envelopes, expected_revision, *, retry=False):
        """Save trusted inputs atomically. Replays do not repeat model work."""
        _integer(expected_revision, "expected_revision")
        if type(retry) is not bool:
            raise ValidationError("retry must be boolean")
        if not isinstance(batch_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", batch_id):
            raise ValidationError("batch_id must be an opaque 8..80 character identifier")
        if not isinstance(envelopes, list) or not 1 <= len(envelopes) <= 12:
            raise ValidationError("Intake requires 1..12 trusted messages")
        envelopes = json.loads(_dump(envelopes))
        fields = {"message_id", "speaker_id", "role", "text", "occurred_at", "domain"}
        ids, source_records = set(), []
        for item in envelopes:
            if not isinstance(item, dict) or set(item) != fields:
                raise ValidationError("Invalid trusted message envelope")
            mid = item["message_id"]
            if not isinstance(mid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", mid) or mid in ids:
                raise ValidationError("Message IDs must be unique opaque identifiers")
            ids.add(mid)
            _string(item["text"], "text")
            if (len(item["text"]) > 8000 or not isinstance(item["role"], str) or item["role"] not in SOURCE_ROLES
                    or not isinstance(item["domain"], str) or item["domain"] not in DOMAINS):
                raise ValidationError("Invalid or oversized trusted envelope")
            sid = "intake-source:" + mid
            source_records.append(dict(id=sid, source_id=sid, scope_id=scope_id,
                message_id=mid, speaker_id=item["speaker_id"], role=item["role"], origin="message",
                text=item["text"], occurred_at=_time(item["occurred_at"], "occurred_at"),
                domain=item["domain"], version=1, status="active", envelope=item))
        if sum(len(item["text"]) for item in envelopes) > 24000:
            raise ValidationError("Trusted batch text exceeds 24000 characters")
        fingerprint = hashlib.sha256(_dump(envelopes).encode()).hexdigest()
        with self._transaction(scope_id):
            old = self._db.execute("SELECT id,fingerprint,data FROM intake_batches WHERE scope_id=? AND id=?",
                                   (scope_id, batch_id)).fetchone()
            if old and old["fingerprint"] != fingerprint:
                raise ValidationError("Batch ID already belongs to different or deleted input")
            if old is None:
                old = self._db.execute("SELECT id,fingerprint,data FROM intake_batches WHERE scope_id=? AND fingerprint=?",
                                       (scope_id, fingerprint)).fetchone()
            if old:
                batch = json.loads(old["data"])
                if not retry:
                    return batch, False
                if batch["status"] not in {"model_error", "verification_error", "stale"}:
                    raise ValidationError("Only a failed intake batch can be explicitly retried")
                if self._scope(scope_id)["revision"] != expected_revision:
                    raise RevisionConflict("Scope revision changed")
                self._intake_sources_live(batch)
                batch.update(status="processing", attempt=batch["attempt"] + 1, diagnostics={})
                batch["processing_revision"] = self._bump(scope_id, "retry_intake", batch["batch_id"], "processing")
                self._write_intake(batch)
                return batch, True
            if self._scope(scope_id)["revision"] != expected_revision:
                raise RevisionConflict("Scope revision changed")
            for source in source_records:
                self._entity(scope_id, source["speaker_id"])
                previous = self._record("sources", scope_id, source["id"])
                if previous is not None:
                    if previous.get("status") != "active" or previous.get("envelope") != source["envelope"]:
                        raise ValidationError("Message ID belongs to changed or deleted evidence")
                    source["version"] = previous["version"]
                else:
                    self._db.execute("INSERT INTO sources VALUES (?,?,?)", (scope_id, source["id"], _dump(source)))
            batch = dict(id=batch_id, batch_id=batch_id, scope_id=scope_id, status="processing", attempt=1,
                source_versions={s["id"]: s["version"] for s in source_records}, candidate_ids=[],
                recommendations={}, human_decisions={}, issues=[], diagnostics={},
                warnings=["valid_time_requires_explicit_review", "correction_and_change_require_separate_review",
                          "model_recommendation_is_not_publication", "only_approved_candidates_can_be_published"])
            batch["processing_revision"] = self._bump(scope_id, "begin_intake", batch_id, "processing")
            self._db.execute("INSERT INTO intake_batches VALUES (?,?,?,?)",
                             (scope_id, batch_id, fingerprint, _dump(batch)))
            return batch, True

    def _finish_intake(self, scope_id, batch_id, attempt, claims, recommendations, issues,
                       diagnostics, expected_revision):
        with self._transaction(scope_id, expected_revision):
            batch = self._required_intake(scope_id, batch_id)
            if batch["status"] != "processing" or batch["attempt"] != attempt:
                raise RevisionConflict("Intake attempt changed")
            self._intake_sources_live(batch)
            if len({c["id"] for c in claims}) != len(claims) or set(recommendations) != {c["id"] for c in claims}:
                raise ValidationError("Candidate review coverage changed")
            # Insert provisionally so same-batch reason links can be validated.
            # Any bad member rolls back the entire candidate set and batch update.
            for claim in claims:
                if (claim["scope_id"] != scope_id or claim.get("status", "candidate") != "candidate"
                        or claim.get("version", 1) != 1 or self._record("claims", scope_id, claim["id"])):
                    raise ValidationError("Invalid new intake candidate")
                if any(ref["source_id"] not in batch["source_versions"] for ref in claim["source_refs"]):
                    raise ScopeError("Candidate references an unsubmitted source")
                claim = dict(claim, intake_batch_id=batch_id)
                self._db.execute("INSERT INTO claims VALUES (?,?,?)", (scope_id, claim["id"], _dump(claim)))
            for claim in claims:
                c = self._validate_claim(self._required_claim(scope_id, claim["id"]))
                self._write_claim(c)
            batch.update(status="ready", candidate_ids=[c["id"] for c in claims],
                         recommendations=recommendations, issues=issues, diagnostics=diagnostics)
            self._write_intake(batch)
            self._bump(scope_id, "complete_intake", batch_id, "ready")

    def _fail_intake(self, scope_id, batch_id, attempt, status, diagnostics):
        if status not in {"model_error", "verification_error", "stale"}:
            raise ValidationError("Unknown intake failure status")
        with self._transaction(scope_id):
            batch = self._required_intake(scope_id, batch_id)
            if batch["status"] != "processing" or batch["attempt"] != attempt:
                return
            batch.update(status=status, diagnostics=diagnostics)
            self._write_intake(batch)
            self._bump(scope_id, "fail_intake", batch_id, status)

    def get_intake_batch(self, scope_id, batch_id):
        """Explicit management view; includes full sources, never a reply packet."""
        with self._transaction(scope_id):
            batch = self._required_intake(scope_id, batch_id)
            batch["revision"] = self._scope(scope_id)["revision"]
            batch["sources"] = [self._record("sources", scope_id, sid) for sid in batch.get("source_versions", {})]
            batch["items"] = [{"claim": self._required_claim(scope_id, cid),
                "recommendation": batch["recommendations"][cid],
                "human_decision": batch["human_decisions"].get(cid)} for cid in batch.get("candidate_ids", [])]
            return batch

    def list_intake_batches(self, scope_id):
        with self._transaction(scope_id):
            revision = self._scope(scope_id)["revision"]
            result = []
            for row in self._db.execute("SELECT data FROM intake_batches WHERE scope_id=? ORDER BY id", (scope_id,)):
                b = json.loads(row[0])
                result.append(dict(batch_id=b["batch_id"], scope_id=scope_id, status=b["status"], revision=revision,
                    candidate_count=len(b.get("candidate_ids", [])), decided_count=len(b.get("human_decisions", {})),
                    issue_count=len(b.get("issues", [])), warnings=b.get("warnings", [])))
            return result

    def _decide_intake(self, scope_id, batch_id, decisions, expected_revision, review_note):
        _string(review_note, "review_note")
        if len(review_note) > 4096 or not isinstance(decisions, list) or not decisions or len(decisions) > 16:
            raise ValidationError("Invalid human review batch")
        with self._transaction(scope_id, expected_revision):
            batch = self._required_intake(scope_id, batch_id)
            if batch["status"] not in {"ready", "decided"}:
                raise ValidationError("Intake is not ready for human decisions")
            self._intake_sources_live(batch)
            checked, seen = [], set()
            for decision in decisions:
                if not isinstance(decision, dict) or set(decision) != {"claim_id", "action", "expected_claim_version"}:
                    raise ValidationError("Invalid human decision fields")
                cid, action = decision["claim_id"], decision["action"]
                if (not isinstance(cid, str) or cid in seen or cid not in batch["candidate_ids"]
                        or not isinstance(action, str) or action not in {"publish", "reject"}):
                    raise ValidationError("Unknown or duplicate intake decision")
                seen.add(cid)
                claim = self._required_claim(scope_id, cid)
                _integer(decision["expected_claim_version"], "expected_claim_version", 1)
                if claim["version"] != decision["expected_claim_version"]:
                    raise RevisionConflict("Intake candidate version changed")
                if claim["status"] != "candidate" or cid in batch["human_decisions"]:
                    raise ValidationError("Intake candidate was already decided or changed")
                if action == "publish" and batch["recommendations"][cid]["decision"] != "approve":
                    raise ValidationError("Only approved recommendations may be explicitly published")
                if action == "publish" and batch["recommendations"][cid].get("requires_consolidation"):
                    raise ValidationError("Candidate requires independent consolidation before collection")
                checked.append((claim, action))
            for claim, action in checked:
                if action == "publish":
                    c = self._publish_reviewed(claim)
                else:
                    c = dict(claim, status="retracted", version=claim["version"] + 1)
                    self._write_claim(c)
                    self._bump(scope_id, "reject_intake_candidate", c["id"], "retracted")
                batch["human_decisions"][c["id"]] = dict(action=action, claim_version=c["version"],
                    revision=self._scope(scope_id)["revision"], review_note=review_note)
            if len(batch["human_decisions"]) == len(batch["candidate_ids"]):
                batch["status"] = "decided"
            self._write_intake(batch)

    def _dependencies_live(self, claim, memo, visiting=None, *, moment=None, domains=None,
                           include_archived=False, proactive=False, require_known_time=False, observation_only=False):
        from . import commitments
        if (not commitments.live(self,claim) or commitments.pending_blocks(self,claim)
                or proactive and commitments.quiet(self,claim)):return False
        from .raw_corrections import overlaps
        from .provenance import selection_source
        if any(overlaps(selection_source(self,claim['scope_id'],r['source_id'],projected=True) or {}, r)
               for r in claim.get('source_refs', [])):return False
        if not observation_only:
            from .historical_corrections import excluded
            if excluded(claim,moment):return False
            from .temporal_revisions import time_live
            if not time_live(self,claim['scope_id'],claim,moment=moment):return False
            if claim.get('historical_only') and not require_known_time:return False
            if (moment is not None and claim.get('current_superseded_at')
                    and moment>=_instant(claim['current_superseded_at'])):return False
            if (require_known_time and moment is not None and claim.get('historical_uncertain_after')
                    and moment>_instant(claim['historical_uncertain_after'])):return False
            for sid,version in claim.get('historical_boundary_sources',{}).items():
                proof=self._record('sources',claim['scope_id'],sid)
                if not proof or proof.get('status')!='active' or proof['version']!=version:return False
            if claim.get('historical_boundary_contexts'):
                from .historical_corrections import assert_context
                from . import workflow
                try:
                    for context_id in claim['historical_boundary_contexts']:
                        assert_context(self,claim['scope_id'],workflow.read(self,claim['scope_id'],context_id))
                except (ValidationError,RevisionConflict):return False
        from . import assistant_intake,provenance
        refs=[r['source_id'] for r in claim.get('source_refs',[])]
        if assistant_intake.checking(self,claim['scope_id'],refs):return False
        if any(not provenance.for_claim(self,claim['scope_id'],claim,selection_source(self,claim['scope_id'],sid)) for sid in refs):
            return False
        key = (claim["scope_id"], claim["id"], claim["version"])
        if key in memo:
            return memo[key]
        from .introductions import claim_live
        if not claim_live(self,claim['scope_id'],claim,include_quiet=not proactive):
            memo[key]=False
            return False
        visiting = set() if visiting is None else visiting
        if key in visiting:
            return False
        visiting.add(key)
        for dep in claim.get("dependencies", []):
            parent = self._record("claims", claim["scope_id"], dep["claim_id"])
            if (not parent or parent.get('control_only') or parent["status"] != "published" or parent["version"] != dep["version"]
                    or (domains is not None and (parent.get("domain") not in domains or parent.get("basis") == "inferred"))
                    or (domains is not None and parent.get("archived") and not include_archived)
                    or (proactive and parent.get("no_proactive"))
                    or (require_known_time and not parent.get("valid_from"))
                    or (moment is not None and parent.get("valid_from") and moment < _instant(parent["valid_from"]))
                    or (moment is not None and any(parent.get(field) and moment >= _instant(parent[field])
                                                  for field in ("valid_until", "expires_at")))
                    or not self._dependencies_live(parent, memo, visiting, moment=moment, domains=domains,
                        include_archived=include_archived, proactive=proactive, require_known_time=require_known_time, observation_only=observation_only)):
                memo[key] = False
                visiting.discard(key)
                return False
        visiting.remove(key)
        memo[key] = True
        return True

    @_phase_memo
    def _held_claim_ids(self, scope_id):
        with self._lock:
            from .claim_corrections import effective_holds
            held = {cid for cid,_ in effective_holds(self,scope_id)}
            from .ephemeral import claim_holds
            return self._expand_held_claim_ids(scope_id,held|claim_holds(self,scope_id))

    def _expand_held_claim_ids(self, scope_id, held):
        """Live callers supply seeds; only their stored graph closure is reused."""
        with self._lock:
            return self._expanded_held_claim_ids(scope_id, tuple(sorted(set(held or ()))))

    @_phase_memo
    def _expanded_held_claim_ids(self, scope_id, held):
        # No permission/clock decision here. Writes and private claim views
        # invalidate or suspend this same synchronous data snapshot as before.
        with self._lock:
            held = self._dependent_ids(scope_id, held) if held else set()
            if held:
                # A reason is not the truth dependency of an independently
                # expressed attitude. Preserve its core expression while the
                # reason waits; derived/reported records keep the conservative
                # hold behavior. Explicit dependencies remain hard edges above.
                while True:
                    linked = {c['id'] for c in self._claims(scope_id)
                              if held.intersection(c.get('payload', {}).get('reason_ids', []))
                              and not self._has_direct_stance_evidence(c)} - held
                    # Pausing a contested proposition must not expose an older
                    # independently sourced copy of that very same proposition.
                    # This affects recall eligibility only, never deletion edges.
                    for claim_id in held:
                        claim = self._record("claims", scope_id, claim_id)
                        if claim and claim.get("payload") is not None:
                            linked.update(c["id"] for c in self._corroboration_family(scope_id, claim)
                                          if c["id"] not in held)
                    if not linked:
                        break
                    held = self._dependent_ids(scope_id, held | linked)
            return held

    def _has_direct_stance_evidence(self, claim):
        """Structural own-expression evidence, not a new semantic entailment test.

        Intake's existing content review supplies `basis=direct`. A model-derived
        stance or one registered with hard truth dependencies cannot use this
        exception. Mixed-speaker evidence remains conservative until separated.
        """
        if (claim.get("kind") != "stance" or claim.get("basis") != "direct"
                or claim.get("dependencies") or not claim.get("source_refs")):
            return False
        holder = claim.get("payload", {}).get("holder_id")
        if not holder:
            return False
        for ref in claim["source_refs"]:
            source = self._record("sources", claim["scope_id"], ref.get("source_id"))
            quote = ref.get("quote")
            if (not source or source.get("status") != "active" or source["speaker_id"] != holder
                    or source["role"] not in {"user", "assistant"}
                    or not isinstance(quote, str) or not quote or quote not in source["text"]):
                return False
        return True

    def reason_projection(self, scope_id, claim_or_id, *, eligible=None, blocked_reason_ids=(),
                          as_of=None, domains=("reality",), include_archived=False, proactive=False):
        """Separate a usable attitude from its usable causal explanations.

        The ordinary canonical selection shares the same phase/parameter
        snapshot as other readers; recursive evidence views still revalidate.
        `eligible` is an optional ID-to-claim narrowing snapshot, never an
        authority to restore stale evidence. `blocked_reason_ids` adds this
        request's conflict exclusions. Returned reasons are live canonical
        records; no claim, quote or source is rewritten or published here.

        When `expression_only` is true, callers must render only the supported
        structured stance core. The old assertion/full quote may still contain
        the unavailable cause and must not be reused as a current explanation.
        """
        from .admission import View
        lazy = isinstance(eligible, View)
        if eligible is not None and not lazy and not isinstance(eligible, dict):
            raise ValidationError("eligible must be an ID-to-claim mapping")
        if (not isinstance(blocked_reason_ids, (tuple, list, set, frozenset))
                or any(not isinstance(cid, str) or not cid for cid in blocked_reason_ids)):
            raise ValidationError("blocked_reason_ids must contain claim IDs")
        with self._lock:
            self._scope(scope_id)
            cid = claim_or_id.get("id") if isinstance(claim_or_id, dict) else claim_or_id
            _string(cid, "claim_id")
            claim = self._required_claim(scope_id, cid)
            if isinstance(claim_or_id, dict) and (claim_or_id.get("scope_id") != scope_id or
                    claim_or_id.get("version") != claim["version"]):
                raise RevisionConflict("Reason projection claim is stale or outside this scope")
            from .eligibility_cache import native_readonly,readonly
            borrowed=(native_readonly(self,scope_id)
                and type(self)._reason_projection_live is _DEFAULT_REASON_PROJECTION
                and '_reason_projection_live' not in self.__dict__)

            # 「全池 ∩ eligible」，直接用它，不再整池；参数不同就把视图整池化后照原样算。

            # 只当普通映射，整池化后走下面原来的收窄（跨 scope 的卡在那里被滤掉）。有效性每次读时核。
            same=(lazy and borrowed and as_of is None and eligible.owned_by(self, scope_id) and eligible.params ==
                  (tuple(sorted(set(domains))), bool(include_archived), bool(proactive)))
            if lazy and not same:eligible=eligible.full()
            records=() if same else (readonly(self,scope_id,as_of=as_of,domains=domains,
                include_archived=include_archived,proactive=proactive) if borrowed else
                self.eligible_claims(scope_id,as_of=as_of,domains=domains,
                    include_archived=include_archived,proactive=proactive))
            live = eligible if same else {c["id"]: c for c in records}
            if eligible is not None and not same:
                live = {key: c for key, c in live.items() if isinstance(eligible.get(key), dict)
                        and eligible[key].get("scope_id") == scope_id
                        and eligible[key].get("version") == c["version"]}
            result=self._reason_projection_live(scope_id, claim, live, blocked_reason_ids=blocked_reason_ids,
                as_of=as_of, proactive=proactive)
            return deepcopy(result) if borrowed else result

    def _reason_projection_live(self, scope_id, claim, live, *, blocked_reason_ids=(), as_of=None, proactive=False):
        """Internal same-lock snapshot projection; public entry revalidates eligibility."""
        cid = claim['id']
        blocked = set(blocked_reason_ids)
        from .admission import View

        live = live.without(blocked) if isinstance(live, View) else {key: c for key, c in live.items() if key not in blocked}
        claim_eligible = cid in live
        independent = claim_eligible and self._has_direct_stance_evidence(claim)
        from . import causal_links
        reason_ids = list(dict.fromkeys(causal_links.original_ids(self,scope_id,claim)))
        available = causal_links.usable_original_ids(self,scope_id,claim,live) if claim_eligible else []
        missing = [rid for rid in reason_ids if rid not in available]
        links=causal_links.view(self,scope_id,claim,live,as_of=as_of,proactive=proactive) if independent else []
        available=list(dict.fromkeys(available+[r['reason_id'] for r in links]))
        repaired={r['gap_id'] for r in links}
        return {"claim_eligible": claim_eligible, "independent_stance": independent,
                "eligible_reason_ids": available, "missing_reason_ids": missing,
                "reasons": [live[rid] for rid in available],
                "reason_links":links,
                "retired_reason_ids":sorted(causal_links.blocked(self,scope_id,claim)),
                "unresolved_reasons": [g for g in claim.get('reason_gaps',[]) if causal_links.gap_id(claim,g) not in repaired],
                "expression_only": independent and causal_links.quote_risk(self,scope_id,claim,live)}

    @_read_batch
    def eligible_claims(self, scope_id, *, as_of=None, domains=("reality",),
                        include_archived=False, proactive=False):
        return self._select_claims(scope_id,as_of=as_of,domains=domains,
            include_archived=include_archived,proactive=proactive,borrow=False)

    def _eligible_claim_inputs(self, scope_id, *, as_of=None, domains=("reality",),
                               include_archived=False, proactive=False):
        """Private owned snapshot, never a public mutable return value."""
        return self._select_claims(scope_id,as_of=as_of,domains=domains,
            include_archived=include_archived,proactive=proactive,borrow=True)

    def _select_claims(self, scope_id, *, as_of, domains, include_archived, proactive, borrow):
        if not isinstance(domains, (tuple, list, set, frozenset)) or any(d not in DOMAINS for d in domains):
            raise ValidationError("domains must contain known domains")
        domains = set(domains)
        as_of = _time(as_of, "as_of") if as_of is not None else None
        from .eligibility_cache import select, native_readonly
        with self._lock:
            self._scope(scope_id)
            shared = native_readonly(self, scope_id)
            def compute():
                result = self._eligible_claims_uncached(scope_id,as_of=as_of,domains=domains,
                    include_archived=include_archived,proactive=proactive,
                    **({'_borrow_stored':True} if shared else {}))
                # A public miss must not expose either the raw input pool or a
                # private eligible snapshot. Empty domain queries copy nothing.
                return deepcopy(result) if shared and not borrow else result
            return select(self, scope_id, (as_of, tuple(sorted(domains)), bool(include_archived), bool(proactive)),
                compute,_borrow=borrow and shared)

    def _eligible_claims_uncached(self, scope_id, *, as_of, domains, include_archived, proactive,
                                  _claim_inputs=None,_borrow_stored=False):
        """Original filter, also used by every special or uncached proof view."""
        moment = _instant(as_of) if as_of is not None else datetime.now(timezone.utc)
        from .assistant_intake import selection
        with self._lock, selection(self,scope_id):
            self._scope(scope_id)
            result, memo = [], {}
            held = self._held_claim_ids(scope_id)
            from . import selection_inputs
            leaf_inputs = selection_inputs.prepare(self, scope_id, claim_inputs=_claim_inputs)
            records = (_claim_inputs if _claim_inputs is not None else
                       selection_inputs.metadata_claims(self,scope_id) if _borrow_stored else self._claims(scope_id))
            for c in records:
                allowed = c["status"] == "published" or (as_of is not None and c["status"] == "superseded")
                if (c['id'] in held or c.get('control_only') or not allowed or c.get("domain") not in domains or c.get("basis") == "inferred"
                        or (as_of is None and c.get('historical_only'))
                        or (c.get("archived") and not include_archived)
                        or (proactive and c.get("no_proactive"))
                        or (as_of is not None and not c.get("valid_from"))):
                    continue
                if c.get("valid_from") and moment < _instant(c["valid_from"]):
                    continue
                if any(c.get(field) and moment >= _instant(c[field]) for field in ("valid_until", "expires_at")):
                    continue
                # An explicitly changed current expression can have an unknown
                # actual onset. This is a knowledge boundary, not valid_until:
                # never extend the previous stance past the later expression.
                if c.get("current_superseded_at") and moment >= _instant(c["current_superseded_at"]):
                    continue
                if (as_of is not None and c.get("historical_uncertain_after") and
                        moment > _instant(c["historical_uncertain_after"])):
                    continue
                if selection_inputs.leaf(self, scope_id, c, leaf_inputs):
                    result.append(c)
                    continue
                if as_of is None and selection_inputs.commitment_leaf(self, scope_id, c, leaf_inputs,
                                                                      proactive=proactive, memo=memo):
                    result.append(c)
                    continue
                if not self._dependencies_live(c, memo, moment=moment, domains=domains,
                    include_archived=include_archived, proactive=proactive, require_known_time=as_of is not None):
                    continue
                from .provenance import selection_source, selection_history
                sources = [selection_source(self,scope_id,r['source_id']) for r in c['source_refs']]
                if not all(s and s["status"] != "deleted" for s in sources):
                    continue
                # Evidence of an utterance remains true when its content is
                # withheld. Publishing a card's wording is still an output.
                if any(s.get('role')=='assistant' and s.get('provenance') is not None
                       and selection_history(self,scope_id,r['source_id']) is not True
                       for r,s in zip(c['source_refs'],sources)):continue
                from .raw_corrections import overlaps
                if any(overlaps(s, ref) for s, ref in zip(sources, c["source_refs"])):
                    continue
                result.append(c)
            return result

    def _dependent_ids(self, scope_id, seeds):
        reached = set(seeds)
        claims = self._claims(scope_id)
        while True:
            added = {c["id"] for c in claims if c["id"] not in reached and any(
                dep["claim_id"] in reached for dep in c.get("dependencies", []))}
            if not added:
                return reached
            reached.update(added)

    def _invalidate(self, scope_id, seeds):
        descendants = self._dependent_ids(scope_id, seeds) - set(seeds)
        for claim_id in descendants:
            c = self._required_claim(scope_id, claim_id)
            if c["status"] in {"deleted", "retracted"}:
                continue
            c["status"] = "needs_review"
            c["version"] += 1
            self._write_claim(c)
            self._db.execute("DELETE FROM embeddings WHERE scope_id=? AND claim_id=?", (scope_id, claim_id))
        return sorted(descendants)

    def revise_claim(self, scope_id, old_id, new_claim, mode, expected_revision):
        if mode not in {"correction", "change"}:
            raise ValidationError("mode must be correction or change")
        with self._transaction(scope_id, expected_revision):
            return self._revise_reviewed(scope_id, old_id, new_claim, mode)

    @staticmethod
    def _expression_payload(claim):
        # Reasons remain separately evidenced links; they cannot change who
        # holds an attitude, its aspect, direction or explicitly stated strength.
        return {k: v for k, v in claim["payload"].items()
                if k != "reason_ids" and not (k == "intensity" and v is None)}

    def _corroboration_family(self, scope_id, old):
        """Only explicit navigation connects repeated observations, not similarity."""
        peers = {c["id"]: c for c in self._claims(scope_id)
                 if all(c.get(k) == old.get(k) for k in ("kind", "domain", "basis"))
                 and c.get("payload") is not None
                 and self._expression_payload(c) == self._expression_payload(old)}
        reached = {old["id"]}
        while True:
            linked = {cid for cid, c in peers.items()
                      if c.get("corroborates") in reached}
            # An erased original leaves only its opaque navigation ID. Two
            # surviving equal-content observations can still share that link;
            # no erased source text is consulted or recreated.
            linked.update(peers[r]["corroborates"] for r in reached
                          if r in peers and peers[r].get("corroborates"))
            added = linked - reached
            if not added:
                return [peers[cid] for cid in sorted(reached) if cid in peers]
            reached.update(added)

    def _expression_observed_at(self, claim):
        from .claim_lineage import expression_refs
        sources = [self._record("sources", claim["scope_id"], r["source_id"])
                   for r in expression_refs(self,claim['scope_id'],claim)]
        if not sources or any(not s or s.get("status") != "active" for s in sources):
            raise ValidationError("Expression evidence is unavailable")
        if claim["kind"] == "stance":
            holder = claim["payload"]["holder_id"]
            if any(s["speaker_id"] != holder or s["role"] not in {"user", "assistant"}
                   for s in sources):
                raise ValidationError("A reaffirmed/current stance requires its holder's own sources")
        return max((s["occurred_at"] for s in sources), key=_instant)

    def _expression_observation_order(self, claim, observed_at):
        # A trusted host insertion order breaks coarse-date/timestamp ties. It
        # describes when evidence reached this ledger, never when a feeling began.
        orders = []
        from .claim_lineage import expression_refs
        for ref in expression_refs(self,claim['scope_id'],claim):
            row = self._db.execute("SELECT rowid,data FROM sources WHERE scope_id=? AND id=?",
                                   (claim["scope_id"], ref["source_id"])).fetchone()
            if row and _instant(json.loads(row["data"])["occurred_at"]) == _instant(observed_at):
                orders.append(row["rowid"])
        return max(orders)

    def _prepare_expression(self, scope_id, old_id, new_claim):
        """Caller has already reviewed meaning and owns the write transaction."""
        if not self._db.in_transaction:
            raise ValidationError("Reviewed expression requires a write transaction")
        old = self._required_claim(scope_id, old_id)
        if old["status"] != "published":
            raise ValidationError("Only a current published claim can be reaffirmed or changed")
        if not isinstance(new_claim, dict):
            raise ValidationError("Claim must be a dict")
        data = dict(new_claim)
        # A new utterance does not lift a user's retention/visibility choices.
        for flag in ("archived", "no_proactive"):
            if flag in data and type(data[flag]) is not bool:
                raise ValidationError(f"{flag} must be boolean")
            data[flag] = bool(old.get(flag)) or data.get(flag, False)
        from .attention_policy import inherit_lineage
        inherit_lineage(old,data)
        expiry = _time(data.get("expires_at"), "expires_at", optional=True)
        expiries = [v for v in (old.get("expires_at"), expiry) if v]
        data["expires_at"] = min(expiries, key=_instant) if expiries else None
        new = self._validate_claim(data)
        if new["scope_id"] != scope_id:
            raise ScopeError("Expression scope mismatch")
        if new["status"] != "candidate" or new["version"] != 1:
            raise ValidationError("Expression must start as candidate version 1")
        if self._record("claims", scope_id, new["id"]) is not None:
            raise ValidationError("Expression needs a new claim ID")
        if any(new[k] != old[k] for k in ("kind", "domain", "basis")):
            raise ValidationError("Expression cannot cross kind, domain or attribution basis")
        if new["basis"] != "direct":
            raise ValidationError("Automatic reaffirmation/current change needs direct evidence")
        family = self._corroboration_family(scope_id, old)
        evidence_ids = {r["source_id"] for c in family for r in c.get("source_refs", [])}
        if evidence_ids.intersection(r["source_id"] for r in new["source_refs"]):
            raise ValidationError("Same-source repetition is not a new confirmation")
        family_ids = {c["id"] for c in family}
        if any(d["claim_id"] in family_ids for d in new["dependencies"]):
            raise ValidationError("New direct evidence cannot depend on the corroborated claim")
        observed_at = self._expression_observed_at(new)
        previous = [self._expression_observed_at(c) for c in family if c["status"] == "published"]
        previous += [c["valid_from"] for c in family if c["status"] == "published" and c.get("valid_from")]
        if previous and _instant(observed_at) < max(map(_instant, previous)):
            raise ValidationError("Late evidence requires temporal review")
        # Model-supplied timestamps cannot become authoritative observation dates.
        new["observed_at"] = observed_at
        new["observation_order"] = self._expression_observation_order(new, observed_at)
        return old, new, family

    def _record_reaffirmation(self, scope_id, old_id, new_claim):
        """Persist a reviewed new expression, never a stronger/derived old truth.

        Caller owns the transaction and semantic review. Canonical structured
        content must match exactly; paraphrase/ambiguity needs a separate review.
        """
        old, new, _family = self._prepare_expression(scope_id, old_id, new_claim)
        if new["kind"] == "stance":
            _string(new["payload"].get("aspect"), "aspect")
        if self._expression_payload(old) != self._expression_payload(new):
            raise ValidationError("Reaffirmation cannot change identity, aspect, polarity or intensity")
        if any(new.get(field) for field in ("valid_from", "valid_until")):
            raise ValidationError("Reaffirmation observation time does not establish an effective interval")
        new["corroborates"] = old_id  # Navigation, deliberately not dependencies.
        new["reaffirmation"] = {"observed_at": new["observed_at"], "truth_gain": False}
        new["status"] = "published"
        self._db.execute("INSERT INTO claims VALUES (?,?,?)", (scope_id, new["id"], _dump(new)))
        self._bump(scope_id, "record_reaffirmation", new["id"], "published")
        return new

    def _change_current_expression(self, scope_id, old_id, new_claim):
        """Replace the current projection without inventing when it really changed."""
        old, new, family = self._prepare_expression(scope_id, old_id, new_claim)
        if new["kind"] != "stance" or new["domain"] != "reality":
            raise ValidationError("Unknown-onset current change is limited to direct reality stances")
        for field in ("holder_id", "target_id", "aspect"):
            _string(new["payload"].get(field), field)
            if old["payload"].get(field) != new["payload"][field]:
                raise ValidationError("Current change cannot cross holder, target or aspect")
        if new["payload"]["polarity"] == "unknown":
            raise ValidationError("An ambiguous attitude is not an explicit current change")
        polarity_changed = old["payload"]["polarity"] != new["payload"]["polarity"]
        intensity_changed = (new["payload"].get("intensity") is not None and
                             old["payload"].get("intensity") != new["payload"]["intensity"])
        if not polarity_changed and not intensity_changed:
            raise ValidationError("Unchanged or unspecified attitude strength is not a current change")
        if any(new.get(field) for field in ("valid_from", "valid_until")):
            raise ValidationError("Use the dated change path for a known effective interval")
        for prior in family:
            if prior["status"] != "published":
                continue
            observed_at = self._expression_observed_at(prior)
            if (_instant(observed_at) == _instant(new["observed_at"]) and
                    self._expression_observation_order(prior, observed_at) >= new["observation_order"]):
                raise ValidationError("Current expression must follow the previous host observation")
        affected = self._dependent_ids(scope_id, {c["id"] for c in family})
        if any(d["claim_id"] in affected for d in new["dependencies"]):
            raise RevisionConflict("Current change cannot depend on the invalidated branch")
        new["temporal_basis"] = "current_expression"
        new["revises"] = {"claim_id": old_id, "mode": "change", "effective_at": None}
        new["status"] = "published"
        last_confirmation = max((self._expression_observed_at(c) for c in family
                                 if c["status"] == "published"), key=_instant)
        for prior in family:
            if prior["status"] != "published":
                continue
            qualifier_before=deepcopy(prior)
            prior.update(status="superseded", version=prior["version"] + 1,
                         superseded_by=new["id"], current_superseded_at=new["observed_at"])
            # An open old interval cannot prove continuity across the unknown
            # change date. Preserve genuinely closed historical intervals; for
            # open ones retain the last explicit confirmation at its precision.
            if not prior.get("valid_until"):
                prior["historical_uncertain_after"] = last_confirmation
            from . import qualifiers
            qualifiers.close_history(self,scope_id,qualifier_before,prior)
            self._write_claim(prior)
            self._db.execute("DELETE FROM embeddings WHERE scope_id=? AND claim_id=?", (scope_id, prior["id"]))
        self._invalidate(scope_id, {c["id"] for c in family})
        self._db.execute("INSERT INTO claims VALUES (?,?,?)", (scope_id, new["id"], _dump(new)))
        revision=self._bump(scope_id, "change_current_expression", old_id, "superseded")
        from .claim_lineage import record
        record(self,scope_id,[c for c in family if c.get('superseded_by')==new['id']],new,'change',revision)
        return new

    def _revise_reviewed(self, scope_id, old_id, new_claim, mode, *, person_recovery_id=None):
        """Internal only: caller holds the write transaction and human review boundary."""
        old = self._required_claim(scope_id, old_id)
        qualifier_before=deepcopy(old)
        allowed = {"published"} if mode == "change" else {"candidate", "published", "needs_review"}
        from . import historical_corrections
        historical=historical_corrections.is_target(self,scope_id,old)
        if historical:
            if mode!='correction':raise ValidationError('An old interval cannot become a new current change')
            new_claim=historical_corrections.inherit(self,scope_id,old,new_claim)
            allowed.add('superseded')
        if person_recovery_id is not None:
            from . import person_recovery
            recovery=person_recovery.live(self,scope_id,person_recovery_id,base_id=old_id)
            if (mode!='correction' or new_claim.get('person_role_recovery_id')!=person_recovery_id
                or new_claim.get('person_split_root')!=recovery['entity_id']
                or new_claim.get('person_split_roles')!=recovery['role_fields']
                or person_recovery._content(old,recovery['role_fields'])!=person_recovery._content(new_claim,recovery['role_fields'])):
                raise ValidationError('A role recovery cannot restore arbitrary content')
            allowed.add('retracted')
        if old["status"] not in allowed:
            raise ValidationError("Claim cannot be revised from this state")
        if mode == "correction":
            if not isinstance(new_claim, dict):
                raise ValidationError("Claim must be a dict")
            new_claim = dict(new_claim)
            # Correcting content does not implicitly lift existing limits.
            # Relaxing retention/visibility is a separate reviewed operation.
            for field in ("archived", "no_proactive", "expires_at", "dependencies", "valid_from", "valid_until"):
                new_claim.setdefault(field, old.get(field))
            from .attention_policy import inherit_lineage
            inherit_lineage(old,new_claim)
            for boundary in ('valid_from','valid_until'):
                receipt=old.get(boundary+'_calendar')
                if receipt and new_claim.get(boundary)==old.get(boundary):
                    new_claim[boundary+'_calendar']=deepcopy(receipt)
                    new_claim.setdefault('historical_boundary_sources',{}).update(receipt['source_versions'])
            if old.get('temporal_heads'):
                if any(new_claim.get(k)!=old.get(k) for k in ('valid_from','valid_until')):
                    raise ValidationError('Use a time revision to change managed boundaries')
                from .temporal_revisions import inherit as inherit_time
                inherit_time(old,new_claim)
            for field in ("archived", "no_proactive"):
                if old[field] and new_claim[field] is False:
                    raise ValidationError("Use set_policy to relax a correction's existing policy")
            expiry = _time(new_claim["expires_at"], "expires_at", optional=True)
            if old.get("expires_at") and (expiry is None or _instant(expiry) > _instant(old["expires_at"])):
                raise ValidationError("Use set_expiry to extend or clear a correction's existing expiry")
        from .commitments import validate_transition
        validate_transition(self,old,new_claim,mode)
        from .commitments import formation_refs
        new = self._validate_claim(new_claim,commitment_formation=formation_refs(self,old) if old['kind']=='commitment' else None)
        if new["scope_id"] != scope_id:
            raise ScopeError("Revision scope mismatch")
        if new["status"] != "candidate" or new["version"] != 1:
            raise ValidationError("Replacement must start as candidate version 1")
        if self._record("claims", scope_id, new["id"]) is not None:
            raise ValidationError("Replacement needs a new claim ID")
        family = [c for c in self._corroboration_family(scope_id, old)
                  if c["status"] == "published" or c["id"] == old_id or historical and c['status']=='superseded']
        family_ids = {c["id"] for c in family}
        affected = self._dependent_ids(scope_id, family_ids)
        if any(dep["claim_id"] in affected for dep in new["dependencies"]):
            raise RevisionConflict("Replacement cannot depend on the invalidated branch")
        if mode == "change":
            if not new["valid_from"]:
                raise ValidationError("A true change requires new valid_from")
            if old.get("valid_from") and _instant(new["valid_from"]) <= _instant(old["valid_from"]):
                raise ValidationError("Change must begin after the previous interval starts")
            if old.get("valid_until") and _instant(new["valid_from"]) > _instant(old["valid_until"]):
                raise ValidationError("Change cannot extend the previous validity interval")
            for prior in family:
                if ((prior.get("reaffirmation") or prior.get("temporal_basis") == "current_expression") and
                        _instant(new["valid_from"]) <= _instant(self._expression_observed_at(prior))):
                    raise ValidationError("Change conflicts with a later direct expression")
                if prior["id"] == old_id:
                    continue
                if (prior.get("valid_from") and _instant(new["valid_from"]) <= _instant(prior["valid_from"])):
                    raise ValidationError("Change predates a corroborated validity interval")
            old["valid_until"] = new["valid_from"]
            if new.get('valid_from_calendar'):
                old['valid_until_calendar']=deepcopy(new['valid_from_calendar'])
                old.setdefault('historical_boundary_sources',{}).update(new['valid_from_calendar']['source_versions'])
            old["status"] = "superseded"
        else:
            old["status"] = "retracted"
        old["version"] += 1
        old["superseded_by"] = new["id"]
        new["status"] = "published"
        new["revises"] = {"claim_id": old_id, "mode": mode}
        if mode=="change":
            from . import qualifiers
            qualifiers.close_history(self,scope_id,qualifier_before,old)
        self._write_claim(old)
        for prior in family:
            if prior["id"] != old_id:
                if mode == "change":
                    qualifier_before=deepcopy(prior)
                    prior.update(status="superseded", version=prior["version"] + 1,
                                 superseded_by=new["id"], valid_until=new["valid_from"])
                    if new.get('valid_from_calendar'):
                        prior['valid_until_calendar']=deepcopy(new['valid_from_calendar'])
                        prior.setdefault('historical_boundary_sources',{}).update(new['valid_from_calendar']['source_versions'])
                    qualifiers.close_history(self,scope_id,qualifier_before,prior)
                else:
                    # Its independent source is not erased/retracted merely
                    # because another observation was corrected. Recheck the
                    # identical proposition before allowing it back into recall.
                    prior.update(status="needs_review", version=prior["version"] + 1,
                                 review_required_by={"claim_id": old_id, "mode": "correction"})
                self._write_claim(prior)
            self._db.execute("DELETE FROM embeddings WHERE scope_id=? AND claim_id=?", (scope_id, prior["id"]))
        self._invalidate(scope_id, family_ids)
        self._db.execute("INSERT INTO claims VALUES (?,?,?)", (scope_id, new["id"], _dump(new)))
        revision=self._bump(scope_id, "revise_claim", old_id, old["status"])
        from .claim_lineage import record
        record(self,scope_id,[old]+[c for c in family if c['id']!=old_id and mode=='change'],new,mode,revision)
        return new
    def retract_claim(self, scope_id, claim_id, expected_revision, reason):
        """Withdraw an unsupported claim without inventing its replacement.

        The source remains available to separately reviewed claims. Retraction
        is not archival and is never eligible in historical or opt-in views.
        There is no automatic undo: a later independently reviewed claim uses
        a new ID, and invalidated derivatives are not silently restored.
        """
        _string(reason, "reason")
        if len(reason) > 4096:
            raise ValidationError("reason must be at most 4096 characters")
        with self._transaction(scope_id, expected_revision):
            return self._retract_reviewed(scope_id, claim_id, reason)

    def _retract_reviewed(self, scope_id, claim_id, reason):
        """Internal only: caller supplies the transaction and explicit review boundary."""
        c = self._required_claim(scope_id, claim_id)
        previous = c.get("retraction")
        if c["status"] == "retracted" and isinstance(previous, dict) and previous.get("reason") == reason:
            return dict(claim_id=claim_id, status="retracted", claim_version=c["version"],
                        invalidated_claim_ids=[], revision=self._scope(scope_id)["revision"], changed=False)
        if c["status"] not in {"candidate", "published", "superseded", "needs_review"}:
            raise ValidationError("Claim cannot be retracted from this state or its reason overwritten")
        c["status"] = "retracted"
        c["version"] += 1
        invalidated = self._invalidate(scope_id, {claim_id})
        self._db.execute("DELETE FROM embeddings WHERE scope_id=? AND claim_id=?", (scope_id, claim_id))
        revision = self._bump(scope_id, "retract_claim", claim_id, "retracted")
        # Free text stays with the erasable claim, never the audit ledger.
        c["retraction"] = {"reason": reason, "revision": revision}
        self._write_claim(c)
        return dict(claim_id=claim_id, status="retracted", claim_version=c["version"],
                    invalidated_claim_ids=invalidated, revision=revision, changed=True)
    def set_expiry(self, scope_id, claim_id, *, expected_revision, expires_at, reason):
        """Set or explicitly clear retention expiry without changing content.

        This does not change factual valid time, publication state, attitude,
        or dependencies. Descendants inherit the current expiry at admission.
        """
        expiry = _time(expires_at, "expires_at", optional=True)
        _string(reason, "reason")
        if len(reason) > 4096:
            raise ValidationError("reason must be at most 4096 characters")
        with self._transaction(scope_id, expected_revision):
            c = self._required_claim(scope_id, claim_id)
            if c["status"] in {"retracted", "deleted"}:
                raise ValidationError("Cannot change expiry of a retracted or deleted claim")
            if c.get("expires_at") == expiry:
                return c
            c["expires_at"] = expiry
            revision = self._bump(scope_id, "set_expiry", claim_id, c["status"])
            c["expiry_review"] = {"reason": reason, "revision": revision}
            self._write_claim(c)
            return c

    def set_policy(self, scope_id, claim_id, *, expected_revision, archived=None, no_proactive=None):
        for flag in (archived, no_proactive):
            if flag is not None and type(flag) is not bool:
                raise ValidationError("Policy fields must be boolean or None")
        if archived is None and no_proactive is None:
            raise ValidationError("No policy change supplied")
        with self._transaction(scope_id, expected_revision):
            c = self._required_claim(scope_id, claim_id)
            if c["status"] == "deleted":
                raise ValidationError("Cannot change a deleted claim")
            default_replaced=no_proactive is not None and c.pop('historical_default_quiet',False)
            if no_proactive is not None and c.get('attention_policy_ids'):
                c['attention_base_no_proactive']=no_proactive
                no_proactive=True
                self._write_claim(c)
            changes = {key: value for key, value in (("archived", archived), ("no_proactive", no_proactive))
                       if value is not None and c[key] != value}
            if not changes and not default_replaced:
                return c
            c.update(changes)
            self._write_claim(c)
            # Visibility changes invalidate answer snapshots, not factual content.
            # Descendants inherit these gates recursively at admission and become
            # eligible again when the policy is restored. Content revisions and
            # erasure still invalidate them through their separate paths.
            self._bump(scope_id, "set_policy", claim_id, c["status"])
            return c

    def set_embedding(self, scope_id, claim_id, model_id, vector, expected_claim_version):
        with self._transaction(scope_id):
            self._set_embedding(scope_id,claim_id,model_id,vector,expected_claim_version)

    def _set_embedding(self, scope_id, claim_id, model_id, vector, expected_claim_version):
        """Caller owns transaction, including the shared fact/note batch commit."""
        _string(model_id, "model_id")
        _integer(expected_claim_version, "expected_claim_version", 1)
        if (not isinstance(vector, (list, tuple)) or not vector
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in vector)):
            raise ValidationError("vector must be nonempty finite numbers")
        if not any(v != 0 for v in vector):
            raise ValidationError("Zero vectors have no cosine direction")
        c = self._required_claim(scope_id, claim_id)
        if c["version"] != expected_claim_version or c["status"] not in {"published", "superseded"}:
            raise RevisionConflict("Embedding claim version is stale or not usable")
        if not self._dependencies_live(c, {}):
            raise RevisionConflict("Embedding dependencies are stale")
        self._db.execute("INSERT INTO embeddings VALUES (?,?,?,?,?) ON CONFLICT(scope_id,claim_id,model_id) "
                         "DO UPDATE SET claim_version=excluded.claim_version,vector=excluded.vector",
                         (scope_id, claim_id, model_id, c["version"], _dump(list(vector))))
        self._bump(scope_id, "set_embedding", claim_id, "indexed")

    def get_embedding(self, scope_id, claim_id, model_id):
        with self._lock:
            self._scope(scope_id)
            c = self._record("claims", scope_id, claim_id)
            if not c or c["status"] not in {"published", "superseded"} or not self._dependencies_live(c, {}):
                return None
            row = self._db.execute("SELECT * FROM embeddings WHERE scope_id=? AND claim_id=? AND model_id=?",
                                   (scope_id, claim_id, model_id)).fetchone()
            if row is None or row["claim_version"] != c["version"]:
                return None
            return dict(scope_id=scope_id, claim_id=claim_id, model_id=model_id,
                        claim_version=row["claim_version"], version=row["claim_version"], vector=json.loads(row["vector"]))

    def delete_source(self, scope_id, source_id, expected_revision):
        with self._transaction(scope_id, expected_revision):
            source = self._record("sources", scope_id, source_id)
            if not source:
                raise ScopeError("Source unavailable in this scope")
            from .provenance import erasure_sources
            originals=[json.loads(row['data']) for row in self._db.execute(
                "SELECT data FROM sources WHERE scope_id=?",(scope_id,))]
            erased=erasure_sources(self,scope_id,source_id,originals)
            claims=self._claims(scope_id)
            records={r['id']:json.loads(r['data']) for r in self._db.execute(
                'SELECT id,data FROM workflow_records WHERE scope_id=?',(scope_id,))}
            # Close the existing source/card/product graph before erasing any
            # prose. A displayed card may withhold its original quotation, so
            # its reply has a direct object edge but no direct source edge.
            from .introductions import records as identity_records
            mentions={r['id']:r for r in identity_records(self,scope_id)}
            while True:
                direct={c['id'] for c in claims if any(r['source_id'] in erased for r in c.get('source_refs',[]))
                    or any(erased.intersection(mentions.get(d['mention_id'],{}).get('source_versions',{}))
                           for d in c.get('identity_dependencies',[]))}
                affected=self._dependent_ids(scope_id,direct)
                removed_records={rid for rid,r in records.items() if erased.intersection(r.get('source_versions',{}))
                                 or affected.intersection(r.get('claim_versions',{}))}
                objects={'claim-control:'+cid for cid in affected}|removed_records
                while True:
                    added={rid for rid,r in records.items() if any(o['id'] in objects for o in
                        r.get('material_dependencies',{}).get('provenance',{}).get('direct_objects',[]))}
                    if added<=removed_records:break
                    removed_records.update(added);objects.update(added)
                consumers={s['id'] for s in originals if s.get('role')=='assistant' and any(
                    o['id'] in objects for o in (s.get('provenance') or {}).get('direct_objects',[]))}
                expanded=erasure_sources(self,scope_id,source_id,originals,derived=erased|consumers)
                if expanded==erased:break
                erased=expanded
            from .source_reextraction import capture_erasure as capture_reextraction
            capture_reextraction(self,scope_id,[self._required_claim(scope_id,cid) for cid in affected],erased,mentions)
            from .person_recovery import capture_erasure
            capture_erasure(self,scope_id,affected)
            from .source_retention import capture_erasure as capture_source_retention
            capture_source_retention(self,scope_id,[self._required_claim(scope_id,cid) for cid in affected],erased)
            from . import qualifiers
            qualifiers.capture_erasure(self,scope_id,affected)
            for claim_id in affected:
                c = self._required_claim(scope_id, claim_id)
                tombstone = dict(id=claim_id, scope_id=scope_id, version=c["version"] + 1, status="deleted")
                self._write_claim(tombstone)
                self._db.execute("DELETE FROM embeddings WHERE scope_id=? AND claim_id=?", (scope_id, claim_id))
                self._db.execute("DELETE FROM memory_levels WHERE scope_id=? AND claim_id=?", (scope_id, claim_id))
                self._db.execute("DELETE FROM maintenance_members WHERE scope_id=? AND claim_id=?", (scope_id, claim_id))
            # Independent source-unit decisions depend on their correction proof.
            # Erasing it removes only that projection annotation, never the old guard.
            for original in self._db.execute("SELECT id,data FROM sources WHERE scope_id=?",(scope_id,)).fetchall():
                if original['id'] in erased:continue
                value=json.loads(original['data']);changed=False
                from .provenance import controls_expression
                if any(e['source_id'] in erased and controls_expression(self,scope_id,e,value.get('text','')) for e in (value.get('provenance') or {}).get('direct_sources',[])):
                    # Keep the independent utterance, erase copied input
                    # annotations; opaque direct handles continue to withhold it.
                    for field in ('host_material_receipts','material_dependencies','host_source_fingerprints','causal_dependencies'):
                        value.pop(field,None)
                    value['provenance']['identity']={}
                    value['provenance']['identity_views']=[]
                    value['provenance']['direct_objects']=[]
                    value['input_erased']=True;changed=True
                for guard in value.get('retired_restrictions',[]):
                    if guard.get('correction_source_id') in erased and guard.get('preserved_units'):
                        guard.pop('preserved_units');changed=True
                if changed:self._db.execute("UPDATE sources SET data=? WHERE scope_id=? AND id=?",(_dump(value),scope_id,original['id']))
            from .archive_boundary import erase_archived_sources
            erase_archived_sources(self,scope_id,[self._record('sources',scope_id,sid) for sid in erased])
            for sid in erased:
                self._db.execute("DELETE FROM aliases WHERE scope_id=? AND source_id=?",(scope_id,sid))
                previous=self._record('sources',scope_id,sid)
                tombstone=dict(id=sid,source_id=sid,scope_id=scope_id,version=previous['version']+1,status='deleted')
                self._db.execute("UPDATE sources SET data=? WHERE scope_id=? AND id=?",(_dump(tombstone),scope_id,sid))
            for row in self._db.execute("SELECT id,data FROM intake_batches WHERE scope_id=?", (scope_id,)).fetchall():
                batch = json.loads(row["data"])
                if erased.intersection(batch.get("source_versions", {})):
                    # Review notes/issues may discuss any message in the batch.
                    # Erase the whole batch review record, not unrelated claims.
                    redacted = dict(id=row["id"], batch_id=row["id"], scope_id=scope_id, status="deleted")
                    self._db.execute("UPDATE intake_batches SET fingerprint=NULL,data=? WHERE scope_id=? AND id=?",
                                     (_dump(redacted), scope_id, row["id"]))
            for row in self._db.execute("SELECT id,data FROM review_runs WHERE scope_id=?", (scope_id,)).fetchall():
                run = json.loads(row["data"])
                if (erased.intersection(run.get("source_versions", {}))
                        or affected.intersection(run.get("claim_versions", {}))
                        or affected.intersection(run.get("claims", {}))):
                    # A bounded review may include a derived claim without its
                    # upstream source. Erase those snapshots and notes as well.
                    redacted = dict(run_id=row["id"], scope_id=scope_id, kind=run["kind"], status="deleted")
                    self._db.execute("UPDATE review_runs SET data=? WHERE scope_id=? AND id=?",
                                     (_dump(redacted), scope_id, row["id"]))
            for row in self._db.execute("SELECT id,kind,data FROM workflow_records WHERE scope_id=?", (scope_id,)).fetchall():
                record = json.loads(row['data'])
                if (row['id'] in removed_records or erased.intersection(record.get('source_versions', {}))
                        or affected.intersection(record.get('claim_versions', {}))):
                    # A delivery is an independently observed event, even if
                    # a background item seen before it was later erased. Strip
                    # the input copies while keeping its own non-erased speech.
                    if row['kind'] in {'host_delivery','assistant_entry'} and record.get('status')=='sent':
                        own=record.get('source_id') or 'assistant-source:'+str(record.get('turn_id'))
                        if own not in erased:
                            keep=('id','kind','status','turn_id','source_id','user_id','companion_id','session_id',
                                'delivered_at','resolved_at','attempt','evidence','journaled','body','body_sha256',
                                'calendar_timezone','source_context','event_kind','parent_turn_id')
                            redacted={k:record[k] for k in keep if k in record}
                            redacted.update(source_versions={own:1},claim_versions={},input_erased=True)
                        else:redacted=dict(id=row['id'],kind=row['kind'],status='deleted')
                    elif row['kind']=='recap':
                        remaining={sid:v for sid,v in record.get('source_versions',{}).items() if sid not in erased}
                        keep=('id','kind','user_id','companion_id','created_at','attempts','calls','retry_history')
                        redacted={k:record[k] for k in keep if k in record}
                        # Calls can contain generated text; retain counts only.
                        redacted['calls']=[{'redacted':True} for _ in record.get('calls',[])]
                        redacted.update(status='stale',source_ids=list(remaining),source_versions=remaining,
                            fingerprints={},selected_source_ids=[],item_ids=[],note_ids=[],coverage={},
                            reason_code='source_erased_rebuild_from_remaining')
                    elif row['kind']=='legacy_evidence_audit':
                        # Deletion erases prose/proofs, not an already spent
                        # candidate allowance in the approved audit scope.
                        redacted={k:record[k] for k in ('entry_id','claim_id','user_id','companion_id','target_id') if k in record}
                        redacted.update(id=row['id'],kind=row['kind'],status='deleted')
                    else:redacted=dict(id=row['id'],kind=row['kind'],status='deleted')
                    self._db.execute("UPDATE workflow_records SET data=? WHERE scope_id=? AND id=?",
                        (_dump(redacted),scope_id,row['id']))
            # A deleted correction is not permission to revive its old attribution.
            # Holds contain IDs only and survive until an evidence-backed resolution.
            rev = self._bump(scope_id, "delete_source", source_id, "deleted")
            return dict(source_id=source_id, status="deleted", deleted_claim_ids=sorted(affected), revision=rev)

    def history(self, scope_id):
        with self._lock:
            self._scope(scope_id)
            return [dict(row) for row in self._db.execute(
                "SELECT * FROM operations WHERE scope_id=? ORDER BY revision", (scope_id,))]

    @_phase_memo
    def _memory_levels(self,scope_id):
        """Read the layer catalogue alone; no export or history traversal."""
        with self._lock:
            self._scope(scope_id)
            return [json.loads(row[0]) for row in self._db.execute(
                'SELECT data FROM memory_levels WHERE scope_id=? ORDER BY claim_id',(scope_id,))]

    def export_scope(self, scope_id):
        """Portable JSON data, including minimal tombstones; no import or backups."""
        # One database snapshot, including when another store instance is writing.
        with self._lock:
            own_transaction = not self._db.in_transaction
            if own_transaction:
                self._db.execute("BEGIN")
            try:
                scope = dict(self._scope(scope_id))
                result = {
                    "format": "companion-memory-export", "version": 1,
                    "scope": scope,
                    "entities": self.list_entities(scope_id,raw=True),
                    "retrieval_bridge_maintenance": {kind:[json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind=? ORDER BY id",(scope_id,kind))]
                        for kind in ('retrieval_bridge_audit','retrieval_bridge_audit_scan','retrieval_bridge_audit_batch','retrieval_bridge_assessment')},
                    "retrieval_bridges": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='retrieval_bridge' ORDER BY id", (scope_id,))],
                    "identity_mentions": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='identity_mention' ORDER BY id", (scope_id,))],
                    "identity_revisions": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='identity_revision' ORDER BY id", (scope_id,))],
                    "identity_heads": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='identity_head' ORDER BY id", (scope_id,))],
                    "person_links": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='person_link' ORDER BY id", (scope_id,))],
                    "person_link_heads": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='person_link_head' ORDER BY id", (scope_id,))],
                    "person_link_holds": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='person_link_hold' ORDER BY id", (scope_id,))],
                    "person_splits": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='person_split' ORDER BY id", (scope_id,))],
                    "person_split_heads": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='person_split_head' ORDER BY id", (scope_id,))],
                    "person_split_holds": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='person_split_hold' ORDER BY id", (scope_id,))],
                    "source_reextractions": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='source_reextraction' ORDER BY id", (scope_id,))],
                    "person_role_recoveries": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='person_role_recovery' ORDER BY id", (scope_id,))],
                    "claim_revision_edges": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='claim_revision_edge' ORDER BY id", (scope_id,))],
                    "qualifier_reviews": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='qualifier_review' ORDER BY id", (scope_id,))],
                    "preference_topics": {kind:[json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind=? ORDER BY id", (scope_id,kind))]
                        for kind in ('preference_topics','preference_topic_audit_scan','preference_topic_audit','preference_topic_audit_batch')},
                    "qualifier_guards": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='qualifier_guard' ORDER BY id", (scope_id,))],
                    "identity_scope_review": {kind:[json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind=? ORDER BY id", (scope_id,kind))]
                        for kind in ('identity_scope_review','identity_scope_audit_scan','identity_scope_audit','identity_scope_audit_batch')},
                    "qualifier_backfill": {kind:[json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind=? ORDER BY id", (scope_id,kind))]
                        for kind in ('qualifier_scan','qualifier_task','qualifier_batch','qualifier_audit_scan','qualifier_audit','qualifier_audit_batch')},
                    "person_assignments": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='person_assignment' ORDER BY id", (scope_id,))],
                    "reason_links": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='reason_link' ORDER BY id", (scope_id,))],
                    "reason_guards": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='reason_guard' ORDER BY id", (scope_id,))],
                    "reflections": {kind:[json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind=? ORDER BY id", (scope_id,kind))]
                        for kind in ('reflection','reflection_correction','reflection_review_batch','note_policy','note_maintenance','note_usage','note_importance','note_importance_head')},
                    "diary_adapter": {kind:[json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind=? ORDER BY id",(scope_id,kind))]
                        for kind in ('diary_cursor','diary_delta')},
                    "recap_items": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='recap_item' ORDER BY id",(scope_id,))],
                    "assistant_query_heads": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='assistant_query_head' ORDER BY id",(scope_id,))],
                    "sources": [_decode_record("sources", row[0]) for row in self._db.execute(
                        "SELECT data FROM sources WHERE scope_id=? ORDER BY id", (scope_id,))],
                    "legacy_entries": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind='legacy_entry' ORDER BY id", (scope_id,))],
                    "legacy_new_evidence": {kind:[json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind=? ORDER BY id", (scope_id,kind))]
                        for kind in ('legacy_evidence_link','legacy_evidence_audit','legacy_evidence_audit_scan','legacy_evidence_audit_batch')},
                    "claim_correction_workflow": {kind:[json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind=? ORDER BY id", (scope_id,kind))]
                        for kind in ('claim_hold','claim_hold_release','claim_hold_resolution','correction_lookup','correction_impact')},
                    "claim_recall_holds": [list(row) for row in self._db.execute(
                        "SELECT claim_id,source_id FROM recall_holds WHERE scope_id=? ORDER BY claim_id,source_id",(scope_id,))],
                    "aliases": self.list_aliases(scope_id),
                    "claims": self._claims(scope_id),
                    "intake_batches": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM intake_batches WHERE scope_id=? ORDER BY id", (scope_id,))],
                    "review_runs": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM review_runs WHERE scope_id=? ORDER BY id", (scope_id,))],
                    "memory_levels": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM memory_levels WHERE scope_id=? ORDER BY claim_id", (scope_id,))],
                    "history": self.history(scope_id),
                    "knowledge_history": [json.loads(row[0]) for row in self._db.execute(
                        "SELECT data FROM workflow_records WHERE scope_id=? AND kind IN ('knowledge_epoch','knowledge_version','knowledge_head','source_received','knowledge_clock','knowledge_clock_issue') ORDER BY rowid", (scope_id,))],
                    "embeddings": {"included": False, "rebuildable": True},
                }
                if own_transaction:
                    self._db.execute("COMMIT")
                return result
            except Exception:
                if own_transaction:
                    self._db.execute("ROLLBACK")
                raise

    def _write_review_run(self, run):
        self._db.execute("UPDATE review_runs SET data=? WHERE scope_id=? AND id=?",
                         (_dump(run), run["scope_id"], run["run_id"]))

    def _required_review_run(self, scope_id, run_id):
        _string(run_id, "run_id")
        run = self._record("review_runs", scope_id, run_id)
        if run is None:
            raise ScopeError("Review run unavailable in this scope")
        return run

    def _review_run_live(self, run, *, claims=True):
        for sid, version in run.get("source_versions", {}).items():
            source = self._record("sources", run["scope_id"], sid)
            if not source or source["status"] != "active" or source["version"] != version:
                raise RevisionConflict("Review source version changed")
        if claims:
            for cid, version in run.get("live_versions", {}).items():
                c = self._record("claims", run["scope_id"], cid)
                if not c or c["version"] != version or c["status"] == "deleted":
                    raise RevisionConflict("Review claim version changed")

    def begin_review_run(self, scope_id, run_id, kind, input_data, claim_ids,
                         expected_revision, *, retry=False, source_ids=None):
        """Persist bounded review input, not permission to mutate its claims."""
        if (kind not in {"consolidation", "maintenance", "hierarchy", "conversation"} or not isinstance(run_id, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", run_id) or type(retry) is not bool):
            raise ValidationError("Invalid review run identity")
        if (not isinstance(input_data, dict) or len(_dump(input_data)) > 65536
                or not isinstance(claim_ids, list) or len(claim_ids) > 128
                or any(not isinstance(cid, str) for cid in claim_ids)
                or len(set(claim_ids)) != len(claim_ids)):
            raise ValidationError("Invalid bounded review inputs")
        if source_ids is not None and (not isinstance(source_ids, list) or len(source_ids) > 128
                or any(not isinstance(sid, str) or not sid for sid in source_ids)
                or len(set(source_ids)) != len(source_ids)):
            raise ValidationError("Invalid review source IDs")
        fingerprint_data = [kind, input_data, claim_ids]
        if source_ids is not None:
            fingerprint_data.append(source_ids)
        fingerprint = hashlib.sha256(_dump(fingerprint_data).encode()).hexdigest()
        with self._transaction(scope_id):
            previous = self._record("review_runs", scope_id, run_id)
            if previous:
                if previous.get("fingerprint") != fingerprint:
                    raise ValidationError("Run ID belongs to different or deleted input")
                if not retry:
                    return previous, False
                if previous["status"] not in {"model_error", "verification_error", "stale"}:
                    raise ValidationError("Only a failed run can be explicitly retried")
            _integer(expected_revision, "expected_revision")
            if self._scope(scope_id)["revision"] != expected_revision:
                raise RevisionConflict("Scope revision changed")
            snapshots, versions, sources = {}, {}, {}
            for sid in source_ids or []:
                source = self._record("sources", scope_id, sid)
                if not source or source["status"] != "active":
                    raise RevisionConflict("Review source is not active")
                sources[sid] = source["version"]
            for cid in claim_ids:
                c = self._required_claim(scope_id, cid)
                if c["status"] == "deleted":
                    raise RevisionConflict("Deleted claims cannot be reviewed")
                snapshots[cid], versions[cid] = c, c["version"]
                for ref in c.get("source_refs", []):
                    source = self._record("sources", scope_id, ref["source_id"])
                    if not source or source["status"] != "active":
                        raise RevisionConflict("Review source is not active")
                    sources[source["id"]] = source["version"]
            run = dict(run_id=run_id, scope_id=scope_id, kind=kind, status="processing",
                attempt=previous["attempt"] + 1 if previous else 1, fingerprint=fingerprint,
                input=json.loads(_dump(input_data)), claim_versions=versions,
                live_versions=dict(versions), source_versions=sources, claims=snapshots,
                proposals=[], decisions={}, diagnostics={})
            run["processing_revision"] = self._bump(scope_id, "begin_review_run", run_id, "processing")
            if previous:
                self._write_review_run(run)
            else:
                self._db.execute("INSERT INTO review_runs VALUES (?,?,?)", (scope_id, run_id, _dump(run)))
            return run, True

    def apply_hierarchy_run(self, scope_id, run_id, *, expected_revision):
        """Persist reviewed levels without rewriting their canonical facts or sources."""
        with self._transaction(scope_id, expected_revision):
            run = self._required_review_run(scope_id, run_id)
            if run["kind"] != "hierarchy" or run["status"] not in {"ready", "applied"}:
                raise ValidationError("A completed hierarchy review is required")
            self._review_run_live(run)
            if run["status"] == "applied":
                return dict(run, revision=self._scope(scope_id)["revision"])
            if (len(run["proposals"]) != len(run["claim_versions"])
                    or set(p.get("claim_id") for p in run["proposals"]) != set(run["claim_versions"])):
                raise ValidationError("Hierarchy review must cover its complete input")
            for p in run["proposals"]:
                c = self._required_claim(scope_id, p["claim_id"])
                from .hierarchy import valid_level
                if c["status"] != "published" or not valid_level(p.get('level'),p.get('category')):
                    raise ValidationError("Only published facts receive a memory level")
                if p["level"] == "L3" and (p.get("review_decision") != "approve"
                        or c["basis"] != "direct" or c["domain"] != "reality" and p.get('category')!='creative'
                        or not p.get("source_refs") or p.get("category") == "ordinary"):
                    raise ValidationError("Core promotion lacks reviewed direct evidence")
                if any(ref not in c["source_refs"] for ref in p.get("source_refs", [])):
                    raise ValidationError("Promotion evidence must come from the canonical fact")
                prior_row = self._db.execute("SELECT data FROM memory_levels WHERE scope_id=? AND claim_id=?",
                                             (scope_id, c["id"])).fetchone()
                prior = json.loads(prior_row[0]) if prior_row else None
                preserve_core=bool(prior and prior['claim_version']==c['version'] and prior['level']=='L3')
                # Only per-claim IDs/versions and enum metadata survive separately.
                # Batch rationale may mention other sources, so remains in the
                # erasable review run rather than the durable level designation.
                designation = dict(claim_id=c["id"], claim_version=c["version"],
                    level=p["level"], category=p["category"], run_id=run_id,
                    source_versions={ref["source_id"]: run["source_versions"][ref["source_id"]]
                                     for ref in c["source_refs"]}, decision_origin="model_reviewed_auto")
                if preserve_core:
                    designation['level']='L3'
                    if designation['category']=='ordinary' or c['domain']!='reality' and designation['category']!='creative':
                        designation.update(category_review_pending=designation['category'],category=prior['category'])
                self._db.execute("INSERT OR REPLACE INTO memory_levels VALUES (?,?,?)",
                                 (scope_id, c["id"], _dump(designation)))
            run["status"] = "applied"
            run["decision_origin"] = "model_reviewed_auto"
            run["applied_revision"] = self._bump(scope_id, "apply_hierarchy", run_id, "applied")
            self._write_review_run(run)
            return dict(run, revision=run["applied_revision"])

    def finish_review_run(self, scope_id, run_id, attempt, proposals, diagnostics, expected_revision):
        if (not isinstance(proposals, list) or len(proposals) > 128
                or any(not isinstance(p, dict) or not isinstance(p.get("proposal_id"), str) for p in proposals)
                or len({p["proposal_id"] for p in proposals}) != len(proposals)
                or len(_dump([proposals, diagnostics])) > 200000):
            raise ValidationError("Invalid bounded review proposals")
        with self._transaction(scope_id, expected_revision):
            run = self._required_review_run(scope_id, run_id)
            if run["status"] != "processing" or run["attempt"] != attempt:
                raise RevisionConflict("Review attempt changed")
            self._review_run_live(run)
            run.update(proposals=json.loads(_dump(proposals)), diagnostics=json.loads(_dump(diagnostics)), status="ready")
            run["approval_revision"] = self._bump(scope_id, "complete_review_run", run_id, "ready")
            self._write_review_run(run)

    def fail_review_run(self, scope_id, run_id, attempt, status, diagnostics):
        if status not in {"model_error", "verification_error", "stale"}:
            raise ValidationError("Invalid review failure status")
        with self._transaction(scope_id):
            run = self._required_review_run(scope_id, run_id)
            if run["status"] != "processing" or run["attempt"] != attempt:
                return
            run.update(status=status, diagnostics=json.loads(_dump(diagnostics)))
            self._write_review_run(run)
            self._bump(scope_id, "fail_review_run", run_id, status)

    def get_review_run(self, scope_id, run_id):
        with self._lock:
            self._scope(scope_id)
            return dict(self._required_review_run(scope_id, run_id), revision=self._scope(scope_id)["revision"])

    def list_review_runs(self, scope_id, *, kind=None):
        with self._lock:
            self._scope(scope_id)
            rows = [json.loads(r[0]) for r in self._db.execute(
                "SELECT data FROM review_runs WHERE scope_id=? ORDER BY id", (scope_id,))]
            return [dict(r, revision=self._scope(scope_id)["revision"]) for r in rows if kind is None or r["kind"] == kind]

    def decide_consolidation(self, scope_id, run_id, *, expected_revision, decisions, review_note,
                             decision_origin="confirmed_form"):
        """One reviewed decision transaction; automatic callers retain every gate."""
        if decision_origin not in {"confirmed_form", "model_reviewed_auto"}:
            raise ValidationError("Unknown consolidation decision origin")
        _string(review_note, "review_note")
        if len(review_note) > 4096 or not isinstance(decisions, list) or not 1 <= len(decisions) <= 16:
            raise ValidationError("Invalid consolidation decisions")
        with self._transaction(scope_id, expected_revision):
            run = self._required_review_run(scope_id, run_id)
            if run["kind"] != "consolidation" or run["status"] not in {"ready", "decided"}:
                raise ValidationError("Consolidation is not ready")
            if run["approval_revision"] != expected_revision:
                raise RevisionConflict("Consolidation snapshot changed; propose again")
            self._review_run_live(run)
            proposals = {p["proposal_id"]: p for p in run["proposals"]}
            seen, selected, old_snapshots, writers = set(), [], {}, set()
            for decision in decisions:
                if (not isinstance(decision, dict) or set(decision) - {"proposal_id", "action", "effective_at"}
                        or not {"proposal_id", "action"} <= set(decision)
                        or decision["proposal_id"] not in proposals or decision["proposal_id"] in seen
                        or decision["proposal_id"] in run["decisions"]
                        or decision["action"] not in {"apply", "reject"}):
                    raise ValidationError("Invalid or already decided consolidation item")
                pid = decision["proposal_id"]; seen.add(pid); proposal = proposals[pid]
                if decision["action"] == "apply" and proposal.get("application_blocked_reason"):
                    raise ValidationError("Host-blocked relation requires a new independent review")
                candidate = self._required_claim(scope_id, proposal["incoming_id"])
                if candidate["version"] != proposal["incoming_version"] or candidate["status"] != "candidate":
                    raise RevisionConflict("Incoming candidate changed")
                oid = proposal["old_id"]
                if oid:
                    old = self._required_claim(scope_id, oid)
                    # A prior explicit decision in this same run may already have
                    # revised a comparison-only context. Global OCC and live_versions
                    # above still reject any intervening external change.
                    own_context_change = (proposal["relation"] == "coexist" or
                        (decision["action"] == "reject" and bool(proposal.get("application_blocked_reason")))) and any(
                        p["old_id"] == oid and p["relation"] in {"correction", "change", "withdraw"}
                        and run["decisions"].get(p["proposal_id"], {}).get("action") == "apply"
                        for p in run["proposals"])
                    if own_context_change:
                        old = run["claims"][oid]
                    if old["version"] != proposal["old_version"] or old["status"] not in {"published", "superseded"}:
                        raise RevisionConflict("Old claim changed")
                    old_snapshots[oid] = old
                    if decision["action"] == "apply" and proposal["relation"] in {"correction", "change", "withdraw"}:
                        if oid in writers:
                            raise ValidationError("Selected proposals contain competing writes to one old claim")
                        writers.add(oid)
                selected.append((decision, proposal))
            for decision, proposal in selected:
                if (decision["action"] == "apply" and proposal["relation"] in {"duplicate", "corroboration"}
                        and proposal["old_id"] in writers):
                    raise ValidationError("Reconfirmation of a simultaneously revised claim needs separate review")
            for decision, proposal in selected:
                pid = decision["proposal_id"]
                new = self._required_claim(scope_id, proposal["incoming_id"])
                if new["version"] != proposal["incoming_version"] or new["status"] != "candidate":
                    raise RevisionConflict("Incoming candidate changed")
                batch = self._required_intake(scope_id, new["intake_batch_id"])
                self._intake_sources_live(batch)
                if new["id"] in batch["human_decisions"]:
                    raise RevisionConflict("Incoming candidate already decided")
                relation = proposal["relation"]
                # Coexistence reads context from the transaction-start snapshot;
                # it does not write or reaffirm that old claim. Other relations
                # still use the current record and its unchanged version gate.
                old = (old_snapshots.get(proposal["old_id"]) if relation == "coexist" else
                       self._required_claim(scope_id, proposal["old_id"]) if proposal["old_id"] else None)
                result_id = None
                effect = "incoming_rejected"
                if decision["action"] == "apply":
                    if proposal["recommendation"]["decision"] != "approve" or relation == "uncertain":
                        raise ValidationError("Only independently approved definite relations can be applied")
                    intake_review = batch["recommendations"][new["id"]]
                    content_error = _consolidation_content_error(intake_review, relation)
                    if content_error:
                        raise ValidationError(content_error)
                    if old:
                        if old["version"] != proposal["old_version"] or old["status"] not in {"published", "superseded"}:
                            raise RevisionConflict("Old claim changed")
                        if old["status"] == "superseded" and relation in {"correction", "change"}:
                            raise ValidationError("Historical revision with a successor needs separate review")
                        if relation in {"duplicate", "correction", "change", "corroboration", "withdraw"} and (old["domain"] != new["domain"] or (relation != "withdraw" and old["kind"] != new["kind"])):
                            raise ValidationError("Consolidation cannot cross claim kind or domain")
                    if relation in {"duplicate", "correction", "change", "corroboration", "withdraw"} and not old:
                        raise ValidationError("Relation requires an old claim")
                    if relation in {"coexist", "corroboration", "withdraw"}:
                        if "effective_at" in decision:
                            raise ValidationError("Only change accepts an effective time")
                        if relation == "corroboration":
                            # Navigation only: the new evidence is not derived from the old source.
                            new["corroborates"] = old["id"]
                            effect = "additional_observation_collected"
                        elif relation == "withdraw":
                            # The review note remains in the source-erasable run, not copied
                            # to the old claim whose own source may survive this new evidence.
                            self._retract_reviewed(scope_id, old["id"], "explicit_consolidation_withdrawal")
                            withdrawn = self._required_claim(scope_id, old["id"])
                            withdrawn["withdrawal_review"] = {"run_id": run_id, "evidence_claim_id": new["id"]}
                            self._write_claim(withdrawn)
                            effect = "old_attribution_withdrawn_negative_record_collected"
                        else:
                            effect = "separate_record_collected"
                        new = self._publish_reviewed(new); result_id = new["id"]
                    else:
                        if relation in {"correction", "change"}:
                            fields = ("scope_id", "kind", "basis", "domain", "assertion", "payload", "source_refs")
                            replacement = {k: new[k] for k in fields}
                            replacement["id"] = "consolidated:" + run_id + ":" + pid
                            for field in ("archived", "no_proactive", "expires_at", "dependencies", "valid_from", "valid_until"):
                                replacement[field] = old.get(field)
                            for flag in ("archived", "no_proactive"):
                                replacement[flag] = old[flag] or new[flag]
                            expiries = [c["expires_at"] for c in (old, new) if c.get("expires_at")]
                            replacement["expires_at"] = min(expiries, key=_instant) if expiries else None
                            if relation == "change":
                                replacement["valid_from"] = _time(decision.get("effective_at"), "effective_at")
                                replacement["valid_until"] = new.get("valid_until")
                            elif "effective_at" in decision:
                                raise ValidationError("Only change accepts an effective time")
                            revised = self._revise_reviewed(scope_id, old["id"], replacement, relation)
                            result_id = revised["id"]
                            effect = "old_error_replaced" if relation == "correction" else "history_extended"
                            revised["consolidation_review"] = dict(run_id=run_id, origin=decision_origin,
                                effective_at=replacement["valid_from"] if relation == "change" else None)
                            self._write_claim(revised)
                        elif "effective_at" in decision:
                            raise ValidationError("Only change accepts an effective time")
                        new = dict(new, status="retracted", version=new["version"] + 1)
                        if relation == "duplicate":
                            effect = "duplicate_candidate_withdrawn"
                        new["duplicate_of" if relation == "duplicate" else "consolidated_into"] = old["id"] if relation == "duplicate" else result_id
                        self._write_claim(new)
                        self._invalidate(scope_id, {new["id"]})
                        self._bump(scope_id, "consolidate_candidate", new["id"], "retracted")
                else:
                    if "effective_at" in decision:
                        raise ValidationError("Reject does not accept an effective time")
                    new = dict(new, status="retracted", version=new["version"] + 1)
                    self._write_claim(new); self._invalidate(scope_id, {new["id"]})
                    self._bump(scope_id, "reject_consolidation", new["id"], "retracted")
                receipt = dict(action=decision["action"], relation=relation, effect=effect, claim_version=new["version"],
                    result_claim_id=result_id, review_note=review_note, origin=decision_origin,
                    effective_at=decision.get("effective_at"), revision=self._scope(scope_id)["revision"])
                run["decisions"][pid] = receipt
                batch["human_decisions"][new["id"]] = {k: v for k, v in dict(receipt, action="consolidate", run_id=run_id).items() if k != "review_note"}
                if len(batch["human_decisions"]) == len(batch["candidate_ids"]):
                    batch["status"] = "decided"
                self._write_intake(batch)
            run["live_versions"] = {cid: self._required_claim(scope_id, cid)["version"] for cid in run["live_versions"]}
            run["status"] = "decided" if len(run["decisions"]) == len(run["proposals"]) else "ready"
            run["approval_revision"] = self._bump(scope_id, "decide_consolidation", run_id, run["status"])
            self._write_review_run(run)
        return self.get_review_run(scope_id, run_id)

    def assert_review_run_current(self, scope_id, run_id):
        """A saved projection is a view, never an independently authoritative fact."""
        with self._lock:
            self._scope(scope_id)
            run = self._required_review_run(scope_id, run_id)
            if run["status"] not in {"ready", "decided"}:
                raise RevisionConflict("Review run is not current and complete")
            self._review_run_live(run)
            if run["kind"] == "maintenance":
                for cid, snapshot in run["claims"].items():
                    expected = snapshot
                    receipts = [r for r in run["decisions"].values() if r.get("claim_id") == cid
                                and r.get("action") == "archive" and r.get("restored") is False]
                    if receipts:
                        receipt = receipts[0]
                        before = {k: snapshot[k] for k in ("archived", "no_proactive")}
                        if (len(receipts) != 1 or receipt.get("applied_version") != snapshot["version"]
                                or receipt.get("before") != before or before["archived"] is not False):
                            raise RevisionConflict("Own archival receipt no longer matches its snapshot")
                        # Only this recorded archival is exempt. A later policy
                        # toggle cannot masquerade as our own effect even if it
                        # happens to restore the same flags. Index writes do not
                        # alter this content/presentation projection.
                        later_policy = self._db.execute(
                            "SELECT 1 FROM operations WHERE scope_id=? AND object_id=? AND revision>? "
                            "AND operation IN ('set_policy','maintenance_archive','restore_maintenance') LIMIT 1",
                            (scope_id, cid, receipt["applied_revision"])).fetchone()
                        if later_policy:
                            raise RevisionConflict("Visibility changed after this run's own archival")
                        expected = dict(snapshot, archived=True)
                    timeouts=[r for r in run['decisions'].values() if r.get('claim_id')==cid and r.get('action')=='commitment_timeout']
                    if timeouts:
                        from . import workflow, commitments
                        receipt=workflow.read(self,scope_id,timeouts[0]['timeout_id'])
                        if len(timeouts)!=1 or not receipt or receipt.get('before')!=snapshot or receipt.get('after')!=timeouts[0]['after']:
                            raise RevisionConflict('Timeout receipt no longer matches its snapshot')
                        expected=timeouts[0]['after']
                        if not commitments.quiet(self,expected):raise RevisionConflict('Timeout inputs changed')
                    if self._required_claim(scope_id, cid) != expected:
                        raise RevisionConflict("Saved projection content or visibility changed")
            return dict(run, revision=self._scope(scope_id)["revision"])

    def apply_maintenance_run(self, scope_id, run_id, *, expected_revision, proposal_ids=None):
        with self._transaction(scope_id, expected_revision):
            from .hierarchy import view as hierarchy_view
            core_ids = set(hierarchy_view(self, scope_id)["l3_claim_ids"])
            run = self._required_review_run(scope_id, run_id)
            if run["kind"] != "maintenance" or run["status"] not in {"ready", "decided"}:
                raise ValidationError("Maintenance run is not ready")
            self._review_run_live(run)
            proposals = {p["proposal_id"]: p for p in run["proposals"]}
            chosen = list(proposals) if proposal_ids is None else proposal_ids
            if (not isinstance(chosen, list) or any(not isinstance(pid, str) or pid not in proposals for pid in chosen)
                    or len(set(chosen)) != len(chosen)):
                raise ValidationError("Invalid maintenance proposal selection")
            policy = run["input"].get("policy", {})
            now = _instant(_time(run["input"].get("now"), "now"))
            for pid in chosen:
                if pid in run["decisions"]:
                    continue
                proposal = proposals[pid]
                if set(proposal) != {"proposal_id", "claim_id", "expected_claim_version", "action", "reason_code"}:
                    raise ValidationError("Invalid maintenance proposal")
                cid = proposal["claim_id"]
                if cid not in run["claim_versions"]:
                    raise ScopeError("Maintenance claim is outside reviewed input")
                c = self._required_claim(scope_id, cid)
                if c["version"] != proposal["expected_claim_version"] or c != run["claims"][cid]:
                    raise RevisionConflict("Maintenance claim changed")
                if proposal['action']=='commitment_timeout':
                    from .commitments import timeout
                    run['decisions'][pid]=timeout(self,c,run['input']['now'],run_id)
                    run['live_versions'][cid]=run['decisions'][pid]['applied_version']
                    continue
                if (proposal["action"] != "archive" or c["status"] not in {"published", "superseded"}
                        or c["archived"] or c["kind"] == "stance" or cid in core_ids or cid in policy.get("protected_claim_ids", [])
                        or (c["kind"] == "commitment" and c["payload"]["state"] in {"open", "unknown"})):
                    raise ValidationError("Maintenance cannot alter a protected or ineligible claim")
                reason = proposal["reason_code"]
                valid = (reason == "expired" and policy.get("auto_archive_expired") is True
                         and c.get("expires_at") and _instant(c["expires_at"]) <= now)
                valid = valid or (reason == "superseded" and policy.get("auto_archive_superseded") is True
                                  and c["status"] == "superseded")
                if not valid:
                    raise ValidationError("Automatic archival requires an explicit matching retention policy")
                before = {k: c[k] for k in ("archived", "no_proactive")}
                c["archived"] = True; self._write_claim(c)
                rev = self._bump(scope_id, "maintenance_archive", cid, c["status"])
                run["decisions"][pid] = dict(action="archive", claim_id=cid, before=before,
                    applied_version=c["version"], applied_revision=rev, restored=False)
            run["status"] = "decided" if len(run["decisions"]) == len(proposals) else "ready"
            self._write_review_run(run)
        return self.get_review_run(scope_id, run_id)

    def restore_maintenance_run(self, scope_id, run_id, *, expected_revision):
        with self._transaction(scope_id, expected_revision):
            run = self._required_review_run(scope_id, run_id)
            if run["kind"] != "maintenance" or run["status"] not in {"ready", "decided"}:
                raise ValidationError("Maintenance run cannot be restored")
            self._review_run_live(run)
            for receipt in run["decisions"].values():
                if receipt.get('action')=='commitment_timeout':continue
                if receipt.get("restored"):
                    continue
                cid = receipt["claim_id"]; c = self._required_claim(scope_id, cid)
                touched = self._db.execute("SELECT 1 FROM operations WHERE scope_id=? AND object_id=? AND revision>? LIMIT 1",
                    (scope_id, cid, receipt["applied_revision"])).fetchone()
                if (touched or c["version"] != receipt["applied_version"] or c["archived"] is not True
                        or c["no_proactive"] != receipt["before"]["no_proactive"]):
                    raise RevisionConflict("Maintenance restore cannot overwrite a later change")
                c["archived"] = receipt["before"]["archived"]; self._write_claim(c)
                receipt["restored"] = True
                receipt["restored_revision"] = self._bump(scope_id, "restore_maintenance", cid, c["status"])
            self._write_review_run(run)
        return self.get_review_run(scope_id, run_id)


# Capture the built-in reader itself, not the currently replaceable class slot.
# Input-only shortcuts must honor custom readers, including class-level ones.
_DEFAULT_SOURCE_READER = MemoryStore.get_source
_DEFAULT_RECORD_READER = MemoryStore._record
_DEFAULT_SOURCE_FIELDS = MemoryStore._source_fields
_DEFAULT_DEPENDENCIES_LIVE = MemoryStore._dependencies_live

_DEFAULT_REASON_PROJECTION = MemoryStore._reason_projection_live
_DEFAULT_ENTITY_READER = MemoryStore.list_entities
_DEFAULT_CLAIMS_READER = MemoryStore._claims

# A private source-scoped query still executes the original selection. Custom
# readers retain the public full-query route, including its error behavior.
_DEFAULT_CAUSAL_QUERY_READERS = {name:getattr(MemoryStore,name) for name in
    ('_claims','list_claims','get_source','get_claim','_record','eligible_claims',
     '_eligible_claims_uncached','_eligible_claim_inputs','_select_claims',
     '_claims_for_sources','_claim_source_index','_claim_source_inputs')}

_DEFAULT_PURE_INPUT_READERS = {name:getattr(MemoryStore,name) for name in
    ('_scope','_claims','get_claim','_record','list_aliases')}
_STORED_DECODE = _decode_record
_STORED_INSTANT = _instant

_DEFAULT_HOLD_GRAPH_READERS = {name:getattr(MemoryStore,name) for name in
    ('_expand_held_claim_ids','_expanded_held_claim_ids','_dependent_ids',
     '_corroboration_family','_expression_payload','_has_direct_stance_evidence')}
