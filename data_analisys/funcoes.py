"""
Módulo consolidado de análise de dados do YouTube (`data_analisys/funcoes.py`):
1. Busca dos vídeos mais populares por termo (`buscar_videos_populares`).
2. Extração de legendas com cache local, pausa anti-bloqueio (5-10s) e ranking de N-gramas
   (`get_transcript`, `extrair_ngrams_video`, `extrair_ngrams_videos`).
3. Localização de momentos-chave (timestamps) de N-gramas em um vídeo específico
   (`localizar_momentos_ngrams`, `localizar_top_trigramas`).
"""

from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
import random
import re
import time
from typing import Any, Optional, Union
from urllib.parse import parse_qs, quote_plus, urlparse
from urllib.request import Request, urlopen

import nltk
from nltk.corpus import stopwords
from nltk.util import ngrams
import pandas as pd
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import NoTranscriptFound, TranscriptsDisabled

# =============================================================================
# CONSTANTES GERAIS
# =============================================================================
CACHE_LEGENDAS_DIR = Path(__file__).resolve().parent / "legendas_cache"

_FILTRO_MAIS_POPULARES = "CAMSAhAB"  # Tipo: Vídeo + Ordenar por: Visualizações
_PAUSA_MIN_SEGUNDOS = 5.0
_PAUSA_MAX_SEGUNDOS = 10.0
_URL_WATCH_TEMPLATE = "https://www.youtube.com/watch?v={video_id}"
_COLUNAS_NGRAMS = ["conjunto_palavras", "frequencia"]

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
_REGEX_COLCHETES = re.compile(r"\[.*?\]")
_REGEX_PALAVRAS = re.compile(r"\b[a-záàâãéèêíïóôõöúçñ]+\b")
_CHAVES_IGNORADAS = {"adSlotRenderer", "promotedVideoRenderer", "shelfRenderer"}
_HOSTS_YOUTUBE = {"youtube.com", "music.youtube.com", "youtube-nocookie.com"}
_PREFIXOS_CAMINHO_VIDEO = {"shorts", "live", "embed", "v"}


class BloqueioIPYouTubeError(RuntimeError):
    """Indica que o YouTube bloqueou temporariamente as requisições deste IP."""


def _validar_inteiro_positivo(valor: Any, nome: str) -> None:
    if not isinstance(valor, int) or isinstance(valor, bool) or valor < 1:
        raise ValueError(f"{nome} deve ser um inteiro maior ou igual a 1.")


def _pausar_entre_requisicoes() -> None:
    time.sleep(random.uniform(_PAUSA_MIN_SEGUNDOS, _PAUSA_MAX_SEGUNDOS))


# =============================================================================
# 1. BUSCA DE VÍDEOS POPULARES NO YOUTUBE
# =============================================================================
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


def _buscar_pagina_continuacao(
    api_key: str,
    contexto: dict[str, Any],
    token: str,
    timeout: int = 15,
) -> dict[str, Any]:
    url = f"https://www.youtube.com/youtubei/v1/search?key={api_key}"
    resposta_texto = _requisitar_texto(
        url,
        payload_json={"context": contexto, "continuation": token},
        timeout=timeout,
    )
    return json.loads(resposta_texto)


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
        dados_continuacao = _buscar_pagina_continuacao(
            api_key=api_key,
            contexto=contexto,
            token=token,
            timeout=timeout,
        )
        token = _coletar_ids_e_continuacao(
            dados_continuacao,
            ids_coletados,
            ids_vistos,
            quantidade,
        )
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
    """
    Pesquisa um termo no YouTube ordenado por popularidade (visualizações) via web scraping
    e retorna um array (list[str]) contendo os links dos vídeos encontrados.
    """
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


# =============================================================================
# 2. LEGENDAS (COM CACHE) E EXTRAÇÃO DE N-GRAMAS
# =============================================================================
def _eh_erro_bloqueio_ip(erro: Exception) -> bool:
    nome = type(erro).__name__
    msg = str(erro).lower()
    return nome in {"RequestBlocked", "IpBlocked"} or "blocking requests from your ip" in msg


