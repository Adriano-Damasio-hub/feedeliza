from __future__ import annotations

import os
import mimetypes
from typing import Any, Iterable, Optional, Dict

import requests
from django.conf import settings
from django.utils import timezone
from django.utils.text import slugify

from .models import PublerSettings, PublerWorkspace, PublerAccount


PUBLER_BASE_URL = "https://app.publer.com/api/v1"


class PublerAPIError(Exception):
    pass


def get_publer_token() -> str:
    """
    Prioridade:
      1) settings.PUBLER_API_TOKEN
      2) PublerSettings singleton (token)
    """
    token = (getattr(settings, "PUBLER_API_TOKEN", "") or "").strip()
    if token:
        return token

    # fallback para singleton
    try:
        s = PublerSettings.get_solo()
        return (getattr(s, "token", "") or "").strip()
    except Exception:
        return ""


def publer_request(
    method: str,
    path: str,
    *,
    params=None,
    data=None,
    json=None,          # mantém exatamente esse nome (compat com requests)
    files=None,
    workspace_id: str | None = None,
    timeout: int = 60,
) -> Any:
    """
    Wrapper HTTP para Publer API v1.
    - Constrói URL a partir de PUBLER_BASE_URL e `path` relativo.
    - Injeta Authorization Bearer-API e Publer-Workspace-Id quando disponível.
    """
    token = get_publer_token()
    if not token:
        raise PublerAPIError("PUBLER_API_TOKEN não configurado (nem em settings nem em PublerSettings).")

    if path.startswith("http://") or path.startswith("https://"):
        url = path
    else:
        url = f"{PUBLER_BASE_URL}/{path.lstrip('/')}"

    headers = {
        "Authorization": f"Bearer-API {token}",
        "Accept": "application/json",
    }
    if workspace_id:
        headers["Publer-Workspace-Id"] = str(workspace_id)

    resp = requests.request(
        method=method.upper(),
        url=url,
        params=params,
        data=data,
        json=json,
        files=files,
        headers=headers,
        timeout=timeout,
    )

    try:
        payload = resp.json()
    except Exception:
        payload = {"raw": (resp.text or "").strip()}

    if resp.status_code >= 400:
        raise PublerAPIError(f"Publer HTTP {resp.status_code} ({method.upper()} {url}): {payload}")

    return payload


def sync_workspaces() -> list[PublerWorkspace]:
    data = publer_request(method="GET", path="/workspaces")
    if not isinstance(data, list):
        raise PublerAPIError("Formato inesperado ao listar workspaces.")

    now = timezone.now()
    out: list[PublerWorkspace] = []

    for w in data:
        if not isinstance(w, dict):
            continue

        publer_id = (w.get("id") or "").strip()
        if not publer_id:
            continue

        name = (w.get("name") or "").strip()

        obj, _ = PublerWorkspace.objects.update_or_create(
            publer_id=publer_id,
            defaults={"name": name, "raw": w, "synced_at": now},
        )
        out.append(obj)

    return out


def sync_accounts(workspace_publer_id: str) -> list[PublerAccount]:
    ws_id = (workspace_publer_id or "").strip()
    if not ws_id:
        raise PublerAPIError("workspace_publer_id vazio (não há workspace selecionado).")

    data = publer_request(method="GET", path="/accounts", workspace_id=ws_id)
    if not isinstance(data, list):
        raise PublerAPIError("Formato inesperado ao listar contas (/accounts).")

    ws, _ = PublerWorkspace.objects.get_or_create(publer_id=ws_id, defaults={"name": ""})
    now = timezone.now()
    out: list[PublerAccount] = []

    for a in data:
        if not isinstance(a, dict):
            continue

        publer_id = (a.get("id") or "").strip()
        if not publer_id:
            continue

        provider = (a.get("provider") or "").strip()
        name = (a.get("name") or "").strip()
        social_id = str(a.get("social_id") or "").strip()
        picture = (a.get("picture") or a.get("picture_url") or "").strip()
        acc_type = (a.get("type") or "").strip()

        obj, _ = PublerAccount.objects.update_or_create(
            workspace=ws,
            publer_id=publer_id,
            defaults={
                "provider": provider,
                "name": name,
                "social_id": social_id,
                "picture_url": picture,
                "account_type": acc_type,
                "raw": a,
                "synced_at": now,
            },
        )
        out.append(obj)

    return out


def publer_upload_media_bytes(
    *,
    workspace_id: str,
    filename: str,
    content: bytes,
    content_type: Optional[str] = None,
    direct_upload: bool = False,
    in_library: bool = False,
    timeout: int = 90,
) -> dict:
    """
    Upload síncrono (multipart/form-data) -> retorna objeto com 'id' do media.
    Endpoint: POST /api/v1/media. (síncrono)
    """
    token = get_publer_token()
    if not token:
        raise PublerAPIError("Token Publer ausente.")

    url = PUBLER_BASE_URL.rstrip("/") + "/media"

    headers = {
        "Authorization": f"Bearer-API {token}",
        "Publer-Workspace-Id": str(workspace_id),
        "Accept": "application/json",
    }

    data = {
        "direct_upload": str(bool(direct_upload)).lower(),
        "in_library": str(bool(in_library)).lower(),
    }

    files = {
        "file": (
            filename,
            content,
            content_type or "application/octet-stream",
        )
    }

    r = requests.post(url, headers=headers, data=data, files=files, timeout=timeout)
    try:
        payload = r.json()
    except Exception:
        payload = {"raw": (r.text or "")[:500]}

    if r.status_code >= 400:
        raise PublerAPIError(f"Publer media upload failed ({r.status_code}): {payload}")

    if not isinstance(payload, dict) or not payload.get("id"):
        raise PublerAPIError(f"Resposta inesperada no upload de mídia: {payload}")

    return payload


