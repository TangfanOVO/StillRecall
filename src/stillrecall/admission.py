"""Candidate-first admission for ordinary chat reads.

The original predicate `_eligible_claims_uncached` judges a card from that
card, the current holds and records it fetches by id; never from the other
input cards. So judging a subset X alone gives exactly the whole-pool result
restricted to X, in catalogue order. A View answers `in`, `[]` and
`get` that way, inside one synchronous read phase and under the same stamp as
the whole-pool cache. If that stamp moves it raises RevisionConflict instead
of mixing two snapshots. Iteration needs a structural superset
first; every other iteration materializes the whole pool through the
original code and is counted. Nothing outlives the read phase: no table, no
certificate, no cross-turn state.
"""
from collections.abc import Mapping, Sequence, ValuesView
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from itertools import product

from . import read_phase
from .eligibility_cache import _boundaries as _NATIVE_BOUNDARIES
from .stored_inputs import memo as stored_memo

_enabled = ContextVar('candidate_first_admission', default=True)
_shadow = ContextVar('candidate_first_admission_shadow', default=False)
# Offline diagnostics only; product logic never reads these counts.
COUNTS = {}
# Unbatched single-card misses beyond this are cheaper as one whole pool.
_SINGLE_LIMIT = 256
_CHUNK = 64
_MISSING = object()


def _count(key, n=1):
    COUNTS[key] = COUNTS.get(key, 0) + n


@contextmanager
def disabled():
    """Original whole-pool paths everywhere, for offline on/off comparison."""
    token = _enabled.set(False)
    try:
        yield
    finally:
        _enabled.reset(token)


@contextmanager
def shadow():
    """Also recompute every local answer and superset from the whole pool."""
    token = _shadow.set(True)
    try:
        yield
    finally:
        _shadow.reset(token)


def _conflict():
    from .store import RevisionConflict
    return RevisionConflict('Candidate-first admission snapshot changed')


def enabled(store, scope):
    """Check whether this subset is safe to evaluate. Otherwise use the whole pool."""
    if not _enabled.get():
        return False
    from .eligibility_cache import native_readonly
    from .selection_inputs import _metadata_borrow_allowed
    try:
        return bool(native_readonly(store, scope) and _metadata_borrow_allowed(store, scope)
                    and store._claim_source_inputs(scope)[1])
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return False


@read_phase.input_memo
@stored_memo('claims', scope_check=False)
def _catalogue(store, scope):
    """Stored card order and structural keys; no permission decision."""
    from .selection_inputs import _metadata_claim_inputs
    from .retrieval import _slot
    records = _metadata_claim_inputs(store, scope)
    pos, slots, odd = {}, {}, []
    for i, c in enumerate(records):
        pos[c['id']] = i
        try:
            s = _slot(c)
            if s is not None and not all(type(x) is str for x in s):
                raise TypeError('non-string slot')
        except Exception:
            odd.append(c['id'])
            continue
        if s is not None:
            slots.setdefault(s, []).append(c['id'])
    return records, pos, slots, odd


