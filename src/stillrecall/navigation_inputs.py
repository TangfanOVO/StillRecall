"""Rebuildable lexical/time inputs, never source permission or evidence.

Same SQLite field extraction and Python tokenizer as local_lookup. Dirty or
unusual inputs retain that complete scan. No source text is returned here.
"""
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from . import retrieval

_enabled=ContextVar('navigation_inputs_enabled',default=True)
_TOKENS=retrieval._tokens
_TIME=retrieval._time
_NORMAL=retrieval._normal
_FIND=retrieval.re.findall
_FULL=retrieval.re.fullmatch
_NORMALIZE=retrieval.unicodedata.normalize


@contextmanager
def disabled():
    token=_enabled.set(False)
    try:yield
    finally:_enabled.reset(token)


def _native_functions():
    from . import local_lookup
    return (retrieval._tokens is _TOKENS and local_lookup._tokens is _TOKENS
        and retrieval._time is _TIME and local_lookup._time is _TIME
        and retrieval._normal is _NORMAL and retrieval.re.findall is _FIND
        and retrieval.re.fullmatch is _FULL and retrieval.unicodedata.normalize is _NORMALIZE)


def install(store):
    db=store._db
    db.executescript('''
        CREATE TABLE IF NOT EXISTS navigation_input_meta(version INTEGER PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS navigation_input_dirty(
            scope_id TEXT NOT NULL,id TEXT NOT NULL,PRIMARY KEY(scope_id,id));
        CREATE TABLE IF NOT EXISTS navigation_input_sources(
            scope_id TEXT NOT NULL,id TEXT NOT NULL,valid INTEGER NOT NULL,
            time_key TEXT,sequence INTEGER NOT NULL,PRIMARY KEY(scope_id,id));
        CREATE INDEX IF NOT EXISTS navigation_input_order
            ON navigation_input_sources(scope_id,time_key DESC,sequence DESC);
        CREATE INDEX IF NOT EXISTS navigation_input_invalid
            ON navigation_input_sources(scope_id,valid);
        CREATE TABLE IF NOT EXISTS navigation_input_terms(
            scope_id TEXT NOT NULL,id TEXT NOT NULL,term TEXT NOT NULL,
            PRIMARY KEY(scope_id,id,term));
        CREATE INDEX IF NOT EXISTS navigation_input_lookup
            ON navigation_input_terms(scope_id,term,id);
    ''')
    for event in ('INSERT','UPDATE','DELETE'):
        refs=('OLD','NEW') if event=='UPDATE' else ('OLD',) if event=='DELETE' else ('NEW',)
        body=' '.join('INSERT OR IGNORE INTO navigation_input_dirty VALUES('+r+'.scope_id,'+r+'.id);' for r in refs)
        db.execute('CREATE TRIGGER IF NOT EXISTS navigation_input_'+event.lower()+
                   ' AFTER '+event+' ON sources BEGIN '+body+' END')
    if not db.execute('SELECT 1 FROM navigation_input_meta WHERE version=1').fetchone():
        db.execute('BEGIN IMMEDIATE')
        try:
            db.execute('INSERT OR IGNORE INTO navigation_input_dirty SELECT scope_id,id FROM sources')
            finish(store)
            db.execute('INSERT INTO navigation_input_meta VALUES(1)')
            db.execute('COMMIT')
        except BaseException:db.execute('ROLLBACK');raise
    store._navigation_inputs_ready=True


