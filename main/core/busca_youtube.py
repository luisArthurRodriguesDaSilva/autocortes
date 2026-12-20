"""
Web scraping da busca do YouTube ordenada por popularidade (visualizações).
Retorna uma lista com os links dos vídeos mais populares para o termo pesquisado.
"""

import json
import random
import re
import time
from typing import Any, Optional
from urllib.parse import quote_plus
from urllib.request import Request, urlopen

_FILTRO_MAIS_POPULARES = "CAMSAhAB"
_PAUSA_MIN_SEGUNDOS = 5.0
_PAUSA_MAX_SEGUNDOS = 10.0
_URL_WATCH_TEMPLATE = "https://www.youtube.com/watch?v={video_id}"

_HEADERS_PADRAO = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
    "Cookie": "SOCS=CAI",
}

_CONTEXTO_INNERTUBE_FALLBACK: dict[str, Any] = {
    "client": {
        "clientName": "WEB",
        "clientVersion": "2.20250101.00.00",
        "hl": "pt",
        "gl": "BR",
    }
}

_REGEX_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_REGEX_API_KEY = re.compile(r'"INNERTUBE_API_KEY"\s*:\s*"([^"]+)"')
_CHAVES_IGNORADAS = {"adSlotRenderer", "promotedVideoRenderer", "shelfRenderer"}


def _validar_inteiro_positivo(valor: Any, nome: str) -> None:
    if not isinstance(valor, int) or isinstance(valor, bool) or valor < 1:
        raise ValueError(f"{nome} deve ser um inteiro maior ou igual a 1.")


def _pausar_entre_requisicoes() -> None:
    time.sleep(random.uniform(_PAUSA_MIN_SEGUNDOS, _PAUSA_MAX_SEGUNDOS))


def _obter_aninhado(dados: Any, *chaves: str) -> Any:
    atual = dados
    for chave in chaves:
        if not isinstance(atual, dict):
            return None
        atual = atual.get(chave)
    return atual


def _montar_url_busca(termo: str) -> str:
    return (
        f"https://www.youtube.com/results?"
        f"search_query={quote_plus(termo)}&sp={_FILTRO_MAIS_POPULARES}"
    )


def _formatar_link_video(video_id: str) -> str:
    return _URL_WATCH_TEMPLATE.format(video_id=video_id)


def _requisitar_texto(
    url: str,
    *,
    payload_json: Optional[dict[str, Any]] = None,
    timeout: int = 15,
) -> str:
    headers = dict(_HEADERS_PADRAO)
    data: Optional[bytes] = None
    method = "GET"

    if payload_json is not None:
        data = json.dumps(payload_json).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"

    req = Request(url, data=data, headers=headers, method=method)
    with urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def _extrair_json_apos_marcador(
    texto: str,
    marcadores: tuple[str, ...],
) -> Optional[dict[str, Any]]:
    decoder = json.JSONDecoder()
    for marcador in marcadores:
        pos = texto.find(marcador)
        if pos == -1:
            continue
        inicio_json = texto.find("{", pos + len(marcador))
        if inicio_json == -1:
            continue
        try:
            objeto, _ = decoder.raw_decode(texto, inicio_json)
            if isinstance(objeto, dict):
                return objeto
        except json.JSONDecodeError:
            continue
    return None


def _extrair_video_id_de_no(no: dict[str, Any]) -> tuple[bool, Optional[str]]:
    if "videoRenderer" in no:
        return True, _obter_aninhado(no, "videoRenderer", "videoId")
    if "reelItemRenderer" in no:
        return True, _obter_aninhado(no, "reelItemRenderer", "videoId")
    if "shortsLockupViewModel" in no:
        vid = _obter_aninhado(
            no,
            "shortsLockupViewModel",
            "onTap",
            "innertubeCommand",
            "reelWatchEndpoint",
            "videoId",
        )
        return True, vid
    return False, None


