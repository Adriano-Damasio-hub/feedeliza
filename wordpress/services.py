from __future__ import annotations

import base64
import json
import os
import re
import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse

import requests
from django.core.files.storage import default_storage

from .models import WPPost, WPCategory


# ✅ no seu caso: sem subpasta. Mantém lista, mas só com "".
CANDIDATE_PREFIXES = [""]

MO_TOKEN_PATH = "/wp-json/api/v1/token"
MO_VALIDATE_PATH = "/wp-json/api/v1/token-validate"


def _safe_str(v) -> str:
    return (v or "").strip() if isinstance(v, str) else ""


def _slugify(text: str) -> str:
    text = _safe_str(text).lower()
    text = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE)
    text = re.sub(r"[\s_-]+", "-", text).strip("-")
    return text[:80] or "categoria"


def _jwt_decode_payload_noverify(token: str) -> dict | None:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        payload_b64 = parts[1]
        pad = "=" * (-len(payload_b64) % 4)
        payload_json = base64.urlsafe_b64decode(payload_b64 + pad).decode("utf-8", errors="ignore")
        return json.loads(payload_json)
    except Exception:
        return None


def _parse_wp_token(token_str: str) -> tuple[str, str]:
    """
    token_str: "usuario:senha"
    """
    token_str = _safe_str(token_str)
    if ":" not in token_str:
        raise ValueError("wordpress_token inválido. Use o formato usuario:senha")
    u, p = token_str.split(":", 1)
    u, p = _safe_str(u), _safe_str(p)
    if not u or not p:
        raise ValueError("wordpress_token inválido. usuario e senha não podem ser vazios.")
    return u, p


def _ensure_http_scheme(url: str) -> str:
    """
    Se o usuário salvou "simetasc.com.br" sem scheme, assume https.
    """
    url = _safe_str(url)
    if not url:
        return url
    if url.startswith("http://") or url.startswith("https://"):
        return url
    return "https://" + url.lstrip("/")


@dataclass
class PublishResult:
    ok: bool
    error: Optional[str] = None
    api_base: Optional[str] = None
    jwt_prefix: Optional[str] = None
    category_ids: Optional[list[int]] = None
    media_id: Optional[int] = None
    post_id: Optional[int] = None
    post_link: Optional[str] = None


class MiniOrangeJWTClient:
    def __init__(
        self,
        wp_site: str,
        username: str,
        password: str,
        timeout: int = 120,
        header_name: str = "Authorization",
        verify_ssl: bool = True,
    ):
        self.wp_site = _ensure_http_scheme(wp_site).rstrip("/")
        self.username = username
        self.password = password
        self.timeout = timeout
        self.header_name = header_name
        self.verify_ssl = bool(verify_ssl)

        self.session = requests.Session()
        self.session.verify = self.verify_ssl  # ✅ coerente em todas as requests

        self._token: Optional[str] = None
        self._exp_epoch: Optional[int] = None
        self._prefix: Optional[str] = None

    @property
    def prefix(self) -> Optional[str]:
        return self._prefix

    def _is_token_valid_now(self) -> bool:
        if not self._token:
            return False
        if not self._exp_epoch:
            return True
        return int(time.time()) < (int(self._exp_epoch) - 30)

    def _set_token(self, token: str):
        self._token = token
        payload = _jwt_decode_payload_noverify(token) or {}
        exp = payload.get("exp")
        self._exp_epoch = int(exp) if isinstance(exp, (int, float)) else None

    def _fetch_token(self) -> str:
        last_err = None

        for prefix in CANDIDATE_PREFIXES:
            token_url = f"{self.wp_site}{prefix}{MO_TOKEN_PATH}"

            try:
                r = self.session.post(
                    token_url,
                    data={"username": self.username, "password": self.password},
                    timeout=self.timeout,
                    verify=self.verify_ssl,
                )

                if r.status_code == 200:
                    data = r.json() if (r.headers.get("Content-Type", "").startswith("application/json")) else {}
                    token = _safe_str(data.get("jwt_token"))
                    if token:
                        self._prefix = prefix
                        self._set_token(token)
                        return token

                last_err = f"{token_url} -> {r.status_code} | {r.text[:300]}"

            except requests.exceptions.SSLError:
                # ✅ NÃO engole: deixa subir para o publicar_wp_post ativar retry verify_ssl=False
                raise

            except Exception as e:
                last_err = f"{token_url} -> {type(e).__name__}: {e}"
                continue

        raise RuntimeError(f"Não consegui obter JWT no miniOrange. Último erro: {last_err}")

    def get_token(self) -> str:
        if self._is_token_valid_now():
            return self._token  # type: ignore[return-value]
        return self._fetch_token()

    def _auth_headers(self, extra: dict | None = None) -> dict:
        h = dict(extra or {})
        h[self.header_name] = f"Bearer {self.get_token()}"
        h.setdefault("Accept", "application/json")
        return h

    def request(self, method: str, url: str, require_auth: bool = True, **kwargs):
        kwargs.setdefault("timeout", self.timeout)
        kwargs.setdefault("verify", self.verify_ssl)

        if require_auth:
            headers_in = kwargs.pop("headers", None)
            kwargs["headers"] = self._auth_headers(headers_in)

        r = self.session.request(method, url, **kwargs)

        if require_auth and r.status_code in (401, 403):
            self._fetch_token()  # pode levantar SSLError e agora vai subir
            headers_in = kwargs.get("headers") or {}
            headers_in[self.header_name] = f"Bearer {self._token}"
            kwargs["headers"] = headers_in
            r = self.session.request(method, url, **kwargs)

        return r

    def validate_token(self) -> bool:
        prefix = self._prefix or ""
        url = f"{self.wp_site}{prefix}{MO_VALIDATE_PATH}"

        r = self.request("GET", url, require_auth=True)
        if r.status_code == 200:
            try:
                data = r.json()
                return str(data.get("status")).upper() == "TRUE"
            except Exception:
                return False

        r = self.request("POST", url, require_auth=True)
        if r.status_code == 200:
            try:
                data = r.json()
                return str(data.get("status")).upper() == "TRUE"
            except Exception:
                return False

        return False


