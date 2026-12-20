"""Tela 1 — Extrator Top 500 N-gramas (Termo de pesquisa -> Excel .xlsx)."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import queue
from typing import Any, Callable, Optional

from nicegui import ui

from core.extracao_ngramas import gerar_excel_ngramas_por_termo


def renderizar_tela_extrator(
    estado: dict[str, Any],
    executor: ThreadPoolExecutor,
    eventos: "queue.Queue[dict[str, Any]]",
    on_ir_para_momentos: Callable[[Path], None],
) -> None:
    """Renderiza a Tela 1: busca dos vídeos mais populares e exportação dos Top 500 n-gramas."""
    st = estado["extrator"]

    def _iniciar_busca() -> None:
        if st["executando"]:
            ui.notify("Já existe uma extração em andamento.", type="warning")
            return

        termo = str(inp_termo.value or "").strip()
        if not termo:
            ui.notify("Digite um termo de pesquisa.", type="warning")
            return

        tamanho_n = int(inp_n.value or 3)
        qtd_videos = int(inp_qtd.value or 20)
        com_stopwords = bool(sw_stopwords.value)

        st["termo"] = termo
        st["tamanho_n"] = tamanho_n
        st["qtd_videos"] = qtd_videos
        st["com_stopwords"] = com_stopwords
        st["executando"] = True
        st["progresso"] = 2.0
        st["mensagem"] = f"Iniciando busca para '{termo}'..."
        st["erro"] = ""
        st["resultado"] = None
        eventos.put({"tipo": "refresh_extrator"})

        def _worker() -> None:
            try:
                res = gerar_excel_ngramas_por_termo(
                    termo=termo,
                    tamanho_conjunto=tamanho_n,
                    considerar_stopwords=com_stopwords,
                    quantidade_videos=qtd_videos,
                    top_n=500,
                    on_progress=lambda pct, msg: eventos.put(
                        {"tipo": "extrator_progresso", "pct": pct, "msg": msg}
                    ),
                )
                eventos.put({"tipo": "extrator_concluido", "dados": res})
            except Exception as exc:
                eventos.put({"tipo": "extrator_erro", "msg": str(exc)})

        executor.submit(_worker)

    with ui.column().classes("w-full gap-5"):
        with ui.column().classes("gap-0.5"):
            ui.label("Extrator Top 500 N-gramas").classes("text-2xl font-bold text-white")
            ui.label(
                "Pesquise um termo no YouTube, analise os vídeos mais populares e gere o Excel com os 500 n-gramas mais frequentes."
            ).classes("text-sm text-slate-400")

        # Card de inputs
        with ui.card().classes("ac-card p-5 w-full gap-4"):
            inp_termo = ui.input(
                label="Termo de pesquisa no YouTube",
                value=st["termo"],
                placeholder="Ex.: cortes podcast inteligência limitada",
            ).props("dark outlined clearable").classes("w-full text-base")
            inp_termo.on("keydown.enter", _iniciar_busca)

            with ui.row().classes("w-full items-center gap-4 flex-wrap"):
                inp_n = ui.number(
                    label="Tamanho do n-grama (palavras)",
                    value=st["tamanho_n"],
                    min=1,
                    max=8,
                    step=1,
                ).props("dark outlined dense").classes("w-56")

                inp_qtd = ui.number(
                    label="Vídeos mais populares",
                    value=st["qtd_videos"],
                    min=1,
                    max=20,
                    step=1,
                ).props("dark outlined dense").classes("w-48")

                sw_stopwords = ui.switch(
                    "Manter stopwords (de, que, o, a...)",
                    value=st["com_stopwords"],
                ).props("color=deep-purple-5")

            btn = ui.button(
                "Buscar Vídeos e Gerar Excel (Top 500)",
                icon="table_chart",
                on_click=_iniciar_busca,
            ).props("no-caps").classes("w-full py-2.5 text-sm font-bold text-white").style(
                "background:#7C5CFF;border-radius:10px;"
            )
            if st["executando"]:
                btn.disable()

        # Status / Progresso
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

        # Resultado + Download + Atalho para Tela 2
        res: Optional[dict[str, Any]] = st["resultado"]
        if res:
            df = res["dataframe"]
            caminho_excel: Optional[Path] = res["caminho_excel"]
            resumo = res["resumo"]
            links = res["links"]

            with ui.card().classes("ac-card p-5 w-full gap-3"):
                if resumo.get("bloqueado_ip"):
                    ui.label(
                        f"Aviso: {resumo['aviso']} O Excel abaixo inclui todos os vídeos obtidos antes do bloqueio e os presentes no cache local."
                    ).classes(
                        "text-xs text-amber-300 bg-amber-950/50 p-3 rounded-lg border border-amber-700/60 w-full"
                    )

                with ui.row().classes("w-full justify-between items-center flex-wrap gap-3"):
                    with ui.column().classes("gap-0.5"):
                        ui.label(f"Resultado: {len(df)} n-gramas encontrados").classes(
                            "text-base font-bold text-white"
                        )
                        ui.label(
                            f"Vídeos processados: {resumo['videos_processados']}/{resumo['total_links']} "
                            f"({resumo['videos_com_legenda']} com legenda • {resumo['lidos_do_cache']} do cache local)"
                        ).classes("text-xs text-slate-400")

                    if caminho_excel and caminho_excel.is_file():
                        with ui.row().classes("gap-2 flex-wrap"):
                            ui.button(
                                "Usar no Modo 2 (Localizar Momentos)",
                                icon="arrow_forward",
                                on_click=lambda p=caminho_excel: on_ir_para_momentos(p),
                            ).props("flat no-caps").style(
                                "background:#221E3D;color:#DDD6FE;border:1px solid #7C5CFF;"
                                "border-radius:10px;padding:8px 14px;font-weight:700;"
                            )
                            ui.button(
                                "Baixar Excel (.xlsx)",
                                icon="file_download",
                                on_click=lambda p=str(caminho_excel): ui.download(p),
                            ).props("no-caps").style(
                                "background:#0D3B2E;color:#6EE7B7;border:1px solid #10B981;"
                                "border-radius:10px;padding:8px 16px;font-weight:700;"
                            )

                if caminho_excel:
                    ui.label(f"Arquivo salvo em: {caminho_excel}").classes(
                        "text-xs font-mono text-slate-400 break-all"
                    )

                if not df.empty:
                    linhas_previa = [
                        {
                            "pos": i + 1,
                            "conjunto_palavras": row["conjunto_palavras"],
                            "frequencia": int(row["frequencia"]),
                        }
                        for i, (_, row) in enumerate(df.head(30).iterrows())
                    ]
                    colunas = [
                        {"name": "pos", "label": "#", "field": "pos", "align": "right"},
                        {
                            "name": "conjunto_palavras",
                            "label": "Conjunto de Palavras (prévia Top 30)",
                            "field": "conjunto_palavras",
                            "align": "left",
                        },
                        {"name": "frequencia", "label": "Frequência", "field": "frequencia", "align": "right"},
                    ]
                    ui.table(columns=colunas, rows=linhas_previa).props(
                        "dark flat dense bordered"
                    ).classes("w-full mt-2")

                with ui.expansion(f"Ver os {len(links)} vídeos encontrados na busca").props(
                    "dense dark"
                ).classes("w-full text-xs text-slate-300"):
                    with ui.column().classes("gap-1 py-1"):
                        for i, link in enumerate(links, start=1):
                            ui.link(f"{i:2d}. {link}", link, new_tab=True).classes(
                                "text-xs font-mono text-cyan-400 hover:underline"
                            )