class _Core:
    """Verdicts for one parameter set inside one read-phase stamp."""

    def __init__(self, store, scope, params, stamp, points):
        self.store, self.scope, self.params, self.stamp = store, scope, params, stamp

        self.phase, self.points = read_phase._phase.get(), points
        self.cat = _catalogue(store, scope)
        self.known = {}
        self.full = None
        self.singles = 0

    def check(self):
        """The one validity gate: before every read, cached or new.

        Same checks the whole-pool cache makes on a hit: the very phase that
        created this core, the database version (data_version also sees other
        connections), the phase epoch (writes and provider boundaries clear
        it), and the clock window. The boundary points are re-read unless the
        native reader is in place and nothing changed since they were taken.
        """

        # 限制清单已覆盖的原话都不核；写入、跨过到期、退出阶段后还交出旧结论。现在每次读都核。
        from . import eligibility_cache as ec
        _count('view_checks')
        if read_phase._phase.get() is not self.phase or not read_phase.active():
            raise _conflict()
        version, epoch = ec._version(self.store), read_phase.epoch()
        if (version, epoch) != self.stamp[:2]:
            raise _conflict()
        points = self.points if ec._boundaries is _NATIVE_BOUNDARIES else ec._boundaries(self.store, self.scope)
        if ec._window(points) != self.stamp[2]:
            raise _conflict()

    def owned_by(self, store, scope):
        return self.store is store and self.scope == scope

    def require_ordinary(self):
        """New verdicts only in the ordinary context the view was created in.

        Reading a verdict already judged is reading the snapshot, like the
        original dict inside a recursive evidence view. Judging a new card
        under checking/projecting/recursion could meet a temporary cycle
        refusal that the original whole pool, computed up front, never saw.
        """

        from .eligibility_cache import _ordinary
        if not _ordinary(self.store, self.scope):
            _count('refused_outside_ordinary')
            raise _conflict()

    def records(self, ids):
        records, pos = self.cat[0], self.cat[1]
        return [records[pos[i]] for i in ids]

    def judge(self, ids, *, single=False):
        self.check()
        if self.full is not None:
            return
        pos = self.cat[1]
        todo = sorted({i for i in ids if i in pos and i not in self.known}, key=pos.__getitem__)
        if not todo:
            return
        self.require_ordinary()
        if single:
            self.singles += len(todo)
            if self.singles > _SINGLE_LIMIT:
                self.materialize('single_lookups')
                return
        self.check()
        from .eligibility_cache import select
        store, scope = self.store, self.scope
        domains, archived, proactive = self.params
        inputs = self.records(todo)
        result = select(store, scope, ('candidate-first', domains, archived, proactive, tuple(todo)),
                        lambda: store._eligible_claims_uncached(
                            scope, as_of=None, domains=set(domains), include_archived=archived,
                            proactive=proactive, _claim_inputs=inputs), _borrow=True)
        self.check()
        admitted = {c['id']: c for c in result}
        for i in todo:
            self.known[i] = admitted.get(i)
        _count('verdict_batches')
        _count('verdict_cards', len(todo))
        if _shadow.get():
            whole = self.whole()
            for i in todo:
                if (self.known[i] is None) != (i not in whole) or (
                        self.known[i] is not None and self.known[i] != whole[i]):
                    raise AssertionError(f'candidate-first verdict differs for {i}')

    def whole(self):
        from .eligibility_cache import readonly
        domains, archived, proactive = self.params
        self.check()
        rows = readonly(self.store, self.scope, as_of=None, domains=domains,
                        include_archived=archived, proactive=proactive)
        self.check()
        return {c['id']: c for c in rows}

    def materialize(self, why):
        if self.full is None:
            self.require_ordinary()
            self.full = self.whole()
            _count('materialized')
            _count('materialized:' + why)

    def verdict(self, cid):
        if self.full is not None:
            return self.full.get(cid)
        return self.known.get(cid)


def view(store, scope, *, proactive, domains=('reality',), include_archived=False):
    """A View equal to readonly(...), or None where the original must run."""
    if not enabled(store, scope):
        return None
    from .eligibility_cache import select, _version, _boundaries, _window
    params = (tuple(sorted(set(domains))), bool(include_archived), bool(proactive))
    # Align with the whole-pool cache's own first-entry/clock reset before
    # capturing its stamp, exactly as a whole-pool selection would.
    select(store, scope, ('candidate-first-stamp',), lambda: None)
    points = _boundaries(store, scope)
    stamp = (_version(store), read_phase.epoch(), _window(points))
    if stamp[2] is None:
        return None
    state = read_phase._phase.get()
    key = ('candidate-first-view', id(store), scope, params)
    core = state.get(key)
    if core is None or core.stamp != stamp or core.store is not store:
        core = _Core(store, scope, params, stamp, points)
        state[key] = core
        _count('views')
    return View(core)