def _detectar_wp_api_base(jwt: MiniOrangeJWTClient) -> str:
    # se houver problema SSL, agora isso sobe como SSLError e o publicar_wp_post faz retry
    jwt.get_token()

    prefixes = []
    if jwt.prefix is not None:
        prefixes.append(jwt.prefix)
    for p in CANDIDATE_PREFIXES:
        if p not in prefixes:
            prefixes.append(p)

    for prefixo in prefixes:
        base = f"{jwt.wp_site}{prefixo}/wp-json/wp/v2"
        teste = f"{base}/types/post"
        r = jwt.request("GET", teste, require_auth=True)
        if r.status_code in (200, 401, 403):
            return base

    raise RuntimeError(
        "Não consegui acessar o WP REST API nos caminhos comuns após obter JWT. "
        "Possíveis causas: REST API bloqueada, ou permalinks/rewrite quebrado."
    )


def _garantir_categoria_id(jwt: MiniOrangeJWTClient, api_base: str, nome_categoria: str) -> int:
    nome_categoria = _safe_str(nome_categoria) or "Geral"

    r = jwt.request(
        "GET",
        f"{api_base}/categories",
        require_auth=True,
        params={"search": nome_categoria, "per_page": 100},
    )
    r.raise_for_status()
    itens = r.json() if isinstance(r.json(), list) else []

    for c in itens:
        if isinstance(c, dict) and (c.get("name") or "").strip().lower() == nome_categoria.lower():
            return int(c["id"])

    payload = {"name": nome_categoria, "slug": _slugify(nome_categoria)}
    r2 = jwt.request("POST", f"{api_base}/categories", require_auth=True, json=payload)
    r2.raise_for_status()
    return int(r2.json()["id"])


def _upload_media_from_bytes(
    jwt: MiniOrangeJWTClient,
    api_base: str,
    data_bytes: bytes,
    filename: str,
    content_type: str,
) -> int:
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Content-Type": content_type,
    }
    r = jwt.request("POST", f"{api_base}/media", require_auth=True, data=data_bytes, headers=headers)
    r.raise_for_status()
    return int(r.json()["id"])


