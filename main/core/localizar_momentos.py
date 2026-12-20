"""
Localização de momentos-chave em um vídeo específico a partir de uma planilha de n-gramas (.xlsx / .csv),
construção de histograma de densidade temporal e exportação dos timestamps encontrados para Excel.
"""

from collections import Counter
from datetime import datetime
import io
import math
from pathlib import Path
import re
from typing import Any, Optional, Union

import pandas as pd

from core.extracao_ngramas import (
    CACHE_LEGENDAS_DIR,
    RESULTADOS_EXCEL_DIR,
    _carregar_stopwords_pt,
    extrair_video_id,
    obter_transcricao_com_origem,
)

_REGEX_COLCHETES = re.compile(r"\[.*?\]")
_REGEX_PALAVRAS = re.compile(r"\b[a-záàâãéèêíïóôõöúçñ]+\b")


def formatar_tempo(segundos: float) -> str:
    """Converte segundos em 'MM:SS' (ou 'HH:MM:SS' se >= 1 hora)."""
    total = max(0, int(segundos))
    horas, resto = divmod(total, 3600)
    minutos, segs = divmod(resto, 60)
    if horas > 0:
        return f"{horas:02d}:{minutos:02d}:{segs:02d}"
    return f"{minutos:02d}:{segs:02d}"


def _tokenizar_texto(texto: str) -> list[str]:
    limpo = _REGEX_COLCHETES.sub(" ", texto.lower())
    return _REGEX_PALAVRAS.findall(limpo)


def carregar_tabela_ngramas(
    fonte: Union[Path, str, bytes],
    nome_arquivo: str = "",
) -> pd.DataFrame:
    """
    Lê uma planilha `.xlsx`, `.xls` ou `.csv` de n-gramas e normaliza para
    as colunas `['conjunto_palavras', 'frequencia']` ordenadas por frequência decrescente.
    """
    if isinstance(fonte, (str, Path)):
        caminho = Path(fonte)
        if not caminho.is_file():
            raise FileNotFoundError(f"Arquivo não encontrado: {caminho}")
        ext = caminho.suffix.lower()
        df = pd.read_csv(caminho) if ext == ".csv" else pd.read_excel(caminho)
    else:
        ext = Path(nome_arquivo).suffix.lower() if nome_arquivo else ".xlsx"
        buf = io.BytesIO(fonte)
        df = pd.read_csv(buf) if ext == ".csv" else pd.read_excel(buf)

    if df.empty or len(df.columns) == 0:
        raise ValueError("A planilha informada está vazia.")

    col_termo = None
    col_freq = None
    for col in df.columns:
        c_low = str(col).strip().lower()
        if col_termo is None and c_low in {"conjunto_palavras", "trigrama", "palavra", "termo", "ngrama", "n_grama"}:
            col_termo = col
        elif col_freq is None and c_low in {"frequencia", "frequência", "quantidade", "qtd", "count", "freq"}:
            col_freq = col

    if col_termo is None:
        col_termo = df.columns[0]
    if col_freq is None and len(df.columns) >= 2:
        col_freq = df.columns[1]

    out = pd.DataFrame()
    out["conjunto_palavras"] = df[col_termo].astype(str).str.strip().str.lower()
    if col_freq is not None:
        out["frequencia"] = pd.to_numeric(df[col_freq], errors="coerce").fillna(1).astype(int)
    else:
        out["frequencia"] = 1

    out = out[out["conjunto_palavras"].str.len() > 0]
    out = out.drop_duplicates(subset=["conjunto_palavras"], keep="first")
    out = out.sort_values(by="frequencia", ascending=False).reset_index(drop=True)
    return out


def detectar_se_tabela_tem_stopwords(df_ngramas: pd.DataFrame, amostra: int = 30) -> bool:
    """Heurística para detectar se a planilha foi gerada mantendo stopwords."""
    if df_ngramas.empty:
        return False
    sw = _carregar_stopwords_pt()
    termos = df_ngramas["conjunto_palavras"].head(amostra).tolist()
    com_sw = sum(1 for t in termos if any(p in sw for p in _tokenizar_texto(t)))
    return com_sw >= max(1, int(len(termos) * 0.25))


