"""
Extração dos Top 500 n-gramas a partir dos vídeos mais populares do YouTube,
com cache local de legendas, pausa interna anti-bloqueio (5–10 s) e exportação em Excel (.xlsx).
"""

from collections import Counter
from datetime import datetime
from functools import lru_cache
import json
from pathlib import Path
import random
import re
import time
from typing import Any, Callable, Optional, Union
import unicodedata
from urllib.parse import parse_qs, urlparse

import nltk
from nltk.corpus import stopwords
from nltk.util import ngrams
import pandas as pd
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import NoTranscriptFound, TranscriptsDisabled

from core.busca_youtube import buscar_videos_populares

MAIN_DIR = Path(__file__).resolve().parent.parent
DADOS_DIR = MAIN_DIR / "dados"
CACHE_LEGENDAS_DIR = DADOS_DIR / "cache_legendas"
RESULTADOS_EXCEL_DIR = DADOS_DIR / "resultados_excel"

_PAUSA_MIN_SEGUNDOS = 5.0
_PAUSA_MAX_SEGUNDOS = 10.0
_COLUNAS_NGRAMS = ["conjunto_palavras", "frequencia"]

_REGEX_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_REGEX_COLCHETES = re.compile(r"\[.*?\]")
_REGEX_PALAVRAS = re.compile(r"\b[a-záàâãéèêíïóôõöúçñ]+\b")
_HOSTS_YOUTUBE = {"youtube.com", "music.youtube.com", "youtube-nocookie.com"}
_PREFIXOS_CAMINHO_VIDEO = {"shorts", "live", "embed", "v"}

ProgressCallback = Optional[Callable[[float, str], None]]


class BloqueioIPYouTubeError(RuntimeError):
    """Indica que o YouTube bloqueou temporariamente as requisições de legenda deste IP."""


def _eh_erro_bloqueio_ip(erro: Exception) -> bool:
    nome = type(erro).__name__
    msg = str(erro).lower()
    return nome in {"RequestBlocked", "IpBlocked"} or "blocking requests from your ip" in msg


def _validar_inteiro_positivo(valor: Any, nome: str) -> None:
    if not isinstance(valor, int) or isinstance(valor, bool) or valor < 1:
        raise ValueError(f"{nome} deve ser um inteiro maior ou igual a 1.")


def _pausar_entre_requisicoes() -> None:
    time.sleep(random.uniform(_PAUSA_MIN_SEGUNDOS, _PAUSA_MAX_SEGUNDOS))


def _reportar(cb: ProgressCallback, pct: float, msg: str) -> None:
    if cb is not None:
        cb(max(0.0, min(100.0, float(pct))), msg)


def _sanitizar_nome_arquivo(texto: str) -> str:
    norm = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    limpo = re.sub(r"[^a-zA-Z0-9]+", "_", norm.lower()).strip("_")
    return (limpo or "pesquisa")[:45]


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
    return set(_carregar_stopwords_pt())


def _ler_cache(arquivo: Optional[Path]) -> Optional[list[dict[str, Any]]]:
    if arquivo is None or not arquivo.is_file():
        return None
    try:
        with arquivo.open("r", encoding="utf-8") as f:
            dados = json.load(f)
        return dados if isinstance(dados, list) else None
    except (OSError, json.JSONDecodeError):
        return None