def _download_image_bytes(
    image_url: str,
    referer_url: str,
    timeout: int = 120,
    verify_ssl: bool = True,
) -> tuple[bytes, str, str]:
    """
    Mantém a correção anti-403: User-Agent + Referer.
    Permite verify_ssl=False quando necessário.
    """
    image_url = _safe_str(image_url)
    referer_url = _safe_str(referer_url) or "https://google.com/"

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        "Referer": referer_url,
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        "Connection": "keep-alive",
    }

    s = requests.Session()
    r = s.get(
        image_url,
        headers=headers,
        timeout=timeout,
        allow_redirects=True,
        verify=verify_ssl,
    )
    r.raise_for_status()

    content_type_full = (r.headers.get("Content-Type") or "").strip()
    content_type = content_type_full.split(";")[0].strip() if content_type_full else "image/jpeg"

    path = urlparse(image_url).path
    filename = os.path.basename(path) or "capa.jpg"
    if "." not in filename:
        ext_map = {
            "image/jpeg": ".jpg",
            "image/jpg": ".jpg",
            "image/png": ".png",
            "image/webp": ".webp",
            "image/gif": ".gif",
        }
        filename += ext_map.get(content_type, ".jpg")

    return r.content, content_type, filename


def _looks_like_ssl_error_message(msg: str) -> bool:
    m = (msg or "").lower()
    return (
        "certificate verify failed" in m
        or "cert_verify_failed" in m
        or "sslerror" in m
        or "self signed" in m
        or "sslc" in m
    )


def publicar_wp_post(post_obj: WPPost, timeout: int = 120) -> PublishResult:
    """
    Publica (ou atualiza) um WPPost no WordPress do Cliente, usando miniOrange JWT.

    - Credenciais: Cliente.wordpress_token (usuario:senha)
    - Base: Cliente.wordpress_site_url
    - SSL: tenta verify_ssl=True; se falhar por certificado, retry 1x com verify_ssl=False
    """
    cliente = post_obj.cliente

    wp_site = _safe_str(getattr(cliente, "wordpress_site_url", "") or "")
    if not wp_site:
        return PublishResult(ok=False, error="Cliente sem wordpress_site_url configurado.")

    token_str = _safe_str(getattr(cliente, "wordpress_token", "") or "")
    if not token_str:
        return PublishResult(ok=False, error="Cliente sem wordpress_token configurado (formato usuario:senha).")

    try:
        user, password = _parse_wp_token(token_str)
    except Exception as e:
        return PublishResult(ok=False, error=f"wordpress_token inválido: {type(e).__name__}: {e}")

    def _run_publish(verify_ssl: bool) -> PublishResult:
        jwt = MiniOrangeJWTClient(
            wp_site=wp_site,
            username=user,
            password=password,
            timeout=timeout,
            verify_ssl=verify_ssl,
        )

        api_base = _detectar_wp_api_base(jwt)

        # categorias
        cat_ids: list[int] = []
        selected_cats = list(post_obj.categories.all())
        if not selected_cats:
            cat_obj, _ = WPCategory.objects.get_or_create(
                cliente=cliente,
                name="Geral",
                defaults={"slug": "geral"},
            )
            selected_cats = [cat_obj]

        for cat in selected_cats:
            if cat.wp_id:
                cat_ids.append(int(cat.wp_id))
                continue

            wp_id = _garantir_categoria_id(jwt, api_base, cat.name)
            cat.wp_id = wp_id
            cat.slug = cat.slug or _slugify(cat.name)
            cat.save(update_fields=["wp_id", "slug"])
            cat_ids.append(int(wp_id))

        # imagem destacada
        media_id: Optional[int] = None

        if post_obj.featured_image:
            path = post_obj.featured_image.name
            with default_storage.open(path, "rb") as f:
                data_bytes = f.read()
            filename = os.path.basename(path) or "featured.jpg"

            ext = os.path.splitext(filename)[1].lower()
            ctype = "image/jpeg"
            if ext == ".png":
                ctype = "image/png"
            elif ext == ".webp":
                ctype = "image/webp"
            elif ext == ".gif":
                ctype = "image/gif"

            media_id = _upload_media_from_bytes(jwt, api_base, data_bytes, filename, ctype)

        elif post_obj.featured_image_url:
            img_bytes, ctype, filename = _download_image_bytes(
                post_obj.featured_image_url,
                referer_url=wp_site,
                timeout=timeout,
                verify_ssl=verify_ssl,
            )
            media_id = _upload_media_from_bytes(jwt, api_base, img_bytes, filename, ctype)

        payload = {
            "title": post_obj.title,
            "content": post_obj.content or "",
            "excerpt": post_obj.excerpt or "",
            "status": post_obj.status,
            "categories": cat_ids,
        }
        if media_id:
            payload["featured_media"] = media_id

        if post_obj.wp_post_id:
            url = f"{api_base}/posts/{post_obj.wp_post_id}"
            r = jwt.request("POST", url, require_auth=True, json=payload)
        else:
            url = f"{api_base}/posts"
            r = jwt.request("POST", url, require_auth=True, json=payload)

        r.raise_for_status()
        data = r.json()

        post_obj.wp_post_id = data.get("id") or post_obj.wp_post_id
        post_obj.wp_link = data.get("link") or post_obj.wp_link
        post_obj.wp_api_base = api_base
        post_obj.wp_jwt_prefix = jwt.prefix or ""
        post_obj.last_error = None

        if post_obj.status == "publish":
            from django.utils import timezone
            post_obj.last_published_at = timezone.now()

        post_obj.save()

        return PublishResult(
            ok=True,
            api_base=api_base,
            jwt_prefix=jwt.prefix,
            category_ids=cat_ids,
            media_id=media_id,
            post_id=post_obj.wp_post_id,
            post_link=post_obj.wp_link,
        )

    # ✅ 1ª tentativa: SSL verificado
    try:
        return _run_publish(verify_ssl=True)

    # ✅ se for SSLError “real”, retry com verify_ssl=False
    except requests.exceptions.SSLError as e:
        try:
            return _run_publish(verify_ssl=False)
        except Exception as e2:
            err = f"{type(e2).__name__}: {e2}"
            post_obj.last_error = err
            post_obj.save(update_fields=["last_error"])
            return PublishResult(ok=False, error=err)

    # ✅ se veio encapsulado como RuntimeError (ou outro), mas mensagem é de SSL, retry também
    except Exception as e:
        msg = str(e)
        if _looks_like_ssl_error_message(msg):
            try:
                return _run_publish(verify_ssl=False)
            except Exception as e2:
                err = f"{type(e2).__name__}: {e2}"
                post_obj.last_error = err
                post_obj.save(update_fields=["last_error"])
                return PublishResult(ok=False, error=err)

        err = f"{type(e).__name__}: {e}"
        post_obj.last_error = err
        post_obj.save(update_fields=["last_error"])
        return PublishResult(ok=False, error=err)