def publer_upload_media_from_url(
    *,
    workspace_id: str,
    file_url: str,
    filename: Optional[str] = None,
    direct_upload: bool = False,
    in_library: bool = False,
    timeout: int = 90,
) -> dict:
    """
    Baixa a imagem (URL) e faz upload direto para o Publer via /media (síncrono).
    Evita o fluxo assíncrono do /media/from-url.
    """
    resp = requests.get(file_url, timeout=timeout)
    resp.raise_for_status()

    guessed_name = os.path.basename(file_url.split("?")[0]) or "image"
    safe_name = (filename or guessed_name).replace("/", "-").replace("\\", "-")
    if "." not in safe_name:
        # tenta inferir extensão do content-type
        ct = resp.headers.get("Content-Type") or ""
        ext = mimetypes.guess_extension(ct.split(";")[0].strip()) if ct else None
        safe_name += ext or ".png"

    ctype = (
        resp.headers.get("Content-Type")
        or mimetypes.guess_type(safe_name)[0]
        or "application/octet-stream"
    )

    return publer_upload_media_bytes(
        workspace_id=str(workspace_id),
        filename=safe_name,
        content=resp.content,
        content_type=ctype,
        direct_upload=direct_upload,
        in_library=in_library,
        timeout=timeout,
    )


def publer_upload_many_media_from_urls(
    *,
    workspace_id: str,
    urls: Iterable[str],
    filename_prefix: str = "carousel",
    direct_upload: bool = False,
    in_library: bool = False,
    timeout: int = 90,
) -> list[dict]:
    out: list[dict] = []
    prefix = slugify(filename_prefix) or "carousel"

    for i, u in enumerate(urls, start=1):
        # não força .png; deixa o from_url tentar inferir se precisar
        fn = f"{prefix}-{i:02d}"
        out.append(
            publer_upload_media_from_url(
                workspace_id=str(workspace_id),
                file_url=u,
                filename=fn,
                direct_upload=direct_upload,
                in_library=in_library,
                timeout=timeout,
            )
        )

    return out


def _extract_job_id(payload: Any) -> Optional[str]:
    """
    Cobertura ampla:
      - {"job_id": "..."}
      - {"data": {"job_id": "..."}}
      - {"success": true, "data": {"job_id": "..."}}
      - {"job": {"job_id": "..."}}
    """
    if not isinstance(payload, dict):
        return None

    if payload.get("job_id"):
        return str(payload["job_id"])

    data = payload.get("data")
    if isinstance(data, dict) and data.get("job_id"):
        return str(data["job_id"])

    job = payload.get("job")
    if isinstance(job, dict) and job.get("job_id"):
        return str(job["job_id"])

    # fallback (algumas libs retornam "id" por convenção)
    if payload.get("id"):
        return str(payload["id"])

    return None


def publer_create_posts_job(
    *,
    workspace_id: str,
    provider: str,
    content_type: str,
    account_id: str,
    text: str,
    media_ids: list[str],
    link_url: str | None = None,
    state: str = "scheduled",
    scheduled_at: str | None = None,  # ISO timestamp
    publish_now: bool = True,
) -> dict:
    """
    Cria job de post no Publer.

    Endpoints:
      - POST /posts/schedule         (draft/scheduled)
      - POST /posts/schedule/publish (publica agora)

    Observações práticas:
      - Para publicar em rede conectada (ex.: instagram), use networks[provider]
      - "default" só faz sentido em draft_public/draft_private (sem accounts)
      - Para carrossel IG, o Publer costuma aceitar "photo" com múltiplas mídias.
    """
    provider = (provider or "").strip().lower() or "instagram"
    content_type = (content_type or "").strip().lower() or "photo"
    state = (state or "").strip().lower() or "scheduled"

    # Media array no formato esperado
    media = [{"id": str(mid), "alt_text": f"Slide {i}/{len(media_ids)}"} for i, mid in enumerate(media_ids, start=1)]

    # Draft público/privado: usa "default" e não inclui accounts
    if state in ("draft_public", "draft_private"):
        networks = {
            "default": {
                "type": content_type,
                "text": text,
                "media": media,
            }
        }
        post_obj: dict = {"networks": networks}
    else:
        networks = {
            provider: {
                "type": content_type,
                "text": text,
                "media": media,
            }
        }
        account_obj: dict = {"id": str(account_id)}
        if scheduled_at:
            account_obj["scheduled_at"] = scheduled_at

        post_obj = {"networks": networks, "accounts": [account_obj]}

    # Link associado ao post (usado no Link in Bio e listagem de posts).
    normalized_link_url = (link_url or "").strip()
    if normalized_link_url:
        post_obj["url"] = normalized_link_url

    payload = {"bulk": {"state": state, "posts": [post_obj]}}

    endpoint = "/posts/schedule/publish" if publish_now else "/posts/schedule"
    return publer_request("POST", endpoint, workspace_id=str(workspace_id), json=payload)


def publer_job_status(*, workspace_id: str, job_id: str) -> dict:
    """
    GET /api/v1/job_status/{job_id}
    Retorna {"success": true, "data": {...}} em vários casos.
    """
    data = publer_request("GET", f"/job_status/{job_id}", workspace_id=str(workspace_id))
    if not isinstance(data, dict):
        raise PublerAPIError(f"Resposta inesperada em job_status: {data}")
    return data
