# -*- coding: utf-8 -*-
"""Historial de versiones por snapshot content-addressed en SQLite (S6).

`History(workdir)` guarda cada snapshot en `<workdir>/history.sqlite`. El
`version_id` es el SHA-256 del `to_dict()` canónico del documento: dos
snapshots del mismo contenido devuelven el mismo id y no se duplican.
`list_versions()` devuelve los ids en orden de creación. Undo/redo son
`restore` de la versión anterior/siguiente en `list_versions()`: el cursor es
el `version_id` que el llamador tiene en la mano (`snapshot`/`restore`), sin
agregar estado mutable a `Document`.

Depende de: hk3d/core/model.py y stdlib (`sqlite3`, `hashlib`, `json`).
"""

import hashlib
import json
import os
import sqlite3

from .model import Document

DB_NAME = "history.sqlite"


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


class History(object):
    """Snapshots content-addressed de documentos en un SQLite dentro de workdir."""

    def __init__(self, workdir):
        self.workdir = str(workdir)
        os.makedirs(self.workdir, exist_ok=True)
        self.db_path = os.path.join(self.workdir, DB_NAME)
        self._conn = sqlite3.connect(self.db_path)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS snapshots ("
            "seq INTEGER PRIMARY KEY AUTOINCREMENT, "
            "version_id TEXT NOT NULL UNIQUE, "
            "document TEXT NOT NULL)"
        )
        self._conn.commit()

    def close(self):
        self._conn.close()

    def version_of(self, doc):
        """version_id (SHA-256) que tendría `doc`, sin guardarlo."""
        return hashlib.sha256(_canonical(doc.to_dict()).encode("utf-8")).hexdigest()

    def snapshot(self, doc):
        """Guarda `doc` (si es nuevo) y devuelve su version_id."""
        version_id = self.version_of(doc)
        payload = json.dumps(doc.to_dict(), ensure_ascii=False, separators=(",", ":"))
        self._conn.execute(
            "INSERT OR IGNORE INTO snapshots (version_id, document) VALUES (?, ?)",
            (version_id, payload),
        )
        self._conn.commit()
        return version_id

    def list_versions(self):
        """Lista los version_id en orden de creación."""
        rows = self._conn.execute("SELECT version_id FROM snapshots ORDER BY seq").fetchall()
        return [row[0] for row in rows]

    def restore(self, version_id):
        """Devuelve un Document nuevo con el contenido de `version_id` (KeyError si no existe)."""
        row = self._conn.execute(
            "SELECT document FROM snapshots WHERE version_id = ?", (version_id,)
        ).fetchone()
        if row is None:
            raise KeyError(version_id)
        return Document.from_dict(json.loads(row[0]))

    def _index_of(self, version_id):
        versions = self.list_versions()
        try:
            return versions.index(version_id)
        except ValueError:
            raise KeyError(version_id)

    def previous(self, version_id):
        """version_id anterior en `list_versions()` (se queda en la primera)."""
        versions = self.list_versions()
        index = self._index_of(version_id)
        return versions[max(0, index - 1)]

    def next(self, version_id):
        """version_id siguiente en `list_versions()` (se queda en la última)."""
        versions = self.list_versions()
        index = self._index_of(version_id)
        return versions[min(len(versions) - 1, index + 1)]

    def undo(self, current_version_id):
        """Undo: restaura la versión anterior a `current_version_id`."""
        return self.restore(self.previous(current_version_id))

    def redo(self, current_version_id):
        """Redo: restaura la versión siguiente a `current_version_id`."""
        return self.restore(self.next(current_version_id))