# wordpress/services.py (ADICIONE AO FINAL)


from dataclasses import dataclass
from typing import Any, Optional, Iterable
from django.db import transaction
from django.utils import timezone

# Reaproveita:
# - MiniOrangeJWTClient
# - _detectar_wp_api_base
# - _safe_str
# - _slugify
# - _garantir_categoria_id (para push/garantia; no pull não precisa)
# Models:
# - WPCategory
# - WPPost


@dataclass
class SyncResult:
    ok: bool
    error: Optional[str] = None
    api_base: Optional[str] = None
    categories_upserted: int = 0
    posts_upserted: int = 0
    posts_marked_missing: int = 0


def _wp_get_all_paginated(
    jwt: MiniOrangeJWTClient,
    url: str,
    params: Optional[dict[str, Any]] = None,
    per_page: int = 100,
) -> list[dict[str, Any]]:
    """
    Faz GET paginado no WP REST API v2 usando headers X-WP-TotalPages.
    WP limita per_page em 100. :contentReference[oaicite:2]{index=2}
    """
    params = dict(params or {})
    params.setdefault("per_page", min(int(per_page), 100))

    all_items: list[dict[str, Any]] = []
    page = 1

    while True:
        params["page"] = page
        r = jwt.request("GET", url, require_auth=True, params=params)
        r.raise_for_status()

        data = r.json()
        if not isinstance(data, list):
            break

        all_items.extend([x for x in data if isinstance(x, dict)])

        total_pages = r.headers.get("X-WP-TotalPages") or r.headers.get("x-wp-totalpages")
        try:
            total_pages_i = int(total_pages) if total_pages else 1
        except Exception:
            total_pages_i = 1

        if page >= total_pages_i:
            break

        page += 1

    return all_items