def _salvar_cache(arquivo: Optional[Path], dados: list[dict[str, Any]]) -> None:
    if arquivo is None or not dados:
        return
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    with arquivo.open("w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False)


def obter_transcricao_com_origem(
    video_id: str,
    cache_dir: Optional[Union[Path, str]] = CACHE_LEGENDAS_DIR,
    usar_cache: bool = True,
    somente_cache: bool = False,
) -> tuple[list[dict[str, Any]], bool]:
    """
    Busca a transcrição em português (cache local primeiro) e retorna `(dados, veio_do_cache)`.
    Quando `somente_cache=True`, nunca consulta o YouTube (retorna `([], False)` se ausente no cache).
    """
    arquivo_cache = Path(cache_dir) / f"{video_id}.json" if (usar_cache and cache_dir) else None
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
        return [], False
    except Exception as erro:
        if _eh_erro_bloqueio_ip(erro):
            raise BloqueioIPYouTubeError(
                f"YouTube bloqueou temporariamente requisições de legenda para este IP ({video_id})."
            ) from erro
        return [], False

    _salvar_cache(arquivo_cache, dados)
    return dados, False


def tokenizar_transcricao(transcricao: list[dict[str, Any]]) -> list[str]:
    texto_video = " ".join(str(trecho.get("text", "")).lower() for trecho in transcricao)
    texto_limpo = _REGEX_COLCHETES.sub(" ", texto_video)
    return _REGEX_PALAVRAS.findall(texto_limpo)


def _gerar_ngrams_de_transcricao(
    transcricao: list[dict[str, Any]],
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


def extrair_ngrams_videos(
    links_videos: list[str],
    *,
    tamanho_conjunto: int = 3,
    considerar_stopwords: bool = False,
    top_n: int = 500,
    cache_dir: Optional[Union[Path, str]] = CACHE_LEGENDAS_DIR,
    usar_cache: bool = True,
    on_progress: ProgressCallback = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    Soma os n-gramas de todos os vídeos informados e retorna `(df_top_n, resumo)`.
    Interrompe imediatamente em caso de bloqueio de IP, preservando tudo já coletado.
    """
    _validar_inteiro_positivo(tamanho_conjunto, "tamanho_conjunto")
    _validar_inteiro_positivo(top_n, "top_n")

    resumo: dict[str, Any] = {
        "total_links": len(links_videos),
        "videos_processados": 0,
        "videos_com_legenda": 0,
        "lidos_do_cache": 0,
        "pulados_por_bloqueio": 0,
        "bloqueado_ip": False,
        "aviso": "",
    }
    if not links_videos:
        return pd.DataFrame(columns=_COLUNAS_NGRAMS), resumo

    sw = _carregar_stopwords_pt() if not considerar_stopwords else None
    contador: Counter[str] = Counter()
    total = len(links_videos)
    youtube_bloqueado = False
    ja_consultou_youtube = False

    for idx, link in enumerate(links_videos):
        vid = extrair_video_id(link)
        pct_atual = 15.0 + (idx / total) * 80.0

        # 1. Verifica sempre o cache local primeiro (mesmo se o IP estiver bloqueado)
        transcricao, veio_do_cache = obter_transcricao_com_origem(
            vid, cache_dir=cache_dir, usar_cache=usar_cache, somente_cache=True
        )

        if not veio_do_cache:
            if youtube_bloqueado:
                resumo["pulados_por_bloqueio"] += 1
                _reportar(
                    on_progress,
                    pct_atual,
                    f"Vídeo {idx + 1}/{total}: {vid} [sem cache; consulta ao YouTube pulada por bloqueio]",
                )
                continue

            if ja_consultou_youtube:
                _pausar_entre_requisicoes()
            ja_consultou_youtube = True

            try:
                transcricao, veio_do_cache = obter_transcricao_com_origem(
                    vid, cache_dir=cache_dir, usar_cache=usar_cache, somente_cache=False
                )
            except BloqueioIPYouTubeError as erro:
                youtube_bloqueado = True
                resumo["bloqueado_ip"] = True
                resumo["aviso"] = str(erro)
                resumo["pulados_por_bloqueio"] += 1
                _reportar(
                    on_progress,
                    pct_atual,
                    f"Bloqueio do YouTube no vídeo {idx + 1}/{total}. Restantes serão verificados apenas no cache local...",
                )
                continue

        resumo["videos_processados"] += 1
        if veio_do_cache:
            resumo["lidos_do_cache"] += 1

        origem = "cache local" if veio_do_cache else "YouTube"
        _reportar(
            on_progress,
            pct_atual,
            f"Processando vídeo {idx + 1}/{total}: {vid} [{origem}]",
        )

        if transcricao:
            resumo["videos_com_legenda"] += 1
            conjuntos = _gerar_ngrams_de_transcricao(
                transcricao, tamanho_conjunto, considerar_stopwords, sw
            )
            if conjuntos:
                contador.update(conjuntos)

    df = pd.DataFrame(contador.most_common(top_n), columns=_COLUNAS_NGRAMS)
    return df, resumo


def gerar_excel_ngramas_por_termo(
    termo: str,
    *,
    tamanho_conjunto: int = 3,
    considerar_stopwords: bool = False,
    quantidade_videos: int = 20,
    top_n: int = 500,
    diretorio_saida: Path = RESULTADOS_EXCEL_DIR,
    cache_dir: Optional[Union[Path, str]] = CACHE_LEGENDAS_DIR,
    on_progress: ProgressCallback = None,
) -> dict[str, Any]:
    """
    Fluxo completo:
    1. Pesquisa o termo no YouTube e pega os `quantidade_videos` vídeos mais populares.
    2. Coleta legendas (com cache local e pausa anti-bloqueio) e calcula os Top 500 n-gramas.
    3. Exporta a planilha Excel `.xlsx` pronta para download/uso.
    """
    termo_limpo = termo.strip() if isinstance(termo, str) else ""
    if not termo_limpo:
        raise ValueError("Digite um termo de pesquisa válido.")
    _validar_inteiro_positivo(tamanho_conjunto, "tamanho_conjunto")
    _validar_inteiro_positivo(quantidade_videos, "quantidade_videos")
    _validar_inteiro_positivo(top_n, "top_n")

    _reportar(on_progress, 5.0, f"Buscando os {quantidade_videos} vídeos mais populares para '{termo_limpo}'...")
    links = buscar_videos_populares(termo_limpo, quantidade=quantidade_videos)

    if not links:
        raise RuntimeError(f"Nenhum vídeo encontrado no YouTube para '{termo_limpo}'.")

    _reportar(on_progress, 15.0, f"{len(links)} vídeos encontrados. Coletando legendas...")
    df, resumo = extrair_ngrams_videos(
        links,
        tamanho_conjunto=tamanho_conjunto,
        considerar_stopwords=considerar_stopwords,
        top_n=top_n,
        cache_dir=cache_dir,
        on_progress=on_progress,
    )

    caminho_excel: Optional[Path] = None
    if not df.empty:
        diretorio_saida.mkdir(parents=True, exist_ok=True)
        slug = _sanitizar_nome_arquivo(termo_limpo)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        caminho_excel = diretorio_saida / f"{slug}_top{top_n}_{tamanho_conjunto}gramas_{timestamp}.xlsx"
        df.to_excel(caminho_excel, index=False)

    _reportar(on_progress, 100.0, "Concluído!" if caminho_excel else "Finalizado sem n-gramas para exportar.")
    return {
        "termo": termo_limpo,
        "links": links,
        "dataframe": df,
        "caminho_excel": caminho_excel,
        "resumo": resumo,
    }
