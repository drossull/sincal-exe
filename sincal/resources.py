from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from urllib.parse import quote

from sincal.runtime import (
    RUTA_RECURSOS_USUARIO,
    es_recurso_actualizable,
    ruta_cad_usuario,
    ruta_recurso,
    ruta_recurso_instalado,
)
from sincal.update_config import (
    DISTRIBUTION_BRANCH,
    DISTRIBUTION_MANIFEST_URL,
    DISTRIBUTION_OWNER,
    DISTRIBUTION_REPOSITORY,
    api_url as distribution_api_url,
)

REQUEST_TIMEOUT = (3.05, 30)
STATE_SCHEMA = 1
MAX_TOTAL_UPDATE_BYTES = 250 * 1024 * 1024
REQUIRED_RESOURCES = {
    "lisps/SINCAL.lsp",
    "masters/FORMATOS ANOTATIVOS ACAD_2025.dwg",
    "scripts/SINCAL_ENGINE.ps1",
}
CAD_RESOURCE_PREFIXES = ("lisps/", "startup/", "scripts/", "plotstyles/", "masters/")
TEXT_EXTENSIONS = {".lsp", ".ps1", ".bat", ".scr", ".json"}
LAZY_MAP_PREFIX = "mapas/Region_"


@dataclass(frozen=True)
class ResourceEntry:
    path: str
    sha: str
    size: int
    publication_commit: str = ""


@dataclass(frozen=True)
class ResourceUpdatePlan:
    tree_sha: str
    resources: tuple[ResourceEntry, ...]
    changed: tuple[ResourceEntry, ...]
    removed: tuple[str, ...]
    initial: bool
    source_commit: str = ""
    cad_activation_pending: bool = False

    @property
    def has_changes(self) -> bool:
        return bool(self.changed or self.removed or self.cad_activation_pending)


@dataclass(frozen=True)
class ResourceSyncResult:
    updated: tuple[str, ...]
    removed: tuple[str, ...]
    tree_sha: str
    source_commit: str = ""


def state_path() -> str:
    return os.path.join(RUTA_RECURSOS_USUARIO, "resource_sync.json")


def resource_cache_path(relative_path: str) -> str:
    normalized = _normalize_relative_path(relative_path)
    return os.path.join(RUTA_RECURSOS_USUARIO, *normalized.split("/"))


def git_blob_sha(data: bytes) -> str:
    digest = hashlib.sha1()
    digest.update(f"blob {len(data)}\0".encode("ascii"))
    digest.update(data)
    return digest.hexdigest()


def _resource_hash(data: bytes, expected: str) -> str:
    return hashlib.sha256(data).hexdigest() if len(expected) == 64 else git_blob_sha(data)