def _obter_caminho_cache(
    video_id: str,
    cache_dir: Optional[Union[Path, str]],
    usar_cache: bool,
) -> Optional[Path]:
    if not usar_cache or not cache_dir:
        return None
    return Path(cache_dir) / f"{video_id}.json"


def _ler_cache(arquivo_cache: Optional[Path]) -> Optional[list[dict]]:
    if arquivo_cache is None or not arquivo_cache.is_file():
        return None
    try:
        with arquivo_cache.open("r", encoding="utf-8") as f:
            dados = json.load(f)
        return dados if isinstance(dados, list) else None
    except (OSError, json.JSONDecodeError):
        return None


def _salvar_cache(arquivo_cache: Optional[Path], dados: list[dict]) -> None:
    if arquivo_cache is None or not dados:
        return
    arquivo_cache.parent.mkdir(parents=True, exist_ok=True)
    with arquivo_cache.open("w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False)


def _obter_transcricao_com_origem(
    video_id: str,
    cache_dir: Optional[Union[Path, str]] = CACHE_LEGENDAS_DIR,
    usar_cache: bool = True,
    somente_cache: bool = False,
) -> tuple[list[dict], bool]:
    arquivo_cache = _obter_caminho_cache(video_id, cache_dir, usar_cache)
    dados_cache = _ler_cache(arquivo_cache)
    if dados_cache is not None:
        return dados_cache, True

    if somente_cache:
        return [], False

    try:
        transcript = YouTubeTranscriptApi().fetch(video_id, languages=["pt", "pt-BR"])
        dados = (
            transcript.to_raw_data() if hasattr(transcript, "to_raw_data") else list(transcript)
        )
    except (TranscriptsDisabled, NoTranscriptFound):
        print(f"[Aviso] Sem legenda em português para o vídeo: {video_id}")
        return [], False
    except Exception as e:
        if _eh_erro_bloqueio_ip(e):
            raise BloqueioIPYouTubeError(
                f"YouTube bloqueou requisições de legenda para este IP ao consultar {video_id}."
            ) from e
        print(f"[Erro] Falha ao buscar {video_id}: {e}")
        return [], False

    _salvar_cache(arquivo_cache, dados)
    return dados, False


@lru_cache(maxsize=1)
def _carregar_stopwords_pt() -> frozenset[str]:
    try:
        palavras = stopwords.words("portuguese")
    except LookupError:
        try:
            nltk.download("stopwords", quiet=True)
            palavras = stopwords.words("portuguese")
        except Exception:
            palavras = [
                "a", "o", "e", "de", "da", "do", "em", "um", "uma", "que",
                "para", "com", "não", "na", "no", "os", "as", "por", "se", "é",
            ]
    return frozenset(palavras)


def obter_stopwords() -> set[str]:
    """Retorna o conjunto de stopwords em português."""
    return set(_carregar_stopwords_pt())


def extrair_video_id(link_ou_id: str) -> str:
    """Extrai o ID de um vídeo do YouTube a partir do link completo ou retorna o próprio ID."""
    if not isinstance(link_ou_id, str) or not link_ou_id.strip():
        raise ValueError("O link ou ID do vídeo não pode estar vazio.")

    texto = link_ou_id.strip()
    if _REGEX_VIDEO_ID.match(texto):
        return texto

    url_com_esquema = texto if "://" in texto else f"https://{texto}"
    parsed = urlparse(url_com_esquema)
    host = parsed.netloc.lower().removeprefix("www.").removeprefix("m.")

    if host == "youtu.be":
        video_id = parsed.path.lstrip("/").split("/")[0]
        if video_id:
            return video_id

    if host in _HOSTS_YOUTUBE:
        v_param = parse_qs(parsed.query).get("v")
        if v_param and v_param[0]:
            return v_param[0]

        partes = [p for p in parsed.path.split("/") if p]
        if len(partes) >= 2 and partes[0] in _PREFIXOS_CAMINHO_VIDEO:
            return partes[1]

    raise ValueError(f"Não foi possível extrair o ID do vídeo a partir de: {link_ou_id}")


def get_transcript(
    video_id: str,
    cache_dir: Optional[Union[Path, str]] = CACHE_LEGENDAS_DIR,
    usar_cache: bool = True,
) -> list[dict]:
    """
    Obtém a transcrição bruta do vídeo em português (com cache local em `<video_id>.json`).
    Aceita tanto o ID quanto a URL completa do vídeo.
    """
    vid = extrair_video_id(video_id)
    dados, _ = _obter_transcricao_com_origem(
        vid,
        cache_dir=cache_dir,
        usar_cache=usar_cache,
    )
    return dados


def tokenizar_transcricao(transcricao: list[dict]) -> list[str]:
    """Limpa a transcrição (minúsculas, sem anotações entre colchetes) e retorna os tokens."""
    texto_video = " ".join(trecho["text"].lower() for trecho in transcricao)
    texto_limpo = _REGEX_COLCHETES.sub(" ", texto_video)
    return _REGEX_PALAVRAS.findall(texto_limpo)


def _gerar_ngrams_de_transcricao(
    transcricao: list[dict],
    tamanho_conjunto: int,
    considerar_stopwords: bool,
    stopwords_set: Optional[Union[set[str], frozenset[str]]] = None,
) -> list[str]:
    if not transcricao:
        return []

    tokens = tokenizar_transcricao(transcricao)
    if not considerar_stopwords:
        sw = stopwords_set if stopwords_set is not None else _carregar_stopwords_pt()
        tokens = [p for p in tokens if p not in sw and len(p) >= 2]

    if len(tokens) < tamanho_conjunto:
        return []

    if tamanho_conjunto == 1:
        return tokens
    return [" ".join(grama) for grama in ngrams(tokens, tamanho_conjunto)]


def extrair_ngrams_transcricao(
    transcricao: list[dict],
    tamanho_conjunto: int = 3,
    considerar_stopwords: bool = True,
    stopwords_set: Optional[set[str]] = None,
    top_n: int = 500,
) -> pd.DataFrame:
    """Retorna DataFrame com os `top_n` n-gramas mais frequentes de uma transcrição."""
    _validar_inteiro_positivo(tamanho_conjunto, "tamanho_conjunto")
    _validar_inteiro_positivo(top_n, "top_n")

    conjuntos = _gerar_ngrams_de_transcricao(
        transcricao=transcricao,
        tamanho_conjunto=tamanho_conjunto,
        considerar_stopwords=considerar_stopwords,
        stopwords_set=stopwords_set,
    )
    if not conjuntos:
        return pd.DataFrame(columns=_COLUNAS_NGRAMS)

    ranking = Counter(conjuntos).most_common(top_n)
    return pd.DataFrame(ranking, columns=_COLUNAS_NGRAMS)


def extrair_ngrams_video(
    link_video: str,
    tamanho_conjunto: int = 3,
    considerar_stopwords: bool = True,
    top_n: int = 500,
    cache_dir: Optional[Union[Path, str]] = CACHE_LEGENDAS_DIR,
    usar_cache: bool = True,
) -> pd.DataFrame:
    """Retorna os `top_n` n-gramas mais frequentes de um único vídeo do YouTube."""
    _validar_inteiro_positivo(tamanho_conjunto, "tamanho_conjunto")
    _validar_inteiro_positivo(top_n, "top_n")

    transcricao = get_transcript(link_video, cache_dir=cache_dir, usar_cache=usar_cache)
    return extrair_ngrams_transcricao(
        transcricao=transcricao,
        tamanho_conjunto=tamanho_conjunto,
        considerar_stopwords=considerar_stopwords,
        top_n=top_n,
    )


def extrair_ngrams_videos(
    links_videos: list[str],
    tamanho_conjunto: int = 3,
    considerar_stopwords: bool = True,
    top_n: int = 500,
    cache_dir: Optional[Union[Path, str]] = CACHE_LEGENDAS_DIR,
    usar_cache: bool = True,
) -> pd.DataFrame:
    """
    Soma as frequências de n-gramas de uma lista de links/IDs do YouTube e retorna
    o ranking dos `top_n` (padrão: 500) mais frequentes.
    Sempre verifica o cache local de todos os vídeos; em caso de bloqueio de IP,
    não faz mais consultas ao YouTube e continua aproveitando o cache local restante.
    """
    _validar_inteiro_positivo(tamanho_conjunto, "tamanho_conjunto")
    _validar_inteiro_positivo(top_n, "top_n")

    if not links_videos:
        return pd.DataFrame(columns=_COLUNAS_NGRAMS)

    stopwords_set = _carregar_stopwords_pt() if not considerar_stopwords else None
    contador_total: Counter[str] = Counter()
    youtube_bloqueado = False
    ja_consultou_youtube = False

    for indice, link_video in enumerate(links_videos):
        video_id = extrair_video_id(link_video)

        transcricao, veio_do_cache = _obter_transcricao_com_origem(
            video_id,
            cache_dir=cache_dir,
            usar_cache=usar_cache,
            somente_cache=True,
        )

        if not veio_do_cache:
            if youtube_bloqueado:
                print(
                    f"Pulando vídeo ({indice + 1}/{len(links_videos)}): {video_id} "
                    "[sem cache local; YouTube bloqueado]"
                )
                continue

            if ja_consultou_youtube:
                _pausar_entre_requisicoes()
            ja_consultou_youtube = True

            try:
                transcricao, veio_do_cache = _obter_transcricao_com_origem(
                    video_id,
                    cache_dir=cache_dir,
                    usar_cache=usar_cache,
                    somente_cache=False,
                )
            except BloqueioIPYouTubeError as erro:
                youtube_bloqueado = True
                print(
                    f"[Bloqueio] {erro} Nenhum outro vídeo será consultado no YouTube; "
                    "verificando os restantes apenas no cache local."
                )
                continue

        origem = "cache local" if veio_do_cache else "YouTube"
        print(f"Processando vídeo ({indice + 1}/{len(links_videos)}): {video_id} [{origem}]...")

        conjuntos = _gerar_ngrams_de_transcricao(
            transcricao=transcricao,
            tamanho_conjunto=tamanho_conjunto,
            considerar_stopwords=considerar_stopwords,
            stopwords_set=stopwords_set,
        )
        if conjuntos:
            contador_total.update(conjuntos)

    ranking = contador_total.most_common(top_n)
    return pd.DataFrame(ranking, columns=_COLUNAS_NGRAMS)


def gerar_dataframes_analise(
    transcricoes: list[list[dict]],
    stopwords_set: set[str],
    top_n: int = 500,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Retorna (df_top_palavras_sem_stopwords, df_top_trigramas_com_stopwords)."""
    _validar_inteiro_positivo(top_n, "top_n")

    contador_palavras: Counter[str] = Counter()
    contador_trigramas: Counter[str] = Counter()

    for lista_trechos in transcricoes:
        contador_palavras.update(
            _gerar_ngrams_de_transcricao(
                lista_trechos,
                tamanho_conjunto=1,
                considerar_stopwords=False,
                stopwords_set=stopwords_set,
            )
        )
        contador_trigramas.update(
            _gerar_ngrams_de_transcricao(
                lista_trechos,
                tamanho_conjunto=3,
                considerar_stopwords=True,
            )
        )

    df_palavras = pd.DataFrame(
        contador_palavras.most_common(top_n),
        columns=["palavra", "frequencia"],
    )
    df_trigramas = pd.DataFrame(
        contador_trigramas.most_common(top_n),
        columns=["trigrama", "frequencia"],
    )
    return df_palavras, df_trigramas


def consolidar_dataframes(
    lista_dfs: list[pd.DataFrame],
    coluna_chave: str,
    top_n: int = 500,
) -> pd.DataFrame:
    """Soma as frequências de vários DataFrames e retorna os `top_n` mais frequentes."""
    _validar_inteiro_positivo(top_n, "top_n")

    if not lista_dfs:
        return pd.DataFrame(columns=[coluna_chave, "frequencia"])

    df_empilhado = pd.concat(lista_dfs, ignore_index=True)
    return (
        df_empilhado.groupby(coluna_chave, as_index=False)["frequencia"]
        .sum()
        .sort_values(by="frequencia", ascending=False)
        .head(top_n)
        .reset_index(drop=True)
    )


# =============================================================================
# 3. LOCALIZAÇÃO DE MOMENTOS-CHAVE EM UM VÍDEO
# =============================================================================
def formatar_tempo(segundos_totais: float) -> tuple[int, int, str]:
    """Converte segundos (float) para (minuto, segundo, 'MM:SS')."""
    total_int = int(max(0.0, segundos_totais))
    minutos, segundos = divmod(total_int, 60)
    return minutos, segundos, f"{minutos:02d}:{segundos:02d}"


def localizar_momentos_ngrams(
    transcricao_video: list[dict],
    df_ngrams: pd.DataFrame,
    top_k: int = 20,
    considerar_stopwords: bool = True,
) -> pd.DataFrame:
    """
    Localiza na transcrição de um vídeo todos os momentos (minuto e segundo)
    em que os `top_k` n-gramas da tabela aparecem.
    Aceita colunas 'conjunto_palavras', 'trigrama' ou a primeira coluna de texto do DataFrame.
    """
    _validar_inteiro_positivo(top_k, "top_k")

    if not transcricao_video or df_ngrams.empty:
        return pd.DataFrame(
            columns=["ngram", "minuto", "segundo", "tempo_formatado", "segundos_brutos"]
        )

    if "conjunto_palavras" in df_ngrams.columns:
        col_termo = "conjunto_palavras"
    elif "trigrama" in df_ngrams.columns:
        col_termo = "trigrama"
    else:
        col_termo = df_ngrams.columns[0]

    termos_alvo = [
        " ".join(str(t).lower().split())
        for t in df_ngrams[col_termo].dropna().head(top_k).tolist()
        if str(t).strip()
    ]
    if not termos_alvo:
        return pd.DataFrame(
            columns=["ngram", "minuto", "segundo", "tempo_formatado", "segundos_brutos"]
        )

    tamanhos = sorted({len(t.split()) for t in termos_alvo})
    conjunto_alvos = set(termos_alvo)
    sw = _carregar_stopwords_pt() if not considerar_stopwords else frozenset()

    palavras_com_tempo: list[tuple[str, float]] = []
    for trecho in transcricao_video:
        texto = _REGEX_COLCHETES.sub(" ", str(trecho.get("text", "")).lower())
        tokens = _REGEX_PALAVRAS.findall(texto)
        if not considerar_stopwords:
            tokens = [p for p in tokens if p not in sw and len(p) >= 2]
        start = float(trecho.get("start", 0.0))
        for token in tokens:
            palavras_com_tempo.append((token, start))

    ocorrencias: list[dict[str, Any]] = []
    total_palavras = len(palavras_com_tempo)
    for n in tamanhos:
        if total_palavras < n:
            continue
        for i in range(total_palavras - n + 1):
            candidato = " ".join(palavras_com_tempo[j][0] for j in range(i, i + n))
            if candidato in conjunto_alvos:
                tempo_inicio = palavras_com_tempo[i][1]
                minuto, segundo, timestamp_str = formatar_tempo(tempo_inicio)
                ocorrencias.append(
                    {
                        "ngram": candidato,
                        "minuto": minuto,
                        "segundo": segundo,
                        "tempo_formatado": timestamp_str,
                        "segundos_brutos": round(tempo_inicio, 2),
                    }
                )

    df_res = pd.DataFrame(ocorrencias)
    if not df_res.empty:
        df_res = df_res.sort_values("segundos_brutos").reset_index(drop=True)
    return df_res


def localizar_top_trigramas(
    transcricao_video: list[dict],
    df_trigramas_consolidado: pd.DataFrame,
    top_k: int = 5,
) -> pd.DataFrame:
    """Wrapper compatível para localizar os `top_k` trigramas na transcrição de um vídeo."""
    df = localizar_momentos_ngrams(
        transcricao_video=transcricao_video,
        df_ngrams=df_trigramas_consolidado,
        top_k=top_k,
        considerar_stopwords=True,
    )
    if "ngram" in df.columns:
        df = df.rename(columns={"ngram": "trigrama"})
    return df
