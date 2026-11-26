"""043 T149 unified Provider manifest/catalog API with tenant+user isolation."""
from __future__ import annotations

from typing import Any, Callable

from fastapi import Request

from ..agent.session.extensions import ExtensionCatalog, ExtensionError
from ..knowledge.packs import KnowledgePackRegistry
from ..providers.base import ProviderRegistry
from ..providers.builtin import builtin_registry


def _default_directory(principal: Any, app: Any) -> ExtensionCatalog:
    existing = getattr(app.state, "capability_directory", None)
    if existing is not None:
        return existing
    registry = getattr(app.state, "provider_registry", None) or builtin_registry()
    return ExtensionCatalog(
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        purpose="production",
        provider_registry=registry if isinstance(registry, ProviderRegistry) else ProviderRegistry(),
        knowledge_registry=KnowledgePackRegistry(),
    )


def mount_capabilities_api(
    app: Any,
    *,
    principal_of: Callable[[Request], Any],
    lang_response: Callable[..., Any],
    lang_of: Callable[..., str],
    api_error: type[Exception],
    directory_factory: Callable[[Any, Any], ExtensionCatalog] | None = None,
) -> None:
    factory = directory_factory or _default_directory

    def directory(request: Request):
        principal = principal_of(request)
        catalog = factory(principal, app)
        if catalog.tenant_id != principal.tenant_id or catalog.user_id != principal.user_id:
            raise api_error("not_found", 404, lang_of(request, principal))
        return principal, catalog

    @app.get("/api/capability-providers")
    async def capability_providers(request: Request):
        principal, catalog = directory(request)
        return lang_response(request, {"items": catalog.projection()}, principal)

    @app.get("/api/capability-providers/{capability_id}/manifest")
    async def capability_provider_manifest(capability_id: str, request: Request):
        principal, catalog = directory(request)
        lang = lang_of(request, principal)
        try:
            payload = catalog.provider_manifest(capability_id)
        except ExtensionError:
            raise api_error("not_found", 404, lang) from None
        except (KeyError, ValueError):
            raise api_error("not_found", 404, lang) from None
        return lang_response(request, payload, principal)


__all__ = ["mount_capabilities_api"]
