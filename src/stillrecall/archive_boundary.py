"""Keep application-specific archives out of this distribution.

Native sources and ordinary legacy intake remain available. A source marked as
an external original requires the owning host to verify and erase its copies.
"""
from .store import RevisionConflict


def original_view(store, scope, source):
    raise RevisionConflict("An external original requires its original adapter")


def erase_archived_sources(store, scope, sources):
    if any(s and s.get("migration_original") for s in sources):
        raise RevisionConflict("Erase external originals with their original adapter")
