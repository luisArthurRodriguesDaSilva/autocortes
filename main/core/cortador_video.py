"""
YouTube Video Downloader & Cutter:
- Parseia tempos flexíveis ('MM:SS', 'HH:MM:SS' ou segundos).
- Faz download completo do vídeo na qualidade escolhida (360p, 480p, 720p, 1080p)
  priorizando H.264 (avc1) e reaproveitando cache local em `videos_temp/`.
- Corta ultrarrápido em 16:9 via stream copy (sem re-encode, < 1s) e em 9:16 via
  MoviePy otimizado (multithread, preset ultrafast e sem upscale desnecessário).
"""

from datetime import datetime
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any, Callable, Optional, Union
import unicodedata

from core.extracao_ngramas import DADOS_DIR, extrair_video_id
from core.localizar_momentos import formatar_tempo

VIDEOS_TEMP_DIR = DADOS_DIR / "videos_temp"
CORTES_DIR = DADOS_DIR / "cortes"

QUALIDADES_VIDEO: dict[str, str] = {
    "360p": "360p — Muito rápido (menor arquivo)",
    "480p": "480p — Rápido",
    "720p": "720p HD — Equilibrado (recomendado)",
    "1080p": "1080p Full HD — Máxima qualidade",
}
_ALTURAS_QUALIDADE: dict[str, int] = {
    "360p": 360,
    "480p": 480,
    "720p": 720,
    "1080p": 1080,
}

ProgressCallback = Optional[Callable[[float, str], None]]


def _reportar(cb: ProgressCallback, pct: float, msg: str) -> None:
    if cb is not None:
        cb(max(0.0, min(100.0, float(pct))), msg)


def _sanitizar_nome(texto: str) -> str:
    norm = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    limpo = re.sub(r"[^a-zA-Z0-9_-]+", "_", norm.strip()).strip("_")
    return (limpo or "corte")[:48]


def _normalizar_qualidade(qualidade: str) -> str:
    chave = str(qualidade or "720p").strip().lower()
    if chave in _ALTURAS_QUALIDADE:
        return chave
    if chave == "alta":
        return "1080p"
    if chave == "rapida":
        return "360p"
    return "720p"


def resolver_ffmpeg() -> Optional[str]:
    """Localiza ffmpeg no PATH do sistema ou via imageio_ffmpeg (instalado com MoviePy)."""
    no_path = shutil.which("ffmpeg")
    if no_path:
        return no_path
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        return exe if exe and Path(exe).is_file() else None
    except Exception:
        return None


def parsear_tempo_para_segundos(valor: Union[str, int, float]) -> float:
    """Converte 'MM:SS', 'HH:MM:SS', 'MM:SS.ms' ou número de segundos para `float`."""
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        if valor < 0:
            raise ValueError("O tempo não pode ser negativo.")
        return float(valor)

    texto = str(valor).strip()
    if not texto:
        raise ValueError("Informe um tempo válido (ex.: 14:22 ou 01:18:40).")

    if ":" not in texto:
        try:
            segs = float(texto.replace(",", "."))
        except ValueError as exc:
            raise ValueError(f"Tempo inválido: '{valor}'. Use MM:SS, HH:MM:SS ou segundos.") from exc
        if segs < 0:
            raise ValueError("O tempo não pode ser negativo.")
        return segs

    partes = texto.split(":")
    if len(partes) not in {2, 3}:
        raise ValueError(f"Formato de tempo inválido: '{valor}'. Use MM:SS ou HH:MM:SS.")

    try:
        nums = [float(p.replace(",", ".")) for p in partes]
    except ValueError as exc:
        raise ValueError(f"Tempo inválido: '{valor}'.") from exc

    if any(n < 0 for n in nums):
        raise ValueError("O tempo não pode conter valores negativos.")

    if len(nums) == 2:
        minutos, segundos = nums
        if segundos >= 60:
            raise ValueError(f"Segundos devem ser menores que 60 em '{valor}'.")
        return minutos * 60.0 + segundos

    horas, minutos, segundos = nums
    if minutos >= 60 or segundos >= 60:
        raise ValueError(f"Minutos e segundos devem ser menores que 60 em '{valor}'.")
    return horas * 3600.0 + minutos * 60.0 + segundos


