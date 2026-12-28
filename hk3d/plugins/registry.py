# -*- coding: utf-8 -*-
"""API de plugins de HK3D (S5 de M8).

Un plugin declara `API_VERSION = "hk3d-plugin/1"` y aporta tipos de feature
(`FeatureImpl` de M3) y validadores de parámetros. El registro los resuelve
por `type` al recomputar (los inscribe en el registro global del núcleo).

Reglas: versión de API distinta, tipo ya registrado (por otro plugin o por el
núcleo) o una excepción durante `apply` → `PluginError` nombrando el culpable;
nunca sobrescritura silenciosa.
"""

import importlib.util
import itertools
import os
from dataclasses import dataclass, field
from pathlib import Path

from ..core.errors import Hk3dError
from ..core.graph import registered_impls, register_impl, unregister_impl

#: Versión de la API que este registro acepta.
API_VERSION = "hk3d-plugin/1"

_CONTADOR = itertools.count(1)


class PluginError(Hk3dError):
    """Plugin inválido: versión de API, colisión de tipos o fallo en apply."""


@dataclass
class Plugin:
    """Un plugin cargado: nombre, versión de API, tipos y validadores."""

    name: str
    api_version: str = API_VERSION
    types: dict = field(default_factory=dict)
    validators: dict = field(default_factory=dict)


class _WrappedImpl(object):
    """Envuelve el `FeatureImpl` de un plugin para nombrarlo si falla."""

    def __init__(self, impl, plugin_name):
        self._impl = impl
        self._plugin = plugin_name
        self.type = impl.type

    def apply(self, ctx):
        try:
            return self._impl.apply(ctx)
        except Exception as exc:  # noqa: BLE001 - se re-emite con el nombre del plugin
            raise PluginError(
                "el plugin %r falló en apply de %r: %s: %s"
                % (self._plugin, self.type, type(exc).__name__, exc)
            )

    def __getattr__(self, nombre):
        return getattr(self._impl, nombre)


class PluginRegistry(object):
    """Registro de plugins: tipos de feature y validadores."""

    def __init__(self):
        self.plugins = {}
        self._type_owner = {}
        self._validators = {}

    # ------------------------------------------------------------ alta ---

    def register(self, plugin):
        """Registra un plugin validando versión, colisiones y tipos."""
        if not isinstance(plugin, Plugin):
            raise PluginError("se esperaba un Plugin, no %s" % type(plugin).__name__)
        if plugin.api_version != API_VERSION:
            raise PluginError(
                "plugin %r declara API_VERSION %r; este registro requiere %r"
                % (plugin.name, plugin.api_version, API_VERSION)
            )
        if plugin.name in self.plugins:
            raise PluginError("el plugin %r ya está registrado" % (plugin.name,))
        nucleo = registered_impls()
        for tipo in plugin.types:
            if not tipo or not isinstance(tipo, str):
                raise PluginError("plugin %r: tipo de feature inválido %r" % (plugin.name, tipo))
            if tipo in self._type_owner:
                raise PluginError(
                    "tipo de feature %r en conflicto: ya lo declara el plugin %r"
                    % (tipo, self._type_owner[tipo])
                )
            if tipo in nucleo:
                raise PluginError(
                    "tipo de feature %r en conflicto: ya lo declara el núcleo"
                    % (tipo,)
                )
        for tipo, impl in plugin.types.items():
            registro = _WrappedImpl(impl, plugin.name)
            register_impl(registro)
            self._type_owner[tipo] = plugin.name
        for nombre, validador in (plugin.validators or {}).items():
            self._validators[nombre] = (plugin.name, validador)
        self.plugins[plugin.name] = plugin
        return plugin

    def unregister(self, name):
        """Quita un plugin y sus tipos del registro global."""
        plugin = self.plugins.pop(name, None)
        if plugin is None:
            return None
        for tipo in plugin.types:
            if self._type_owner.get(tipo) == name:
                unregister_impl(tipo)
                self._type_owner.pop(tipo, None)
        for parametro in list(self._validators):
            if self._validators[parametro][0] == name:
                self._validators.pop(parametro, None)
        return plugin

    # ---------------------------------------------------------- carga ---

    def load_file(self, path):
        """Carga un módulo `.py` de plugin y lo registra."""
        ruta = Path(path)
        nombre_modulo = "hk3d_plugin_%d_%s" % (next(_CONTADOR), ruta.stem)
        especificacion = importlib.util.spec_from_file_location(nombre_modulo, str(ruta))
        if especificacion is None or especificacion.loader is None:
            raise PluginError("no se pudo cargar el plugin %s" % ruta)
        modulo = importlib.util.module_from_spec(especificacion)
        try:
            especificacion.loader.exec_module(modulo)
        except Exception as exc:  # noqa: BLE001
            raise PluginError("el plugin %s falló al importarse: %s" % (ruta, exc))
        version = getattr(modulo, "API_VERSION", None)
        nombre = getattr(modulo, "NAME", ruta.stem)
        if version != API_VERSION:
            raise PluginError(
                "plugin %r declara API_VERSION %r; este registro requiere %r"
                % (nombre, version, API_VERSION)
            )
        tipos = getattr(modulo, "TYPES", None) or getattr(modulo, "FEATURE_IMPLS", None) or {}
        validadores = getattr(modulo, "VALIDATORS", None) or {}
        return self.register(
            Plugin(nombre, version, dict(tipos), dict(validadores))
        )

    def load_directory(self, directory):
        """Carga todos los `.py` (menos `__init__.py`) de un directorio."""
        cargados = []
        for nombre in sorted(os.listdir(str(directory))):
            if not nombre.endswith(".py") or nombre == "__init__.py":
                continue
            cargados.append(self.load_file(os.path.join(str(directory), nombre)))
        return cargados

    # --------------------------------------------------------- consulta ---

    def feature_types(self):
        """Tipos de feature activos aportados por plugins."""
        return sorted(self._type_owner)

    def resolve(self, type_name):
        """Implementación registrada para `type_name` (o None)."""
        return registered_impls().get(type_name)

    def validators(self):
        """`{parámetro: (plugin, callable)}`."""
        return dict(self._validators)

    def validate_parameters(self, document):
        """Corre los validadores sobre `Document.parameters`; lista de errores."""
        errores = []
        for parametro, (plugin, validador) in self._validators.items():
            if parametro not in document.parameters:
                continue
            valor = document.parameters[parametro]
            try:
                resultado = validador(valor)
            except Exception as exc:  # noqa: BLE001
                errores.append({"plugin": plugin, "parameter": parametro, "message": str(exc)})
                continue
            if resultado is False:
                errores.append(
                    {
                        "plugin": plugin,
                        "parameter": parametro,
                        "message": "el valor %r no pasa el validador" % (valor,),
                    }
                )
        return errores

    def list(self):
        """Resumen para el árbol de documento: plugins y sus tipos."""
        return [
            {
                "name": plugin.name,
                "api_version": plugin.api_version,
                "types": sorted(plugin.types),
                "validators": sorted((plugin.validators or {})),
            }
            for plugin in self.plugins.values()
        ]
