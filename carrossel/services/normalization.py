import unicodedata


def norm_key(s: str) -> str:
    """
    Normaliza chaves para comparar:
      - trim
      - lower
      - remove acentos
      - colapsa espaços
    """
    if s is None:
        return ""
    s = str(s).strip().lower()
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    s = " ".join(s.split())
    return s


def flatten_webhook_kv(carousel_json: dict, page_payload: dict) -> dict:
    """
    Constrói um dicionário (normalizado) de chave->valor (texto) vindo do webhook.
    """
    out = {}

    def _put(k, v):
        k2 = norm_key(k)
        if not k2:
            return
        if v is None:
            return
        if isinstance(v, (dict, list)):
            return
        v2 = str(v).strip()
        if not v2:
            return
        out[k2] = v2

    if isinstance(page_payload, dict):
        for k, v in page_payload.items():
            if k == "slots":
                continue
            _put(k, v)

        if isinstance(page_payload.get("slots"), dict):
            for k, v in page_payload["slots"].items():
                _put(k, v)

    if isinstance(carousel_json, dict) and isinstance(carousel_json.get("slots"), dict):
        for k, v in carousel_json["slots"].items():
            _put(k, v)

    if isinstance(carousel_json, dict):
        _put("legenda", carousel_json.get("legenda", ""))

        hashtags = carousel_json.get("hashtags", []) or []
        if isinstance(hashtags, list):
            if len(hashtags) > 0:
                _put("hashtag1", hashtags[0])
            if len(hashtags) > 1:
                _put("hashtag2", hashtags[1])

    return out