def _coletar_ids_e_continuacao(
    dados: Any,
    ids_coletados: list[str],
    ids_vistos: set[str],
    limite: int,
) -> Optional[str]:
    token_continuacao: Optional[str] = None

    def _percorrer(no: Any) -> None:
        nonlocal token_continuacao
        if len(ids_coletados) >= limite:
            return
        if isinstance(no, list):
            for item in no:
                if len(ids_coletados) >= limite:
                    return
                _percorrer(item)
            return
        if not isinstance(no, dict):
            return

        eh_video, vid = _extrair_video_id_de_no(no)
        if eh_video:
            if isinstance(vid, str) and _REGEX_VIDEO_ID.match(vid) and vid not in ids_vistos:
                ids_vistos.add(vid)
                ids_coletados.append(vid)
            return

        if "continuationItemRenderer" in no:
            token = _obter_aninhado(
                no,
                "continuationItemRenderer",
                "continuationEndpoint",
                "continuationCommand",
                "token",
            )
            if isinstance(token, str) and token:
                token_continuacao = token
            return

        for chave, valor in no.items():
            if chave in _CHAVES_IGNORADAS:
                continue
            if len(ids_coletados) >= limite:
                return
            _percorrer(valor)

    _percorrer(dados)
    return token_continuacao


def _buscar_via_html(
    url_busca: str,
    quantidade: int,
    timeout: int = 15,
    max_paginas: int = 5,
) -> list[str]:
    html = _requisitar_texto(url_busca, timeout=timeout)
    initial_data = _extrair_json_apos_marcador(
        html,
        ("var ytInitialData = ", 'window["ytInitialData"] = ', "ytInitialData = "),
    )
    if not initial_data:
        raise ValueError("Não foi possível localizar ytInitialData na página do YouTube.")

    ids_coletados: list[str] = []
    ids_vistos: set[str] = set()
    token = _coletar_ids_e_continuacao(initial_data, ids_coletados, ids_vistos, quantidade)

    match_key = _REGEX_API_KEY.search(html)
    api_key = match_key.group(1) if match_key else None
    contexto = (
        _extrair_json_apos_marcador(html, ('"INNERTUBE_CONTEXT":',))
        or _CONTEXTO_INNERTUBE_FALLBACK
    )

    paginas = 1
    while len(ids_coletados) < quantidade and token and api_key and paginas < max_paginas:
        _pausar_entre_requisicoes()
        url_cont = f"https://www.youtube.com/youtubei/v1/search?key={api_key}"
        dados_cont = json.loads(
            _requisitar_texto(
                url_cont,
                payload_json={"context": contexto, "continuation": token},
                timeout=timeout,
            )
        )
        token = _coletar_ids_e_continuacao(dados_cont, ids_coletados, ids_vistos, quantidade)
        paginas += 1

    return [_formatar_link_video(vid) for vid in ids_coletados[:quantidade]]


def _buscar_via_ytdlp(url_busca: str, quantidade: int) -> list[str]:
    import yt_dlp

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "playlistend": quantidade + 10,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url_busca, download=False)

    links: list[str] = []
    vistos: set[str] = set()

    for entry in (info or {}).get("entries") or []:
        if not isinstance(entry, dict):
            continue
        vid = entry.get("id")
        url = entry.get("url") or ""
        if isinstance(vid, str) and _REGEX_VIDEO_ID.match(vid):
            link = _formatar_link_video(vid)
        elif "youtube.com/watch?v=" in url or "youtube.com/shorts/" in url:
            link = url
        else:
            continue
        if link not in vistos:
            vistos.add(link)
            links.append(link)
            if len(links) >= quantidade:
                break

    return links


def buscar_videos_populares(termo: str, quantidade: int = 20) -> list[str]:
    """Pesquisa um termo no YouTube ordenado por popularidade e retorna lista de links."""
    if not isinstance(termo, str) or not termo.strip():
        raise ValueError("O termo de pesquisa não pode estar vazio.")
    _validar_inteiro_positivo(quantidade, "quantidade")

    url_busca = _montar_url_busca(termo.strip())
    links: list[str] = []
    erro_html: Optional[Exception] = None

    try:
        links = _buscar_via_html(url_busca, quantidade)
    except Exception as erro:
        erro_html = erro

    if len(links) < quantidade:
        try:
            links_fallback = _buscar_via_ytdlp(url_busca, quantidade)
            if len(links_fallback) > len(links):
                return links_fallback[:quantidade]
        except Exception:
            if erro_html is not None and not links:
                raise RuntimeError(
                    f"Falha ao fazer scraping do YouTube: {erro_html}"
                ) from erro_html

    return links[:quantidade]