def _wp_extract_rendered(field: Any) -> str:
    """
    WP retorna title/content/excerpt como objeto { rendered: "..."}.
    """
    if isinstance(field, dict):
        return _safe_str(field.get("rendered"))
    return _safe_str(field)


def _wp_extract_featured_image_url(post_data: Any) -> str:
    """
    Extrai URL da imagem destacada de payloads comuns do WP REST API.
    Tenta múltiplos formatos para manter compatibilidade com diferentes plugins/temas.
    """
    if not isinstance(post_data, dict):
        return ""

    direct = _safe_str(post_data.get("featured_media_src_url") or post_data.get("jetpack_featured_media_url"))
    if direct:
        return direct

    yoast = post_data.get("yoast_head_json")
    if isinstance(yoast, dict):
        og_images = yoast.get("og_image")
        if isinstance(og_images, list):
            for item in og_images:
                if isinstance(item, dict):
                    url = _safe_str(item.get("url"))
                    if url:
                        return url

    embedded = post_data.get("_embedded")
    if isinstance(embedded, dict):
        featured_list = embedded.get("wp:featuredmedia")
        if isinstance(featured_list, list):
            for media in featured_list:
                if not isinstance(media, dict):
                    continue

                url = _safe_str(media.get("source_url"))
                if url:
                    return url

                guid = media.get("guid")
                if isinstance(guid, dict):
                    url = _safe_str(guid.get("rendered"))
                    if url:
                        return url

                media_details = media.get("media_details")
                if isinstance(media_details, dict):
                    sizes = media_details.get("sizes")
                    if isinstance(sizes, dict):
                        for key in ("full", "large", "medium_large", "medium", "thumbnail"):
                            candidate = sizes.get(key)
                            if isinstance(candidate, dict):
                                url = _safe_str(candidate.get("source_url"))
                                if url:
                                    return url

    return ""


@transaction.atomic
def sync_wp_categories(cliente, timeout: int = 120, verify_ssl: bool = True) -> tuple[MiniOrangeJWTClient, str, int]:
    """
    Pull das categorias do WordPress para o banco local.
    Retorna: (jwt_client, api_base, count_upserted)
    """
    wp_site = _safe_str(getattr(cliente, "wordpress_site_url", "") or "")
    token_str = _safe_str(getattr(cliente, "wordpress_token", "") or "")
    if not wp_site:
        raise RuntimeError("Cliente sem wordpress_site_url.")
    if not token_str:
        raise RuntimeError("Cliente sem wordpress_token (usuario:senha).")

    user, password = _parse_wp_token(token_str)

    jwt = MiniOrangeJWTClient(
        wp_site=wp_site,
        username=user,
        password=password,
        timeout=timeout,
        verify_ssl=verify_ssl,
    )
    api_base = _detectar_wp_api_base(jwt)

    url = f"{api_base}/categories"
    items = _wp_get_all_paginated(jwt, url, params={"context": "edit"})

    upserted = 0
    for c in items:
        wp_id = c.get("id")
        if not wp_id:
            continue

        name = _safe_str(c.get("name"))
        slug = _safe_str(c.get("slug")) or _slugify(name)

        defaults = {
            "name": name or f"Categoria {wp_id}",
            "slug": slug,
        }

        # Ajuste aqui se seu model tiver outros campos (description/count etc.)
        obj, created = WPCategory.objects.update_or_create(
            cliente=cliente,
            wp_id=int(wp_id),
            defaults=defaults,
        )

        # Se existirem categorias locais criadas sem wp_id, você pode tentar casar por slug/nome aqui.
        upserted += 1

    return jwt, api_base, upserted