def baixar_video_completo(
    video_id: str,
    *,
    qualidade: str = "720p",
    diretorio_temp: Path = VIDEOS_TEMP_DIR,
    on_progress: ProgressCallback = None,
) -> Path:
    """
    Baixa o vídeo completo do YouTube na qualidade escolhida (360p, 480p, 720p ou 1080p),
    priorizando codec H.264 (avc1) para máxima velocidade e reaproveitando o cache local.
    """
    import yt_dlp

    qualidade_norm = _normalizar_qualidade(qualidade)
    altura = _ALTURAS_QUALIDADE[qualidade_norm]

    diretorio_temp.mkdir(parents=True, exist_ok=True)
    caminho = diretorio_temp / f"{qualidade_norm}_{video_id}.mp4"
    if caminho.is_file() and caminho.stat().st_size > 0:
        _reportar(on_progress, 65.0, f"Vídeo {qualidade_norm} encontrado no cache local!")
        return caminho

    ffmpeg_bin = resolver_ffmpeg()
    if ffmpeg_bin:
        # Prioriza H.264 (avc1) que baixa e decodifica muito mais rápido que AV1
        formato = (
            f"bestvideo[height<={altura}][vcodec^=avc1][ext=mp4]+bestaudio[ext=m4a]/"
            f"best[height<={altura}][ext=mp4]/"
            f"bestvideo[height<={altura}][ext=mp4]+bestaudio[ext=m4a]/"
            f"best[ext=mp4]/best"
        )
    else:
        formato = f"best[height<={altura}][ext=mp4]/best[ext=mp4]/best"

    def _hook(d: dict[str, Any]) -> None:
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            baixado = d.get("downloaded_bytes") or 0
            vel = d.get("speed") or 0
            vel_txt = f" ({vel / (1024 * 1024):.1f} MB/s)" if vel else ""
            if total > 0:
                frac = min(1.0, baixado / total)
                pct_barra = 5.0 + frac * 55.0
                _reportar(
                    on_progress,
                    pct_barra,
                    f"Baixando vídeo completo ({qualidade_norm}): {frac * 100:.0f}%{vel_txt}...",
                )
            else:
                mb = baixado / (1024 * 1024)
                _reportar(
                    on_progress,
                    25.0,
                    f"Baixando vídeo completo ({qualidade_norm}): {mb:.1f} MB{vel_txt}...",
                )
        elif status == "finished":
            _reportar(on_progress, 62.0, f"Finalizando arquivo de vídeo ({qualidade_norm})...")

    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "nocolor": True,
        "outtmpl": str(caminho),
        "format": formato,
        "concurrent_fragment_downloads": 4,
        "progress_hooks": [_hook],
    }
    if ffmpeg_bin:
        ydl_opts["ffmpeg_location"] = str(ffmpeg_bin)
        ydl_opts["merge_output_format"] = "mp4"

    _reportar(on_progress, 5.0, f"Iniciando download do vídeo ({qualidade_norm})...")
    url = f"https://www.youtube.com/watch?v={video_id}"
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])

    if not caminho.is_file() or caminho.stat().st_size == 0:
        raise RuntimeError(f"Download concluído mas arquivo não encontrado em {caminho}.")

    _reportar(on_progress, 65.0, f"Download ({qualidade_norm}) concluído!")
    return caminho