def _file_git_blob_sha(path: str, size: int, normalize_text: bool = False,
                       *, sha256: bool = False) -> str:
    if normalize_text:
        with open(path, "rb") as source:
            data = source.read().replace(b"\r\n", b"\n")
        return hashlib.sha256(data).hexdigest() if sha256 else git_blob_sha(data)

    digest = hashlib.sha256() if sha256 else hashlib.sha1()
    if not sha256:
        digest.update(f"blob {size}\0".encode("ascii"))
    with open(path, "rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _normalize_relative_path(path: str) -> str:
    normalized = path.replace("\\", "/").strip("/")
    if not normalized or normalized.startswith(".") or "/../" in f"/{normalized}/":
        raise ValueError(f"Ruta de recurso inválida: {path}")
    if not es_recurso_actualizable(normalized):
        raise ValueError(f"Recurso fuera de la política de actualización: {path}")
    return normalized


def _max_size_for_path(path: str) -> int:
    extension = os.path.splitext(path.lower())[1]
    if extension == ".png":
        return 30 * 1024 * 1024
    if extension == ".dwg":
        return 25 * 1024 * 1024
    if extension == ".ctb":
        return 10 * 1024 * 1024
    return 5 * 1024 * 1024


def _validate_resource_data(entry: ResourceEntry, data: bytes) -> None:
    if len(data) != entry.size:
        raise ValueError(f"Tamaño inesperado para {entry.path}.")
    if len(data) > _max_size_for_path(entry.path):
        raise ValueError(f"{entry.path} excede el tamaño permitido.")
    if _resource_hash(data, entry.sha) != entry.sha:
        raise ValueError(f"El SHA de {entry.path} no coincide con GitHub.")

    extension = os.path.splitext(entry.path.lower())[1]
    if extension == ".dwg" and re.fullmatch(rb"AC\d{4}", data[:6]) is None:
        raise ValueError(f"{entry.path} no tiene una cabecera DWG válida.")
    if extension == ".png" and not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError(f"{entry.path} no tiene una cabecera PNG válida.")
    if extension in TEXT_EXTENSIONS:
        if b"\x00" in data:
            raise ValueError(f"{entry.path} contiene bytes nulos inesperados.")
        text = data.decode("utf-8-sig")
        if extension == ".json":
            json.loads(text)


def _load_state() -> dict:
    try:
        with open(state_path(), encoding="utf-8") as source:
            state = json.load(source)
        if state.get("schema") != STATE_SCHEMA:
            return {}
        if state.get("repository") != f"{DISTRIBUTION_OWNER}/{DISTRIBUTION_REPOSITORY}":
            return {}
        if state.get("branch") != DISTRIBUTION_BRANCH:
            return {}
        if not isinstance(state.get("resources"), dict):
            return {}
        return state
    except (OSError, ValueError, TypeError):
        return {}


def _atomic_write(path: str, data: bytes) -> None:
    target_dir = os.path.dirname(path)
    os.makedirs(target_dir, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(prefix=".sincal-", suffix=".tmp", dir=target_dir)
    try:
        with os.fdopen(fd, "wb") as target:
            target.write(data)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temp_path, path)
    except Exception:
        try:
            os.remove(temp_path)
        except OSError:
            pass
        raise


def _serialize_state(plan: ResourceUpdatePlan) -> bytes:
    resources = {
        entry.path: {"sha": entry.sha, "size": entry.size}
        for entry in plan.resources
    }
    state = {
        "schema": STATE_SCHEMA,
        "repository": f"{DISTRIBUTION_OWNER}/{DISTRIBUTION_REPOSITORY}",
        "branch": DISTRIBUTION_BRANCH,
        "tree_sha": plan.tree_sha,
        "source_commit": plan.source_commit,
        "resources": resources,
    }
    return json.dumps(state, indent=2, ensure_ascii=False, sort_keys=True).encode("utf-8")


def record_resource_state(plan: ResourceUpdatePlan) -> None:
    _atomic_write(state_path(), _serialize_state(plan))


def _tree_url(revision: str = DISTRIBUTION_BRANCH) -> str:
    return distribution_api_url(f"git/trees/{quote(revision, safe='')}?recursive=1")


def _session_or_requests(session):
    if session is not None:
        return session
    import requests

    return requests


def _headers() -> dict[str, str]:
    return {
        "Accept": "application/vnd.github+json",
        "User-Agent": "SINCAL-Resource-Sync",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _fresh_request_options() -> dict:
    # A second check in the same minute must not reuse the response from before
    # a publication. Immutable trees/blobs below need no cache busting.
    return {
        "headers": {**_headers(), "Cache-Control": "no-cache", "Pragma": "no-cache"},
        "params": {"_sincal_check": uuid.uuid4().hex},
        "timeout": REQUEST_TIMEOUT,
    }


def _source_commit(payload) -> str:
    revision = str(payload.get("source_commit") or "").lower() if isinstance(payload, dict) else ""
    if re.fullmatch(r"[0-9a-f]{40}", revision) is None:
        raise ValueError("El manifiesto público no contiene una revisión válida.")
    return revision


def distribution_manifest_revision(session=None) -> str:
    """Obtiene una revisión liviana para decidir si hace falta consultar el árbol."""
    client = _session_or_requests(session)
    response = client.get(
        DISTRIBUTION_MANIFEST_URL,
        **_fresh_request_options(),
    )
    response.raise_for_status()
    return _source_commit(response.json())


def _manifest_tree(client) -> dict:
    # The public CDN does not consume the REST API quota. Hashes still bind
    # every download to this manifest, even if main advances during staging.
    response = client.get(DISTRIBUTION_MANIFEST_URL, stream=True, **_fresh_request_options())
    response.raise_for_status()
    chunks, size = [], 0
    for chunk in response.iter_content(chunk_size=65536):
        size += len(chunk)
        if size > 5 * 1024 * 1024:
            raise ValueError("El manifiesto público excede el tamaño permitido.")
        chunks.append(chunk)
    data = b"".join(chunks)
    manifest = json.loads(data.decode("utf-8-sig"))
    revision = _source_commit(manifest)
    if manifest.get("schema") != 1 or not isinstance(manifest.get("resources"), dict):
        raise ValueError("El manifiesto público de recursos no es válido.")
    entries = []
    for path, item in manifest["resources"].items():
        path = _normalize_relative_path(path)
        sha = str(item.get("sha256") or "") if isinstance(item, dict) else ""
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise ValueError(f"SHA-256 inválido para {path}.")
        entries.append({"path": path, "sha": sha, "size": item.get("size"),
                        "type": "blob", "mode": "100644"})
    # This fingerprint identifies the fallback plan; it is not a Git tree ID.
    return {"sha": git_blob_sha(data), "tree": entries, "source_commit": revision}


def _rate_limited(response) -> bool:
    return response.status_code == 429 or (
        response.status_code == 403
        and getattr(response, "headers", {}).get("X-RateLimit-Remaining") == "0")


def _published_tree(client) -> tuple[dict, str]:
    response = client.get(
        distribution_api_url(f"commits/{quote(DISTRIBUTION_BRANCH, safe='')}"),
        **_fresh_request_options(),
    )
    if _rate_limited(response):
        return _manifest_tree(client), ""
    response.raise_for_status()
    commit = response.json()
    publication_commit = str(commit.get("sha") or "").lower()
    tree_sha = str(commit.get("commit", {}).get("tree", {}).get("sha") or "").lower()
    if any(re.fullmatch(r"[0-9a-f]{40}", value) is None for value in (publication_commit, tree_sha)):
        raise ValueError("GitHub no devolvió una revisión publicada válida.")
    response = client.get(_tree_url(tree_sha), headers=_headers(), timeout=REQUEST_TIMEOUT)
    if _rate_limited(response):
        return _manifest_tree(client), ""
    response.raise_for_status()
    tree = response.json()
    if tree.get("sha") != tree_sha:
        raise ValueError("El árbol recibido no corresponde a la revisión publicada. Vuelve a comprobar.")
    return tree, publication_commit


def _tree_source_commit(tree, publication_commit, client) -> str:
    if "source_commit" in tree:
        return _source_commit(tree)
    manifests = [item for item in tree.get("tree", []) if item.get("path") == "manifest.json"]
    if not manifests:
        return ""  # Compatibility with distributions predating the manifest.
    if len(manifests) != 1:
        raise ValueError("La distribución contiene manifiestos duplicados.")
    entry = manifests[0]
    sha, size = str(entry.get("sha") or ""), int(entry.get("size") or 0)
    if (entry.get("type") != "blob" or entry.get("mode") not in {"100644", "100755"}
            or not re.fullmatch(r"[0-9a-f]{40}", sha) or not 0 < size <= 5 * 1024 * 1024):
        raise ValueError("El manifiesto publicado no es válido.")
    response = client.get(_raw_url("manifest.json", publication_commit),
                          headers=_headers(),
                          timeout=REQUEST_TIMEOUT, stream=True)
    response.raise_for_status()
    chunks, downloaded = [], 0
    for chunk in response.iter_content(chunk_size=65536):
        downloaded += len(chunk)
        if downloaded > size:
            raise ValueError("El tamaño del manifiesto no coincide con la revisión publicada.")
        chunks.append(chunk)
    data = b"".join(chunks)
    if len(data) != size or git_blob_sha(data) != sha:
        raise ValueError("El manifiesto no coincide con la revisión publicada.")
    return _source_commit(json.loads(data.decode("utf-8-sig")))


def _entry_from_tree(raw: dict, publication_commit: str = "") -> ResourceEntry | None:
    if raw.get("type") != "blob" or raw.get("mode") not in {"100644", "100755"}:
        return None
    path = str(raw.get("path") or "")
    if not es_recurso_actualizable(path):
        return None
    path = _normalize_relative_path(path)
    sha = str(raw.get("sha") or "").lower()
    if re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", sha) is None:
        raise ValueError(f"SHA inválido para {path}.")
    size = int(raw.get("size") or 0)
    if not 0 < size <= _max_size_for_path(path):
        raise ValueError(f"Tamaño publicado fuera de rango para {path}.")
    return ResourceEntry(path, sha, size, publication_commit)


def _file_matches(entry: ResourceEntry, path: str) -> bool:
    extension = os.path.splitext(entry.path.lower())[1]
    sha256 = len(entry.sha) == 64
    try:
        local_size = os.path.getsize(path)
        if local_size == entry.size and _file_git_blob_sha(path, local_size, sha256=sha256) == entry.sha:
            return True
        return extension in TEXT_EXTENSIONS and _file_git_blob_sha(
            path, local_size, normalize_text=True, sha256=sha256) == entry.sha
    except OSError:
        return False


def _effective_file_matches(entry: ResourceEntry, previous_resources: dict) -> bool:
    return _file_matches(entry, ruta_recurso(*entry.path.split("/")))


def _cad_activation_pending_path() -> str:
    return os.path.join(RUTA_RECURSOS_USUARIO, ".cad_activation_pending")


def _is_lazy_resource(path: str) -> bool:
    return path.startswith(LAZY_MAP_PREFIX) and path.lower().endswith(".png")


def _effective_resource_exists(entry: ResourceEntry) -> bool:
    return os.path.isfile(ruta_recurso(*entry.path.split("/")))


def check_resource_updates(session=None) -> ResourceUpdatePlan:
    client = _session_or_requests(session)
    payload, publication_commit = _published_tree(client)
    if payload.get("truncated"):
        raise ValueError("GitHub devolvió un árbol truncado; no se aplicarán cambios.")

    tree_sha = str(payload.get("sha") or "").lower()
    if re.fullmatch(r"[0-9a-f]{40}", tree_sha) is None:
        raise ValueError("GitHub devolvió un SHA de árbol inválido.")

    entries = []
    for raw in payload.get("tree") or []:
        entry = _entry_from_tree(raw, publication_commit)
        if entry is not None:
            entries.append(entry)
    entries.sort(key=lambda item: item.path.lower())

    paths = {entry.path for entry in entries}
    missing_required = sorted(REQUIRED_RESOURCES - paths)
    if missing_required:
        raise ValueError("Faltan recursos esenciales en GitHub: " + ", ".join(missing_required))

    state = _load_state()
    previous_resources = state.get("resources") or {}
    activation_pending = os.path.isfile(_cad_activation_pending_path())
    integrated = activation_pending or os.path.isfile(_cad_state_path())
    changed = []
    for entry in entries:
        if _is_lazy_resource(entry.path) and not _effective_resource_exists(entry):
            continue
        # An interrupted loader/native-plugin activation is not evidence that
        # every resource changed. Compare each CAD copy against the publication.
        cad_outdated = (integrated and entry.path.startswith(CAD_RESOURCE_PREFIXES)
                        and not _file_matches(entry, ruta_cad_usuario(*entry.path.split("/"))))
        if not _effective_file_matches(entry, previous_resources) or cad_outdated:
            changed.append(entry)
    removed = sorted(set(previous_resources) - paths)
    total = sum(entry.size for entry in changed)
    if total > MAX_TOTAL_UPDATE_BYTES:
        raise ValueError("La actualización excede el tamaño total permitido.")

    return ResourceUpdatePlan(
        tree_sha=tree_sha,
        resources=tuple(entries),
        changed=tuple(changed),
        removed=tuple(removed),
        initial=not bool(state),
        source_commit=_tree_source_commit(payload, publication_commit, client),
        cad_activation_pending=activation_pending,
    )


def _raw_url(path: str, revision: str = DISTRIBUTION_BRANCH) -> str:
    encoded = quote(path if path == "manifest.json" else _normalize_relative_path(path), safe="/")
    return (
        f"https://raw.githubusercontent.com/{DISTRIBUTION_OWNER}/"
        f"{DISTRIBUTION_REPOSITORY}/{quote(revision, safe='')}/{encoded}"
    )


def _download_resource(entry: ResourceEntry, client) -> bytes:
    # A failed CAD activation can be retried from the verified local cache,
    # without downloading files again or falling back to older installer bytes.
    for local in (resource_cache_path(entry.path), ruta_recurso_instalado(*entry.path.split("/"))):
        try:
            with open(local, "rb") as source:
                data = source.read()
            # Windows installers can contain CRLF while Git publishes LF.
            # Preserve exact bytes whenever they already match the publication.
            if (_resource_hash(data, entry.sha) != entry.sha
                    and os.path.splitext(entry.path.lower())[1] in TEXT_EXTENSIONS):
                data = data.replace(b"\r\n", b"\n")
            if _resource_hash(data, entry.sha) == entry.sha:
                _validate_resource_data(entry, data)
                return data
        except OSError:
            pass

    # Normal downloads use immutable revisions. The quota fallback uses main,
    # but its planned SHA-256 must match before any staged file is installed.
    if len(entry.sha) == 64:
        url = _raw_url(entry.path)
    elif entry.publication_commit:
        if re.fullmatch(r"[0-9a-f]{40}", entry.publication_commit) is None:
            raise ValueError("La revisión de descarga no es válida.")
        url = _raw_url(entry.path, entry.publication_commit)
    else:
        url = distribution_api_url(f"git/blobs/{entry.sha}")
    response = client.get(
        url, headers={**_headers(), "Accept": "application/vnd.github.raw+json"},
        timeout=REQUEST_TIMEOUT,
        stream=True,
    )
    response.raise_for_status()
    chunks = []
    downloaded = 0
    limit = _max_size_for_path(entry.path)
    for chunk in response.iter_content(chunk_size=1024 * 1024):
        if not chunk:
            continue
        downloaded += len(chunk)
        if downloaded > limit:
            raise ValueError(f"La descarga de {entry.path} excede el límite permitido.")
        chunks.append(chunk)
    data = b"".join(chunks)
    _validate_resource_data(entry, data)
    return data


def apply_resource_updates(plan: ResourceUpdatePlan, session=None) -> ResourceSyncResult:
    client = _session_or_requests(session)
    os.makedirs(RUTA_RECURSOS_USUARIO, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".sincal-update-", dir=RUTA_RECURSOS_USUARIO) as staging:
        staged = []
        for entry in plan.changed:
            data = _download_resource(entry, client)
            staged_path = os.path.join(staging, *entry.path.split("/"))
            os.makedirs(os.path.dirname(staged_path), exist_ok=True)
            with open(staged_path, "wb") as target:
                target.write(data)
            staged.append((entry, staged_path))

        for entry, staged_path in staged:
            destination = resource_cache_path(entry.path)
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            os.replace(staged_path, destination)

    for removed_path in plan.removed:
        try:
            os.remove(resource_cache_path(removed_path))
        except FileNotFoundError:
            pass

    record_resource_state(plan)
    return ResourceSyncResult(
        updated=tuple(entry.path for entry in plan.changed),
        removed=plan.removed,
        tree_sha=plan.tree_sha,
        source_commit=plan.source_commit,
    )


def ensure_resource_available(path: str, session=None) -> str:
    """Descarga y valida un recurso opcional cuando la interfaz lo necesita."""
    normalized = _normalize_relative_path(path)
    effective = ruta_recurso(*normalized.split("/"))
    if os.path.isfile(effective):
        return effective

    client = _session_or_requests(session)
    plan = check_resource_updates(session=client)
    entry = next((item for item in plan.resources if item.path == normalized), None)
    if entry is None:
        raise FileNotFoundError(f"El recurso {normalized} no está publicado.")

    data = _download_resource(entry, client)
    destination = resource_cache_path(normalized)
    _atomic_write(destination, data)
    return destination


def active_resource_paths(prefixes: tuple[str, ...] | None = None) -> list[str]:
    state = _load_state()
    resources = state.get("resources") or {}
    if resources:
        paths = list(resources)
    else:
        paths = []
        for root_name in ("lisps", "startup", "scripts", "plotstyles", "masters", "mapas"):
            root = ruta_recurso_instalado(root_name)
            if not os.path.isdir(root):
                continue
            for current, _, files in os.walk(root):
                for name in files:
                    relative = os.path.relpath(os.path.join(current, name), ruta_recurso_instalado())
                    relative = relative.replace("\\", "/")
                    if es_recurso_actualizable(relative):
                        paths.append(relative)
        for exact in ("tutoriales.json",):
            if os.path.isfile(ruta_recurso_instalado(exact)):
                paths.append(exact)

    if prefixes:
        paths = [path for path in paths if path.startswith(prefixes)]
    return sorted(set(paths), key=str.lower)


def _cad_state_path() -> str:
    return ruta_cad_usuario(".sincal_resources.json")


def materialize_revision_grip() -> tuple[str, ...]:
    """Installed binaries travel with releases, never the remote resource feed."""
    source_dir = ruta_recurso_instalado("native", "revision-grip")
    if not os.path.isdir(source_dir):
        source_dir = ruta_recurso_instalado("src", "Sincal.RevisionGrip", "bin", "distribution")
    if not os.path.isdir(source_dir):
        return ()
    copied = []
    for name in sorted(os.listdir(source_dir)):
        if not re.fullmatch(r"Sincal\.RevisionGrip\.(?:AutoCAD\.R\d+\.\d+|ZWCAD\.20\d{2})\.dll", name):
            continue
        source = os.path.join(source_dir, name)
        if not os.path.isfile(source):
            continue
        with open(source, "rb") as stream:
            data = stream.read()
        target = ruta_cad_usuario(name)
        try:
            with open(target, "rb") as stream:
                if stream.read() == data:
                    continue
        except FileNotFoundError:
            pass
        try:
            _atomic_write(target, data)
        except PermissionError as exc:
            raise PermissionError(
                f"No se pudo activar {name}: Windows denegó el reemplazo de la DLL. "
                "Cierra AutoCAD y ZWCAD y vuelve a preparar la integración CAD. "
                "Los recursos ya verificados se conservan y no necesitan descargarse otra vez."
            ) from exc
        copied.append(name)
    return tuple(copied)


def materialize_cad_resources() -> tuple[str, ...]:
    pending = _cad_activation_pending_path()
    _atomic_write(pending, b"CAD activation pending\n")
    active = active_resource_paths(CAD_RESOURCE_PREFIXES)
    copied = []
    for relative in active:
        source = ruta_recurso(*relative.split("/"))
        if not os.path.isfile(source):
            raise FileNotFoundError(f"No está disponible el recurso CAD {relative}.")
        destination = ruta_cad_usuario(*relative.split("/"))
        source_size = os.path.getsize(source)
        same = False
        try:
            same = (
                os.path.getsize(destination) == source_size
                and _file_git_blob_sha(destination, source_size) == _file_git_blob_sha(source, source_size)
            )
        except OSError:
            pass
        if not same:
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            fd, temp_path = tempfile.mkstemp(prefix=".sincal-cad-", suffix=".tmp", dir=os.path.dirname(destination))
            os.close(fd)
            try:
                shutil.copy2(source, temp_path)
                os.replace(temp_path, destination)
            except Exception:
                try:
                    os.remove(temp_path)
                except OSError:
                    pass
                raise
            copied.append(relative)

    try:
        with open(_cad_state_path(), encoding="utf-8") as source:
            previous = set(json.load(source).get("resources") or [])
    except (OSError, ValueError, TypeError):
        previous = set()
    active_set = set(active)
    for removed in previous - active_set:
        if removed.startswith(CAD_RESOURCE_PREFIXES):
            try:
                os.remove(ruta_cad_usuario(*removed.split("/")))
            except FileNotFoundError:
                pass

    payload = json.dumps({"resources": active}, indent=2, ensure_ascii=False).encode("utf-8")
    _atomic_write(_cad_state_path(), payload)
    write_cad_loaders(active)
    copied.extend(materialize_revision_grip())
    os.remove(pending)
    return tuple(copied)


def write_cad_loaders(paths=None) -> None:
    """Regenerate document loaders even when no resource bytes changed."""
    if paths is None:
        paths = active_resource_paths(("lisps/", "startup/"))
    lines = []
    for relative in sorted(set(paths), key=str.lower):
        if not relative.startswith(("lisps/", "startup/")) or not relative.lower().endswith(".lsp"):
            continue
        if relative.rsplit("/", 1)[-1].lower() in {"acaddoc.lsp", "zwcaddoc.lsp"}:
            continue
        path = ruta_cad_usuario(*relative.split("/")).replace("\\", "/")
        # A broken LISP must not prevent later commands from being registered.
        escaped = path.replace('"', '\\"')
        label = relative.replace('"', '\\"')
        lines.append(f'(setq sincal-load-result (vl-catch-all-apply \'load (list "{escaped}")))')
        lines.append('(if (vl-catch-all-error-p sincal-load-result) '
                     f'(princ (strcat "\\n[SINCAL] Error al cargar {label}: " '
                     '(vl-catch-all-error-message sincal-load-result))))')
    data = ('(vl-load-com)\n' + '\n'.join(lines) + '\n(princ)\n').encode("utf-8")
    for name in ("acaddoc.lsp", "zwcaddoc.lsp"):
        _atomic_write(ruta_cad_usuario(name), data)
