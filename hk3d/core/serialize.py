# -*- coding: utf-8 -*-
"""Persistencia JSON del documento HK3D (S1).

Formato: JSON UTF-8 con raíz `{"format": "hk3d/1", "document": {...}}`.
`load` valida el formato antes de construir el documento: archivo ilegible como
JSON, raíz inválida, `format` distinto de `"hk3d/1"` o documento mal formado
lanzan `InvalidFormat` con la ruta en el mensaje y sin devolver documento
parcial. Un archivo inexistente propaga el `OSError` de apertura.

Depende de: hk3d/core/model.py y hk3d/core/errors.py.
"""

import json

from .errors import InvalidFormat
from .model import Document

FORMAT = "hk3d/1"


def save(doc, path):
    """Escribe `doc` como JSON UTF-8 `hk3d/1` en `path`."""
    data = {"format": FORMAT, "document": doc.to_dict()}
    with open(str(path), "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def load(path):
    """Lee un documento `hk3d/1` desde `path`; si no es válido lanza InvalidFormat."""
    target = str(path)
    with open(target, "rb") as fh:
        raw_bytes = fh.read()
    try:
        raw = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InvalidFormat("archivo '%s': no es UTF-8 válido: %s" % (target, exc))
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise InvalidFormat("archivo '%s': JSON inválido: %s" % (target, exc))
    if not isinstance(data, dict):
        raise InvalidFormat("archivo '%s': raíz inválida (se esperaba un objeto JSON)" % target)
    fmt = data.get("format")
    if fmt != FORMAT:
        raise InvalidFormat(
            "archivo '%s': format '%s' no soportado (se espera '%s')" % (target, fmt, FORMAT)
        )
    payload = data.get("document")
    if not isinstance(payload, dict):
        raise InvalidFormat("archivo '%s': falta el objeto 'document'" % target)
    try:
        return Document.from_dict(payload)
    except InvalidFormat:
        raise
    except Exception as exc:
        raise InvalidFormat("archivo '%s': documento inválido: %s" % (target, exc))