def finish(store):
    db=store._db
    for scope,sid in db.execute('SELECT scope_id,id FROM navigation_input_dirty').fetchall():
        db.execute('DELETE FROM navigation_input_terms WHERE scope_id=? AND id=?',(scope,sid))
        db.execute('DELETE FROM navigation_input_sources WHERE scope_id=? AND id=?',(scope,sid))
        row=db.execute('SELECT rowid FROM sources WHERE scope_id=? AND id=?',(scope,sid)).fetchone()
        if row is None:continue
        sequence=row[0];valid=0;key=None;terms=()
        try:
            # Keep SQL first-duplicate-key and scalar types, as the original
            # navigation reader does, rather than switching to json.loads.
            text,canonical,owner,occurred=db.execute('''SELECT json_extract(data,'$.text'),
                json_extract(data,'$.id'),json_extract(data,'$.scope_id'),
                json_extract(data,'$.occurred_at') FROM sources WHERE scope_id=? AND id=?''',(scope,sid)).fetchone()
            if canonical==sid and owner==scope and _native_functions():
                if isinstance(text,str):
                    dt=_TIME(occurred)
                    key=f'{dt.year:04d}{dt.month:02d}{dt.day:02d}{dt.hour:02d}{dt.minute:02d}{dt.second:02d}{dt.microsecond:06d}'
                    terms=tuple(_TOKENS(text))
                    for term in terms:term.encode('utf-8')
                valid=1
        except (ValueError,TypeError,AttributeError,OverflowError,UnicodeError,sqlite3.Error):
            valid=0;key=None;terms=()
        db.execute('INSERT INTO navigation_input_sources VALUES(?,?,?,?,?)',(scope,sid,valid,key,sequence))
        if valid and key is not None:
            db.executemany('INSERT INTO navigation_input_terms VALUES(?,?,?)',[(scope,sid,t) for t in terms])
    db.execute('DELETE FROM navigation_input_dirty')


def lanes(store,scope,terms,exclude,*,recent_limit,need_order=False):
    """Return the same recent/lexical lanes, or None for the original reader."""
    from .store import MemoryStore
    from .stored_inputs import _schema
    if (not _enabled.get() or type(store) is not MemoryStore or type(scope) is not str
            or not getattr(store,'_navigation_inputs_ready',False) or not _native_functions()
            or any(type(t) is not str for t in (*terms,*exclude))
            or _schema(store._db)!=getattr(store,'_stored_input_schema',None)):
        return None
    values=tuple(terms);excluded=tuple(exclude)
    # Python 3.10 uses the full reader when the SQL limit is unknown.
    if not hasattr(store._db, 'getlimit'):return None
    if max(len(values)+len(excluded)+1,len(excluded)+2)>store._db.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER):return None
    try:
        for value in (*values,*excluded):value.encode('utf-8')
    except UnicodeError:return None
    with store._lock:
        db=store._db
        version=(db.total_changes,db.execute('PRAGMA data_version').fetchone()[0])
        if (db.execute('SELECT 1 FROM navigation_input_dirty WHERE scope_id=? LIMIT 1',(scope,)).fetchone()
                or db.execute('SELECT 1 FROM navigation_input_sources WHERE scope_id=? AND valid=0 LIMIT 1',(scope,)).fetchone()):
            return None
        omit=' AND n.id NOT IN ('+','.join('?' for _ in excluded)+')' if excluded else ''
        latest=[r[0] for r in db.execute('''SELECT n.id FROM navigation_input_sources n
            WHERE n.scope_id=? AND n.time_key IS NOT NULL'''+omit+
            ' ORDER BY n.time_key DESC,n.sequence DESC LIMIT ?',(scope,*excluded,recent_limit))]
        lexical=[]
        if values:
            lexical=[r[0] for r in db.execute('''SELECT n.id FROM navigation_input_terms t
                JOIN navigation_input_sources n ON n.scope_id=t.scope_id AND n.id=t.id
                WHERE t.scope_id=? AND t.term IN ('''+','.join('?' for _ in values)+')'+omit+
                ' GROUP BY n.id ORDER BY COUNT(*) DESC,n.time_key DESC,n.sequence DESC',(scope,*values,*excluded))]
        order=({r[0]:i for i,r in enumerate(db.execute('''SELECT n.id FROM navigation_input_sources n
                WHERE n.scope_id=? AND n.time_key IS NOT NULL'''+omit+
                ' ORDER BY n.time_key DESC,n.sequence DESC',(scope,*excluded)))} if need_order else {})
        if version!=(db.total_changes,db.execute('PRAGMA data_version').fetchone()[0]):return None
        return latest,lexical,order