class View(Mapping):
    """Read-only id->card mapping equal to the whole eligible pool."""

    __slots__ = ('_core', '_without', '_where', '_copies')

    def __init__(self, core, without=frozenset(), where=None, copies=None):
        self._core, self._without, self._where, self._copies = core, without, where, copies

    @property
    def params(self):
        return self._core.params

    def plain(self):
        return not self._without and self._where is None and self._copies is None

    def owned_by(self, store, scope):
        """True when this is the eligible pool of exactly this store and scope."""
        return self._core.owned_by(store, scope)

    def _out(self, cid, rec):
        if rec is None or cid in self._without:
            return _MISSING
        if self._where is not None and not self._where(rec):
            return _MISSING
        if self._copies is not None:
            copy = self._copies.get(cid)
            if copy is None:
                copy = self._copies[cid] = deepcopy(rec)
            return copy
        return rec

    def get(self, cid, default=None):
        core = self._core
        core.check()
        if core.full is None and cid not in core.known:
            core.judge((cid,), single=True)
        result = self._out(cid, core.verdict(cid))
        if self._where is not None:
            core.check()  # the caller's predicate ran in between
        return default if result is _MISSING else result

    def __getitem__(self, cid):
        result = self.get(cid, _MISSING)
        if result is _MISSING:
            raise KeyError(cid)
        return result

    def __contains__(self, cid):
        return self.get(cid, _MISSING) is not _MISSING

    def prefetch(self, ids):
        self._core.judge(ids)

    def within(self, ids):
        """The pool restricted to ids, in pool order."""
        core = self._core
        core.check()
        pos = core.cat[1]
        ids = [i for i in dict.fromkeys(ids) if i in pos]
        core.judge(ids)
        out = {}
        for cid in sorted(ids, key=pos.__getitem__):
            result = self._out(cid, core.verdict(cid))
            if result is not _MISSING:
                out[cid] = result
        if self._where is not None:
            core.check()
        return out

    def full(self):
        """The whole pool by the original code (counted)."""
        core = self._core
        core.check()
        core.materialize('iteration')
        out = {}
        for cid, rec in core.full.items():
            result = self._out(cid, rec)
            if result is not _MISSING:
                out[cid] = result
        if self._where is not None:
            core.check()
        return out

    def __iter__(self):
        return iter(self.full())

    def __len__(self):
        return len(self.full())

    def values(self):
        return _Values(self)

    def without(self, ids):
        ids = frozenset(ids)
        if not ids:
            return self
        return View(self._core, self._without | ids, self._where, self._copies)

    def where(self, predicate):
        """Per-card filter; the original applies it to every pool card."""
        if self._where is not None:
            raise ValueError('nested where')
        return View(self._core, self._without, predicate, self._copies)

    def copies(self):
        """Independent per-id copies, like the public eligible_claims result."""
        return View(self._core, self._without, self._where, {} if self._copies is None else self._copies)

    def size_equals(self, n):
        """len(self) == n, judging only until it is decided."""
        core = self._core
        core.check()
        if core.full is not None:
            return len(self.full()) == n
        ids = [c['id'] for c in core.cat[0]]
        seen = 0
        for start in range(0, len(ids), _CHUNK):
            chunk = ids[start:start + _CHUNK]
            core.judge(chunk)
            for cid in chunk:
                if self._out(cid, core.verdict(cid)) is not _MISSING:
                    seen += 1
                    if seen > n:
                        core.check()
                        return False
        core.check()
        return seen == n

    def slot_peers(self, relevant, person_equivalence=None):
        """Every pool card that can share a conflict bucket with a relevant card."""
        core = self._core
        records, pos, slots, odd = core.cat
        relevant = list(relevant)
        self.prefetch(odd + relevant)
        if any(i in self for i in odd):
            _count('slot_peers_odd')
            return list(self.full().values())
        from .retrieval import _slot
        eq = person_equivalence or {}
        try:
            inverse = {}
            for k, v in eq.items():
                inverse.setdefault(v, set()).add(k)

            def preimage(x):
                out = set(inverse.get(x, ()))
                if eq.get(x, x) == x:
                    out.add(x)
                return out
            ids = set()
            for rid in relevant:
                if rid not in pos or rid not in self:
                    continue
                s = _slot(records[pos[rid]])
                if s is None:
                    continue
                if not eq:
                    ids.update(slots.get(s, ()))
                    continue
                people = (1, 2) if s[0] == 'stance' else (1,)
                mapped = [eq.get(x, x) if j in people else x for j, x in enumerate(s)]
                choices = [preimage(x) if j in people else {x} for j, x in enumerate(mapped)]
                for key in product(*choices):
                    ids.update(slots.get(key, ()))
        except TypeError:
            _count('slot_peers_unhashable')
            return list(self.full().values())
        peers = list(self.within(ids).values())
        if _shadow.get():
            from .retrieval import build_conflict_groups
            full = list(self.full().values()) if core.full is not None else [
                c for cid, c in core.whole().items() if self._out(cid, c) is not _MISSING]
            if (build_conflict_groups(full, set(relevant), person_equivalence=person_equivalence)
                    != build_conflict_groups(peers, set(relevant), person_equivalence=person_equivalence)):
                raise AssertionError('candidate-first slot peers changed conflict groups')
        return peers

    def ids_where(self, predicate):
        """Catalogue ids whose structural predicate holds or raises."""
        core = self._core
        core.check()
        out = []
        for c in core.cat[0]:
            try:
                hit = predicate(c)
            except Exception:
                hit = True
            if hit:
                out.append(c['id'])
        core.check()
        return out