def construir_histograma(
    ocorrencias: list[dict[str, Any]],
    duracao_s: float,
    intervalo_min: Optional[int] = None,
) -> dict[str, Any]:
    """
    Agrupa as ocorrências em faixas de tempo uniformes para renderizar o histograma.
    Se `intervalo_min` for `None`, escolhe automaticamente 1, 2 ou 5 minutos conforme a duração.
    """
    duracao_efetiva = max(60.0, float(duracao_s))
    if ocorrencias:
        duracao_efetiva = max(duracao_efetiva, max(float(o["segundos"]) for o in ocorrencias) + 10.0)

    if intervalo_min is None:
        if duracao_efetiva <= 15 * 60:
            intervalo_min = 1
        elif duracao_efetiva <= 45 * 60:
            intervalo_min = 2
        else:
            intervalo_min = 5

    passo_s = max(60.0, float(intervalo_min) * 60.0)
    num_bins = max(1, int(math.ceil(duracao_efetiva / passo_s)))
    # Limita a no máximo 36 barras para manter o histograma limpo e legível
    if num_bins > 36:
        intervalo_min = int(math.ceil((duracao_efetiva / 36.0) / 60.0))
        passo_s = float(intervalo_min) * 60.0
        num_bins = max(1, int(math.ceil(duracao_efetiva / passo_s)))

    bins: list[dict[str, Any]] = []
    for i in range(num_bins):
        ini = i * passo_s
        fim = min(duracao_efetiva, (i + 1) * passo_s)
        bins.append(
            {
                "indice": i,
                "inicio_s": ini,
                "fim_s": fim,
                "rotulo": formatar_tempo(ini),
                "faixa_label": f"{formatar_tempo(ini)} - {formatar_tempo(fim)}",
                "contagem": 0,
                "termos_counter": Counter(),
            }
        )

    for oc in ocorrencias:
        seg = float(oc["segundos"])
        b_idx = min(num_bins - 1, max(0, int(seg // passo_s)))
        bins[b_idx]["contagem"] += 1
        bins[b_idx]["termos_counter"][oc["ngrama"]] += 1

    pico_bin = None
    for b in bins:
        top_t = [f"{t} ({c}x)" for t, c in b["termos_counter"].most_common(3)]
        b["top_termos"] = top_t
        del b["termos_counter"]
        if pico_bin is None or b["contagem"] > pico_bin["contagem"]:
            pico_bin = b

    return {
        "intervalo_min": intervalo_min,
        "duracao_s": duracao_efetiva,
        "bins": bins,
        "pico": pico_bin if (pico_bin and pico_bin["contagem"] > 0) else None,
    }


def localizar_momentos_em_transcricao(
    transcricao: list[dict[str, Any]],
    df_ngramas: pd.DataFrame,
    video_id: str,
    *,
    top_k: int = 15,
    tolerancia_segundos: float = 30.0,
    considerar_stopwords: bool = False,
    intervalo_histograma_min: Optional[int] = None,
) -> dict[str, Any]:
    """
    Percorre a transcrição buscando os `top_k` n-gramas da planilha, gera o histograma
    com TODAS as ocorrências (para refletir a densidade real) e aplica tolerância temporal
    na tabela de momentos para evitar cortes duplicados colados.
    """
    if df_ngramas.empty or not transcricao:
        dur = 0.0
        if transcricao:
            ult = transcricao[-1]
            dur = float(ult.get("start", 0.0)) + float(ult.get("duration", 5.0))
        return {
            "video_id": video_id,
            "duracao_s": dur,
            "ocorrencias_brutas": [],
            "momentos": [],
            "ngramas_distintos_encontrados": 0,
            "top_k_usado": min(top_k, len(df_ngramas)),
            "histograma": construir_histograma([], dur, intervalo_min=intervalo_histograma_min),
        }

    top_df = df_ngramas.head(max(1, int(top_k)))
    sw = _carregar_stopwords_pt() if not considerar_stopwords else None

    # Normaliza cada termo alvo com a mesma tokenização aplicada à transcrição
    alvos_por_tamanho: dict[int, dict[str, int]] = {}
    for _, row in top_df.iterrows():
        toks = _tokenizar_texto(str(row["conjunto_palavras"]))
        if sw is not None:
            toks = [p for p in toks if p not in sw and len(p) >= 2]
        if not toks:
            continue
        chave = " ".join(toks)
        n = len(toks)
        alvos_por_tamanho.setdefault(n, {})
        freq = int(row["frequencia"])
        alvos_por_tamanho[n][chave] = max(freq, alvos_por_tamanho[n].get(chave, 0))

    # Mapeia cada token da transcrição ao seu timestamp e índice do trecho original
    palavras_com_meta: list[tuple[str, float, int]] = []
    for idx_trecho, trecho in enumerate(transcricao):
        inicio = float(trecho.get("start", 0.0))
        toks = _tokenizar_texto(str(trecho.get("text", "")))
        if sw is not None:
            toks = [p for p in toks if p not in sw and len(p) >= 2]
        for tok in toks:
            palavras_com_meta.append((tok, inicio, idx_trecho))

    def _trecho_contexto(idx_trecho: int) -> str:
        ini_i = max(0, idx_trecho - 1)
        fim_i = min(len(transcricao), idx_trecho + 2)
        txt = " ".join(str(transcricao[j].get("text", "")).strip() for j in range(ini_i, fim_i))
        txt = re.sub(r"\s+", " ", txt).strip()
        return txt[:180] + ("..." if len(txt) > 180 else "")

    ocorrencias_brutas: list[dict[str, Any]] = []
    total_palavras = len(palavras_com_meta)

    for n, mapa_alvos in alvos_por_tamanho.items():
        if total_palavras < n:
            continue
        for i in range(total_palavras - n + 1):
            candidato = " ".join(palavras_com_meta[i + k][0] for k in range(n))
            if candidato in mapa_alvos:
                tempo_s = palavras_com_meta[i][1]
                idx_trecho = palavras_com_meta[i][2]
                ocorrencias_brutas.append(
                    {
                        "segundos": round(tempo_s, 2),
                        "minutagem": formatar_tempo(tempo_s),
                        "ngrama": candidato,
                        "frequencia_tabela": mapa_alvos[candidato],
                        "trecho": _trecho_contexto(idx_trecho),
                        "link_youtube": f"https://www.youtube.com/watch?v={video_id}&t={int(tempo_s)}s",
                    }
                )

    ocorrencias_brutas.sort(key=lambda item: (item["segundos"], -item["frequencia_tabela"]))

    # Aplica supressão temporal na tabela de momentos (evita linhas repetidas no mesmo trecho)
    momentos_filtrados: list[dict[str, Any]] = []
    ultimo_t: Optional[float] = None
    tol = max(0.0, float(tolerancia_segundos))
    for oc in ocorrencias_brutas:
        if ultimo_t is None or (oc["segundos"] - ultimo_t) >= tol:
            momentos_filtrados.append(oc)
            ultimo_t = oc["segundos"]

    ult = transcricao[-1]
    duracao_s = max(
        float(ult.get("start", 0.0)) + float(ult.get("duration", 5.0)),
        max((o["segundos"] for o in ocorrencias_brutas), default=0.0) + 10.0,
    )

    histograma = construir_histograma(
        ocorrencias_brutas,
        duracao_s=duracao_s,
        intervalo_min=intervalo_histograma_min,
    )
    distintos = len({o["ngrama"] for o in ocorrencias_brutas})

    return {
        "video_id": video_id,
        "duracao_s": duracao_s,
        "ocorrencias_brutas": ocorrencias_brutas,
        "momentos": momentos_filtrados,
        "ngramas_distintos_encontrados": distintos,
        "top_k_usado": len(top_df),
        "histograma": histograma,
    }


def localizar_momentos_video(
    link_ou_id: str,
    df_ngramas: pd.DataFrame,
    *,
    top_k: int = 15,
    tolerancia_segundos: float = 30.0,
    considerar_stopwords: bool = False,
    intervalo_histograma_min: Optional[int] = None,
    cache_dir: Optional[Union[Path, str]] = CACHE_LEGENDAS_DIR,
) -> dict[str, Any]:
    """Busca a transcrição (cache local primeiro) e localiza os momentos dos n-gramas da planilha."""
    video_id = extrair_video_id(link_ou_id)
    transcricao, veio_do_cache = obter_transcricao_com_origem(
        video_id, cache_dir=cache_dir, usar_cache=True, somente_cache=False
    )
    res = localizar_momentos_em_transcricao(
        transcricao=transcricao,
        df_ngramas=df_ngramas,
        video_id=video_id,
        top_k=top_k,
        tolerancia_segundos=tolerancia_segundos,
        considerar_stopwords=considerar_stopwords,
        intervalo_histograma_min=intervalo_histograma_min,
    )
    res["veio_do_cache"] = veio_do_cache
    res["tem_transcricao"] = bool(transcricao)
    return res


def exportar_momentos_excel(
    momentos: list[dict[str, Any]],
    video_id: str,
    diretorio_saida: Path = RESULTADOS_EXCEL_DIR,
) -> Path:
    """Exporta os momentos encontrados para uma planilha `.xlsx`."""
    diretorio_saida.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    caminho = diretorio_saida / f"momentos_{video_id}_{ts}.xlsx"
    df = pd.DataFrame(
        [
            {
                "minutagem": m["minutagem"],
                "segundos": m["segundos"],
                "ngrama_encontrado": m["ngrama"],
                "frequencia_tabela": m["frequencia_tabela"],
                "trecho": m["trecho"],
                "link_youtube": m["link_youtube"],
            }
            for m in momentos
        ]
    )
    df.to_excel(caminho, index=False)
    return caminho