@transaction.atomic
def sync_wp_posts(
    cliente,
    jwt: MiniOrangeJWTClient,
    api_base: str,
    timeout: int = 120,
    statuses: Optional[Iterable[str]] = None,
    mark_missing_as_deleted: bool = False,
) -> tuple[int, int]:
    """
    Pull dos posts do WP para o banco local.
    - statuses: lista tipo ["publish","draft","pending","private"].
    - mark_missing_as_deleted: se True, marca posts locais como "removidos" quando não aparecerem no WP.
    """
    statuses = list(statuses or ["publish", "draft", "pending", "private"])

    # Em WP v2, para ver drafts/private normalmente você precisa auth + context=edit.
    # Vamos buscar por status (uma chamada por status, para evitar limitações).
    pulled_posts: list[dict[str, Any]] = []
    for st in statuses:
        url = f"{api_base}/posts"
        items = _wp_get_all_paginated(
            jwt,
            url,
            params={
                "context": "edit",
                "status": st,
                "orderby": "modified",
                "order": "desc",
                "_embed": 1,
            },
        )
        pulled_posts.extend(items)

    # De-dup por id (pode vir repetido se WP resolver status de forma diferente)
    by_id: dict[int, dict[str, Any]] = {}
    for p in pulled_posts:
        pid = p.get("id")
        if isinstance(pid, int):
            by_id[pid] = p

    upserted = 0
    remote_ids: set[int] = set(by_id.keys())

    for wp_id, p in by_id.items():
        title = _wp_extract_rendered(p.get("title"))
        content = _wp_extract_rendered(p.get("content"))
        excerpt = _wp_extract_rendered(p.get("excerpt"))

        slug = _safe_str(p.get("slug")) or _slugify(title)
        status = _safe_str(p.get("status")) or "draft"
        link = _safe_str(p.get("link"))
        featured_image_url = _wp_extract_featured_image_url(p)

        defaults = {
            "title": title or f"Post {wp_id}",
            "content": content,
            "excerpt": excerpt,
            "status": status,
            "wp_link": link,
            "featured_image_url": featured_image_url or None,
            # Se você tiver campos extras, guarde aqui:
            # "wp_api_base": api_base,
            # "wp_jwt_prefix": jwt.prefix or "",
            # "last_pulled_at": timezone.now(),
        }

        # Compat: só inclui slug se o model possuir esse campo.
        has_slug_field = any(f.name == "slug" for f in WPPost._meta.fields)
        if has_slug_field:
            defaults["slug"] = slug

        obj, created = WPPost.objects.update_or_create(
            cliente=cliente,
            wp_post_id=int(wp_id),
            defaults=defaults,
        )

        # Categorias do post (opcional)
        # Se seu WPPost tiver M2M categories, você pode sincronizar:
        try:
            cat_ids = p.get("categories") or []
            if hasattr(obj, "categories") and isinstance(cat_ids, list):
                local_cats = list(WPCategory.objects.filter(cliente=cliente, wp_id__in=cat_ids))
                obj.categories.set(local_cats)
        except Exception:
            pass

        upserted += 1

    marked = 0
    if mark_missing_as_deleted:
        # Se seu WPPost tiver um campo boolean `is_deleted`, você marca.
        # Se não tiver, eu recomendo criar (melhor do que deletar do banco).
        qs = WPPost.objects.filter(cliente=cliente).exclude(wp_post_id__in=list(remote_ids))
        if qs.exists():
            if hasattr(WPPost, "is_deleted"):
                marked = qs.update(is_deleted=True)
            else:
                # fallback: apenas conta; não faz nada
                marked = qs.count()

    return upserted, marked


def sync_wp_all(cliente, timeout: int = 120, verify_ssl: bool = True) -> SyncResult:
    """
    Sincroniza (pull) categorias + posts do WordPress do cliente.
    Faz retry do SSL se necessário (mesma lógica que você já usou no publish).
    """
    try:
        jwt, api_base, cats = sync_wp_categories(cliente, timeout=timeout, verify_ssl=verify_ssl)

        posts, marked = sync_wp_posts(
            cliente,
            jwt=jwt,
            api_base=api_base,
            timeout=timeout,
            statuses=["publish", "draft", "pending", "private"],
            mark_missing_as_deleted=False,
        )

        return SyncResult(
            ok=True,
            api_base=api_base,
            categories_upserted=cats,
            posts_upserted=posts,
            posts_marked_missing=marked,
        )

    except requests.exceptions.SSLError as e:
        msg = str(e)
        if verify_ssl and ("CERTIFICATE_VERIFY_FAILED" in msg or "certificate verify failed" in msg.lower()):
            # retry 1x
            try:
                return sync_wp_all(cliente, timeout=timeout, verify_ssl=False)
            except Exception as e2:
                return SyncResult(ok=False, error=f"{type(e2).__name__}: {e2}")
        return SyncResult(ok=False, error=f"{type(e).__name__}: {e}")

    except Exception as e:
        return SyncResult(ok=False, error=f"{type(e).__name__}: {e}")