def maybe_quiet(c):
    """Cards whose proactive verdict can differ from the ordinary one.

    The original predicate reads `proactive` only through: no_proactive,
    commitments.quiet (commitment with state unknown), claim_live's quiet
    person assignment / identity dependencies, and the dependency chain.
    Same field access as there, so a damaged card raises here too.
    """
    return bool(c.get('no_proactive') or c.get('person_assignment_id') or c.get('identity_dependencies')
                or c.get('dependencies') or c.get('kind') == 'commitment' and c['payload']['state'] == 'unknown')


def quiet_ids(quiet_pool, normal, ids):
    """Ids in the ordinary pool but not the proactive one, in pool order, judged in chunks."""
    if _shadow.get():
        whole_n, whole_p = quiet_pool._core.whole(), normal._core.whole()
        outside = [cid for cid in whole_n if cid not in whole_p and cid not in set(ids)]
        if outside:
            raise AssertionError(f'quiet card outside maybe_quiet: {outside[:3]}')
    for start in range(0, len(ids), _CHUNK):
        chunk = ids[start:start + _CHUNK]
        quiet_pool.prefetch(chunk)
        normal.prefetch(chunk)
        for cid in chunk:
            if cid in quiet_pool and cid not in normal:
                yield cid


def count_upto(iterator, limit):
    n = 0
    for _ in iterator:
        n += 1
        if n >= limit:
            break
    return n


class _Values(ValuesView):
    """Lets build_conflict_groups ask for slot peers instead of iterating."""

    def __iter__(self):
        # 一次核、一份整池快照，跟原来遍历字典的 values 一样；不逐张再核。
        return iter(list(self._mapping.full().values()))


def values_view(claims):
    """The View behind `view.values()`, else None."""
    return claims._mapping if type(claims) is _Values else None


def restrictions(store, scope, eligible, *, restrict_unselected=True):
    """causal_links.source_restrictions over a View, filled per message.

    Only for the View of this very store and scope; callers check owned_by.
    """
    if not eligible.owned_by(store, scope):
        raise ValueError('candidate-first restrictions need the View of this store and scope')
    quiet = view(store, scope, proactive=False)
    if quiet is None:
        raise _conflict()
    return Restrictions(store, scope, eligible, quiet, restrict_unselected)