def _cortar_stream_copy(
    ffmpeg_bin: str,
    caminho_entrada: Path,
    arquivo_saida: Path,
    inicio_rel: float,
    duracao: float,
) -> bool:
    """Corte instantâneo sem re-encode (stream copy por keyframe; leva < 1 segundo)."""
    cmd = [
        ffmpeg_bin,
        "-y",
        "-ss",
        f"{inicio_rel:.3f}",
        "-i",
        str(caminho_entrada.resolve()),
        "-t",
        f"{duracao:.3f}",
        "-c",
        "copy",
        "-avoid_negative_ts",
        "make_zero",
        "-movflags",
        "+faststart",
        str(arquivo_saida.resolve()),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return proc.returncode == 0 and arquivo_saida.is_file() and arquivo_saida.stat().st_size > 1000


def _cortar_com_moviepy(
    caminho_entrada: Path,
    arquivo_saida: Path,
    inicio_rel: float,
    duracao: float,
    formato: str,
    diretorio_saida: Path,
) -> Path:
    """Edita e corta via MoviePy com multithreading, preset ultrafast e sem upscale desnecessário."""
    from moviepy import VideoFileClip

    temp_audio = diretorio_saida / f".tmp_audio_{arquivo_saida.stem}.m4a"
    n_threads = max(1, os.cpu_count() or 1)

    with VideoFileClip(str(caminho_entrada.resolve())) as clip:
        dur_clip = float(clip.duration or (inicio_rel + duracao))
        t1 = max(0.0, min(inicio_rel, max(0.0, dur_clip - 0.1)))
        t2 = max(t1 + 0.1, min(inicio_rel + duracao, dur_clip))

        recorte = clip.subclipped(t1, t2)
        editado = recorte
        try:
            if formato == "9:16":
                largura, altura = recorte.size
                largura_alvo = min(largura, int(round(altura * 9 / 16)))
                largura_alvo = max(2, largura_alvo - (largura_alvo % 2))
                altura_alvo = max(2, altura - (altura % 2))
                editado = recorte.cropped(
                    x_center=largura / 2,
                    y_center=altura / 2,
                    width=largura_alvo,
                    height=altura_alvo,
                )
                # Só redimensiona se for maior que 1920p para evitar upscale lento
                if altura_alvo > 1920:
                    editado = editado.resized((1080, 1920))

            tem_audio = editado.audio is not None
            editado.write_videofile(
                str(arquivo_saida.resolve()),
                codec="libx264",
                audio=tem_audio,
                audio_codec="aac" if tem_audio else None,
                preset="ultrafast",
                threads=n_threads,
                temp_audiofile=str(temp_audio),
                remove_temp=True,
                ffmpeg_params=["-movflags", "+faststart"],
                logger=None,
            )
        finally:
            if editado is not recorte:
                editado.close()
            recorte.close()

    return arquivo_saida


def cortar_video_arquivo(
    caminho_entrada: Path,
    inicio_s: float,
    fim_s: float,
    *,
    offset_arquivo: float = 0.0,
    formato: str = "16:9",
    nome_saida: str = "",
    diretorio_saida: Path = CORTES_DIR,
) -> Path:
    """
    Corta um arquivo de vídeo local:
    - Em 16:9: usa stream copy instantâneo (< 1s, sem re-encode), com fallback MoviePy.
    - Em 9:16: usa MoviePy otimizado (multithread + preset ultrafast + sem upscale).
    """
    if fim_s <= inicio_s:
        raise ValueError("O tempo final deve ser maior que o tempo inicial.")

    diretorio_saida.mkdir(parents=True, exist_ok=True)
    inicio_rel = max(0.0, inicio_s - offset_arquivo)
    duracao = max(0.5, fim_s - inicio_s)

    rotulo = _sanitizar_nome(nome_saida) if nome_saida else _sanitizar_nome(caminho_entrada.stem)
    sufixo_fmt = "9x16" if formato == "9:16" else "16x9"
    ts = datetime.now().strftime("%H%M%S")
    arquivo_saida = diretorio_saida / f"{rotulo}_{int(inicio_s)}s_{int(fim_s)}s_{sufixo_fmt}_{ts}.mp4"

    # Em 16:9, stream copy é instantâneo (sem precisar re-encodar frame a frame)
    if formato != "9:16":
        ffmpeg_bin = resolver_ffmpeg()
        if ffmpeg_bin and _cortar_stream_copy(
            ffmpeg_bin, caminho_entrada, arquivo_saida, inicio_rel, duracao
        ):
            return arquivo_saida

    return _cortar_com_moviepy(
        caminho_entrada=caminho_entrada,
        arquivo_saida=arquivo_saida,
        inicio_rel=inicio_rel,
        duracao=duracao,
        formato=formato,
        diretorio_saida=diretorio_saida,
    )


def executar_cortes_youtube(
    url_ou_id: str,
    intervalos: list[dict[str, Any]],
    *,
    qualidade: str = "720p",
    formato: str = "16:9",
    diretorio_saida: Path = CORTES_DIR,
    diretorio_temp: Path = VIDEOS_TEMP_DIR,
    on_progress: ProgressCallback = None,
) -> list[dict[str, Any]]:
    """
    Baixa o vídeo completo uma única vez na qualidade escolhida (ou usa cache local)
    e corta 1 ou mais intervalos rapidamente.
    """
    video_id = extrair_video_id(url_ou_id)
    if not intervalos:
        raise ValueError("Informe pelo menos um intervalo de corte (início e fim).")

    validados: list[tuple[float, float, str]] = []
    for idx, item in enumerate(intervalos, start=1):
        ini = parsear_tempo_para_segundos(item["inicio"])
        fim = parsear_tempo_para_segundos(item["fim"])
        if fim <= ini:
            raise ValueError(
                f"Intervalo #{idx}: o tempo final ({item['fim']}) deve ser maior que o inicial ({item['inicio']})."
            )
        nome = str(item.get("nome") or f"{video_id}_corte{idx}").strip()
        validados.append((ini, fim, nome))

    # 1. Baixa o vídeo completo uma única vez (com cache por qualidade)
    caminho_fonte = baixar_video_completo(
        video_id,
        qualidade=qualidade,
        diretorio_temp=diretorio_temp,
        on_progress=on_progress,
    )

    # 2. Executa os cortes sobre o arquivo baixado
    resultados: list[dict[str, Any]] = []
    total = len(validados)
    metodo_txt = "corte instantâneo" if formato != "9:16" else "MoviePy rápido"

    for idx, (ini, fim, nome) in enumerate(validados):
        pct = 65.0 + (idx / total) * 32.0
        _reportar(
            on_progress,
            pct,
            f"[{idx + 1}/{total}] Cortando {formatar_tempo(ini)} - {formatar_tempo(fim)} ({formato}, {metodo_txt})...",
        )
        arquivo_corte = cortar_video_arquivo(
            caminho_entrada=caminho_fonte,
            inicio_s=ini,
            fim_s=fim,
            offset_arquivo=0.0,
            formato=formato,
            nome_saida=nome,
            diretorio_saida=diretorio_saida,
        )
        resultados.append(
            {
                "video_id": video_id,
                "inicio_s": ini,
                "fim_s": fim,
                "minutagem": f"{formatar_tempo(ini)} - {formatar_tempo(fim)}",
                "duracao_s": round(fim - ini, 1),
                "formato": formato,
                "caminho": arquivo_corte,
                "nome_arquivo": arquivo_corte.name,
            }
        )

    _reportar(on_progress, 100.0, f"Concluído! {len(resultados)} corte(s) salvo(s).")
    return resultados
