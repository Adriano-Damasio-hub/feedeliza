import json
import requests
from typing import Any, Dict, List


class N8NError(Exception):
    pass


def call_n8n(webhook_url: str, texto: str, timeout: int = 60) -> Dict[str, Any]:
    """
    Chama o webhook n8n e retorna o JSON 'carousel' já parseado.
    Espera o formato atual: lista com [0]['output'] contendo JSON string.
    """
    try:
        response = requests.post(webhook_url, json={"texto": texto}, timeout=timeout)
        response.raise_for_status()
    except requests.RequestException as e:
        raise N8NError(f"Erro ao comunicar com o n8n: {e}") from e

    try:
        data = response.json()
    except json.JSONDecodeError as e:
        raise N8NError("Resposta do n8n não é JSON.") from e

    if not isinstance(data, list) or not data or "output" not in data[0]:
        raise N8NError("Resposta inesperada do n8n.")

    output_raw = data[0]["output"]
    try:
        parsed = json.loads(output_raw)
    except Exception as e:
        raise N8NError("Campo 'output' não pôde ser convertido em JSON.") from e

    carousel_json = parsed.get("carousel")
    if not carousel_json:
        raise N8NError("JSON final não contém 'carousel'.")

    return carousel_json