class Restrictions(Sequence):
    """Rows of the original restriction formula, computed for whole sibling
    sets of the original messages asked about. Rows only ever restrict text on
    their own messages (source_views._denied), so a message whose siblings are
    all computed sees exactly the original rows. Any other use covers all."""

    def __init__(self, store, scope, eligible, quiet, restrict_unselected):
        self._store, self._scope = store, scope
        self._eligible, self._quiet = eligible, quiet
        self._unselected = restrict_unselected
        self._rows, self._buckets, self._flat = [], {}, False
        self._covered, self._done, self._all = set(), set(), False
        _count('restriction_lists')

    def _check(self):

        self._eligible._core.check()
        self._quiet._core.check()

    def _add(self, ids):
        if not ids:
            return
        core = self._eligible._core
        claims = core.records(ids)
        self._eligible.prefetch(ids)
        self._quiet.prefetch(ids)
        from .causal_links import _restrictions_from_inputs
        rows = deepcopy(_restrictions_from_inputs(self._store, self._scope, self._eligible, claims,
                                                  self._quiet, restrict_unselected=self._unselected))
        self._done.update(ids)
        _count('restriction_cards', len(ids))
        for row in rows:
            self._rows.append(row)
            try:
                for sid in dict.fromkeys(r['source_id'] for r in row['source_refs']):
                    self._buckets.setdefault(sid, []).append(row)
            except (KeyError, TypeError, AttributeError):
                self._flat = True

    def cover(self, sids):
        self._check()
        if self._all:
            return
        try:
            new = [s for s in dict.fromkeys(sids) if s not in self._covered]
        except TypeError:
            return self.cover_all()
        if not new:
            return
        index = self._store._claim_source_inputs(self._scope)[0]
        pos = self._eligible._core.cat[1]
        ids = {cid for s in new for cid, _ in index.get(s, ()) if cid in pos} - self._done
        self._add(sorted(ids, key=pos.__getitem__))
        self._covered.update(new)

    def cover_all(self):
        self._check()
        if self._all:
            return
        core = self._eligible._core
        self._add([c['id'] for c in core.cat[0] if c['id'] not in self._done])
        # 整份遍历时按全库卡片顺序排（原公式按这个顺序逐张产出行）；稳定排序。
        pos = core.cat[1]
        self._rows.sort(key=lambda row: pos.get(row.get('id'), len(pos)) if type(row) is dict
                        and type(row.get('id')) is str else len(pos))
        self._all = True
        _count('restrictions_all')
        if _shadow.get() and self._rows != self.shadow_full():
            raise AssertionError('candidate-first restriction list differs from the whole-library list')

    def shadow_full(self):
        """Shadow mode only: the original whole-library rows, for comparison."""
        if self.__dict__.get('_shadow_full') is None:
            core = self._eligible._core
            from .causal_links import _restrictions_from_inputs
            self._shadow_full = deepcopy(_restrictions_from_inputs(
                self._store, self._scope, core.whole(), core.records([c['id'] for c in core.cat[0]]),
                set(self._quiet._core.whole()), restrict_unselected=self._unselected))
        return self._shadow_full

    def _shadow_sources(self, sids, got):
        if not _shadow.get() or self._flat:
            return
        from .store import _dump
        want = set(sids)
        def touching(rows):
            return sorted(_dump(r) for r in rows if want & {x['source_id'] for x in r['source_refs']})
        if touching(self.shadow_full()) != touching(got):
            raise AssertionError(f'candidate-first restrictions differ on messages {sorted(want)[:3]}')

    def for_source(self, sid):
        """Rows that can deny text on message sid (restriction_candidates)."""
        self._check()
        if type(sid) is not str:
            self.cover_all()
            return list(self._rows)
        self.cover((sid,))
        if self._flat:
            return list(self._rows)
        rows = self._buckets.get(sid, [])
        self._shadow_sources((sid,), rows)
        return rows

    def for_sources(self, sids):
        """Covered rows after covering sids; _denied still filters by message."""
        self._check()
        self.cover(sids)
        rows = list(self._rows)
        self._shadow_sources(sids, rows)
        return rows

    def _witness(self):
        # The original list is non-empty iff some card is restricted. Any card
        # outside the admitted pool (when unselected cards are restricted) or
        # with temporal heads is a witness; otherwise compute everything.
        core = self._eligible._core
        for c in core.cat[0]:
            if c.get('temporal_heads'):
                return True
        if self._unselected:
            pos = core.cat[1]
            ids = [c['id'] for c in core.cat[0]]
            for start in range(0, len(ids), _CHUNK):
                chunk = ids[start:start + _CHUNK]
                self._eligible.prefetch(chunk)
                if any(cid not in self._eligible for cid in chunk if cid in pos):
                    return True
        self.cover_all()
        return bool(self._rows)

    def __bool__(self):
        self._check()
        result = bool(self._rows) or self._witness()
        if _shadow.get() and result != bool(self.shadow_full()):
            raise AssertionError('candidate-first restriction truthiness differs')
        return result

    def __len__(self):
        self.cover_all()
        return len(self._rows)

    def __getitem__(self, i):
        self.cover_all()
        return self._rows[i]

    def __iter__(self):
        self.cover_all()
        return iter(self._rows)
