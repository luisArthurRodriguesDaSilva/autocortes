"""
Tela 3 — Cortador de Vídeo do YouTube (inspirada em viddeo cutter model/model.py):
- Recebe a URL do vídeo, tempo de início e tempo de fim (MM:SS ou HH:MM:SS).
- Permite cortar 1 trecho direto ou montar uma fila com vários cortes do mesmo vídeo.
- Escolhe qualidade (1080p vs rápida) e formato (16:9 original vs 9:16 vertical Shorts).
- Exibe progresso em tempo real, player MP4 embutido e botão para baixar os cortes.
"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import queue
from typing import Any

from nicegui import ui

from core.cortador_video import (
    CORTES_DIR,
    QUALIDADES_VIDEO,
    executar_cortes_youtube,
    parsear_tempo_para_segundos,
)


def renderizar_tela_cortador(
    estado: dict[str, Any],
    executor: ThreadPoolExecutor,
    eventos: "queue.Queue[dict[str, Any]]",
) -> None:
    """Renderiza a Tela 3: YouTube Downloader & Cutter com suporte a corte único ou em lote."""
    st = estado["cortador"]

    def _adicionar_a_fila() -> None:
        ini_txt = str(inp_ini.value or "").strip()
        fim_txt = str(inp_fim.value or "").strip()
        nome_txt = str(inp_nome.value or "").strip()
        try:
            ini_s = parsear_tempo_para_segundos(ini_txt)
            fim_s = parsear_tempo_para_segundos(fim_txt)
            if fim_s <= ini_s:
                ui.notify("O tempo final deve ser maior que o tempo inicial.", type="warning")
                return
        except ValueError as erro:
            ui.notify(str(erro), type="warning")
            return

        st["url_video"] = str(inp_url.value or "").strip()
        st["inicio"] = ini_txt
        st["fim"] = fim_txt
        st["nome_corte"] = ""
        st["lista_cortes"].append(
            {
                "inicio": ini_txt,
                "fim": fim_txt,
                "duracao": round(fim_s - ini_s, 1),
                "nome": nome_txt or f"corte_{len(st['lista_cortes']) + 1}",
            }
        )
        ui.notify(f"Trecho {ini_txt} - {fim_txt} adicionado à lista!", type="positive")
        eventos.put({"tipo": "refresh_cortador"})

    def _remover_da_fila(idx: int) -> None:
        if 0 <= idx < len(st["lista_cortes"]):
            st["lista_cortes"].pop(idx)
            eventos.put({"tipo": "refresh_cortador"})

    def _iniciar_cortes() -> None:
        if st["executando"]:
            ui.notify("Já existe uma exportação de corte em andamento.", type="warning")
            return

        url = str(inp_url.value or "").strip()
        if not url:
            ui.notify("Informe a URL ou ID do vídeo do YouTube.", type="warning")
            return

        st["url_video"] = url
        st["inicio"] = str(inp_ini.value or "").strip()
        st["fim"] = str(inp_fim.value or "").strip()
        st["nome_corte"] = str(inp_nome.value or "").strip()
        st["qualidade"] = str(sel_qualidade.value or "720p")
        st["formato"] = sel_formato.value

        # Se a fila estiver vazia, corta diretamente o intervalo digitado nos campos
        if st["lista_cortes"]:
            intervalos = list(st["lista_cortes"])
        else:
            try:
                ini_s = parsear_tempo_para_segundos(st["inicio"])
                fim_s = parsear_tempo_para_segundos(st["fim"])
                if fim_s <= ini_s:
                    ui.notify("O tempo final deve ser maior que o tempo inicial.", type="warning")
                    return
            except ValueError as erro:
                ui.notify(str(erro), type="warning")
                return
            intervalos = [
                {
                    "inicio": st["inicio"],
                    "fim": st["fim"],
                    "nome": st["nome_corte"] or "corte",
                }
            ]

        st["executando"] = True
        st["progresso"] = 3.0
        st["mensagem"] = f"Preparando {len(intervalos)} corte(s)..."
        st["erro"] = ""
        eventos.put({"tipo": "refresh_cortador"})

        qualidade_sel = st["qualidade"]
        fmt = st["formato"]

        def _worker() -> None:
            try:
                gerados = executar_cortes_youtube(
                    url_ou_id=url,
                    intervalos=intervalos,
                    qualidade=qualidade_sel,
                    formato=fmt,
                    on_progress=lambda pct, msg: eventos.put(
                        {"tipo": "cortador_progresso", "pct": pct, "msg": msg}
                    ),
                )
                eventos.put({"tipo": "cortador_concluido", "dados": gerados})
            except Exception as exc:
                eventos.put({"tipo": "cortador_erro", "msg": str(exc)})

        executor.submit(_worker)

    with ui.column().classes("w-full gap-5"):
        # Cabeçalho
        with ui.column().classes("gap-0.5"):
            ui.label("Cortador de Vídeo do YouTube").classes("text-2xl font-bold text-white")
            ui.label(
                "Cole o link do vídeo, informe o tempo de início e fim (MM:SS ou HH:MM:SS) e baixe o trecho cortado em MP4."
            ).classes("text-sm text-slate-400")

        # Card de inputs
        with ui.card().classes("ac-card p-5 w-full gap-4"):
            inp_url = ui.input(
                label="URL ou ID do Vídeo do YouTube",
                value=st["url_video"],
                placeholder="https://www.youtube.com/watch?v=...",
            ).props("dark outlined clearable").classes("w-full font-mono text-sm")

            with ui.row().classes("w-full items-end gap-3 flex-wrap"):
                inp_ini = ui.input(
                    label="Início (MM:SS ou HH:MM:SS)",
                    value=st["inicio"],
                    placeholder="Ex.: 14:22",
                ).props("dark outlined dense").classes("w-48 font-mono")

                inp_fim = ui.input(
                    label="Fim (MM:SS ou HH:MM:SS)",
                    value=st["fim"],
                    placeholder="Ex.: 15:18",
                ).props("dark outlined dense").classes("w-48 font-mono")

                inp_nome = ui.input(
                    label="Nome do corte (opcional)",
                    value=st["nome_corte"],
                    placeholder="Ex.: trecho_mercado_financeiro",
                ).props("dark outlined dense").classes("flex-1 min-w-[200px]")

                ui.button(
                    "+ Adicionar à lista",
                    on_click=_adicionar_a_fila,
                ).props("flat no-caps").style(
                    "background:#221E3D;color:#DDD6FE;border:1px solid #7C5CFF;"
                    "border-radius:8px;padding:7px 14px;font-weight:700;"
                )

            with ui.row().classes("w-full items-center gap-4 flex-wrap"):
                sel_qualidade = ui.select(
                    options=QUALIDADES_VIDEO,
                    value=st.get("qualidade", "720p"),
                    label="Qualidade do vídeo baixado",
                ).props("dark outlined dense").classes("w-72")

                sel_formato = ui.select(
                    options={
                        "16:9": "16:9 Original (Corte instantâneo)",
                        "9:16": "9:16 Vertical (MoviePy rápido)",
                    },
                    value=st["formato"],
                    label="Formato de saída",
                ).props("dark outlined dense").classes("w-64")

            # Fila opcional de múltiplos cortes
            if st["lista_cortes"]:
                with ui.column().classes("w-full gap-1.5 mt-1"):
                    with ui.row().classes("w-full justify-between items-center"):
                        ui.label(
                            f"Lista de cortes programados ({len(st['lista_cortes'])})"
                        ).classes("text-xs font-bold text-violet-300")
                        ui.button(
                            "Limpar lista",
                            on_click=lambda: (
                                st["lista_cortes"].clear(),
                                eventos.put({"tipo": "refresh_cortador"}),
                            ),
                        ).props("flat dense no-caps").classes("text-xs text-rose-400")

                    for idx_c, item in enumerate(st["lista_cortes"]):
                        with ui.row().classes(
                            "w-full items-center justify-between px-3 py-2 rounded-lg"
                        ).style("background:#111622;border:1px solid #1C2336;"):
                            with ui.row().classes("items-center gap-3"):
                                ui.label(f"#{idx_c + 1}").classes("text-xs font-mono text-slate-500")
                                ui.label(f"{item['inicio']} -> {item['fim']}").style(
                                    "background:#0B3542;color:#67E8F9;border-radius:6px;"
                                    "padding:2px 8px;font-family:monospace;font-size:12px;font-weight:700;"
                                )
                                ui.label(f"({item['duracao']:.0f}s)").classes("text-xs text-slate-400 font-mono")
                                ui.label(item["nome"]).classes("text-xs font-bold text-white")
                            ui.button(
                                icon="delete",
                                on_click=lambda i=idx_c: _remover_da_fila(i),
                            ).props("flat dense round").classes("text-rose-400")

            rotulo_btn = (
                f"Baixar e Cortar {len(st['lista_cortes'])} Trecho(s) em MP4"
                if st["lista_cortes"]
                else "Baixar e Cortar Vídeo (MP4)"
            )
            btn_cortar = ui.button(
                rotulo_btn,
                icon="content_cut",
                on_click=_iniciar_cortes,
            ).props("no-caps").classes("w-full py-2.5 text-sm font-bold text-white").style(
                "background:#7C5CFF;border-radius:10px;"
            )
            if st["executando"]:
                btn_cortar.disable()

        # Barra de progresso / erro
        if st["executando"] or st["erro"] or st["mensagem"]:
            with ui.card().classes("ac-card p-4 w-full"):
                if st["erro"]:
                    with ui.row().classes("items-center gap-2 text-rose-400"):
                        ui.icon("error_outline")
                        ui.label(f"Erro: {st['erro']}").classes("text-sm")
                else:
                    with ui.row().classes("w-full justify-between items-center mb-1"):
                        ui.label(st["mensagem"]).classes("text-xs text-slate-200")
                        ui.label(f"{st['progresso']:.0f}%").classes(
                            "text-xs font-mono font-bold text-violet-400"
                        )
                    ui.linear_progress(
                        value=st["progresso"] / 100.0,
                        show_value=False,
                    ).props("rounded color=deep-purple-5").classes("w-full")

        # Galeria de cortes prontos (player + download)
        cortes_arquivos = (
            sorted(CORTES_DIR.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
            if CORTES_DIR.exists()
            else []
        )
        with ui.card().classes("ac-card p-5 w-full gap-3"):
            with ui.row().classes("w-full justify-between items-center"):
                ui.label(f"Cortes Salvos ({len(cortes_arquivos)})").classes("text-base font-bold text-white")
                ui.label(str(CORTES_DIR)).classes("text-xs font-mono text-slate-500")

            if not cortes_arquivos:
                ui.label("Nenhum corte MP4 gerado ainda.").classes("text-xs text-slate-400 py-3")
            else:
                with ui.row().classes("w-full gap-4 flex-wrap"):
                    for arq in cortes_arquivos[:12]:
                        tam_mb = arq.stat().st_size / (1024 * 1024)
                        with ui.card().classes("p-3 w-[300px]").style(
                            "background:#111622;border:1px solid #232B3E;border-radius:12px;"
                        ):
                            ui.video(f"/cortes/{arq.name}").classes("w-full rounded-lg").style(
                                "max-height:220px;background:#0B0E14;"
                            )
                            ui.label(arq.name).classes("text-xs font-bold text-white mt-2 truncate w-full")
                            with ui.row().classes("w-full justify-between items-center mt-1"):
                                ui.label(f"{tam_mb:.1f} MB").classes("text-[11px] font-mono text-slate-400")
                                ui.button(
                                    "Baixar MP4",
                                    icon="file_download",
                                    on_click=lambda p=str(arq): ui.download(p),
                                ).props("flat dense no-caps").style(
                                    "background:#0D3B2E;color:#6EE7B7;border:1px solid #10B981;"
                                    "border-radius:7px;padding:3px 10px;font-size:11px;font-weight:700;"
                                )
