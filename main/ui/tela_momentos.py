"""
Tela 2 — Localizar Momentos-Chave no Vídeo (fiel ao mockup aprovado com Histograma):
- Insumo 1: URL de um vídeo específico do YouTube.
- Insumo 2: Planilha de n-gramas (.xlsx / .csv) via upload ou atalho "Usar última".
- Histograma interativo de ocorrências (ECharts) com clique na barra para filtrar a tabela.
- Tabela de ocorrências com link direto para o segundo exato no YouTube e atalho para o Cortador (Modo 3).
"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import queue
from typing import Any, Callable, Optional

from nicegui import ui

from core.extracao_ngramas import RESULTADOS_EXCEL_DIR, extrair_video_id
from core.localizar_momentos import (
    carregar_tabela_ngramas,
    detectar_se_tabela_tem_stopwords,
    exportar_momentos_excel,
    formatar_tempo,
    localizar_momentos_video,
)


def _obter_ultima_planilha() -> Optional[Path]:
    if not RESULTADOS_EXCEL_DIR.exists():
        return None
    candidatos = [
        p
        for p in RESULTADOS_EXCEL_DIR.glob("*.xlsx")
        if not p.name.startswith("momentos_")
    ]
    if not candidatos:
        return None
    return max(candidatos, key=lambda p: p.stat().st_mtime)


def _construir_opcoes_histograma(hist: dict[str, Any], faixa_ativa_idx: Optional[int]) -> dict[str, Any]:
    bins = hist.get("bins") or []
    contagens = [b["contagem"] for b in bins]
    max_c = max(contagens) if contagens else 1

    dados_barras = []
    for i, b in enumerate(bins):
        val = b["contagem"]
        if val <= 0:
            cor = "#1E2538"
        elif faixa_ativa_idx is not None and i == faixa_ativa_idx:
            cor = "#F59E0B"
        elif val >= max(3, int(max_c * 0.75)):
            cor = "#7C5CFF"
        elif val >= max(2, int(max_c * 0.45)):
            cor = "#10B981"
        else:
            cor = "#06B6D4"

        termos_txt = ", ".join(b.get("top_termos") or []) or "Sem ocorrências"
        dados_barras.append(
            {
                "value": val,
                "itemStyle": {"color": cor, "borderRadius": [5, 5, 0, 0]},
                "faixa": b["faixa_label"],
                "termos": termos_txt,
            }
        )

    return {
        "backgroundColor": "#0E131E",
        "grid": {"left": 44, "right": 20, "top": 28, "bottom": 36},
        "tooltip": {
            "trigger": "axis",
            "axisPointer": {"type": "shadow"},
            "backgroundColor": "#1B2233",
            "borderColor": "#7C5CFF",
            "borderWidth": 1,
            "textStyle": {"color": "#F3F5F9", "fontSize": 12},
            ":formatter": (
                "(params) => {"
                " const p = Array.isArray(params) ? params[0] : params;"
                " if (!p || !p.data) return '';"
                " return `<div style='font-weight:700;color:#DDD6FE;margin-bottom:4px'>"
                "Faixa ${p.data.faixa} &bull; ${p.data.value} hit(s)</div>"
                "<div style='color:#94A3B8;font-size:11px'>${p.data.termos}</div>`;"
                "}"
            ),
        },
        "xAxis": {
            "type": "category",
            "data": [b["rotulo"] for b in bins],
            "axisLine": {"lineStyle": {"color": "#232B3E"}},
            "axisLabel": {"color": "#94A3B8", "fontSize": 11},
        },
        "yAxis": {
            "type": "value",
            "minInterval": 1,
            "splitLine": {"lineStyle": {"color": "#1E2538"}},
            "axisLabel": {"color": "#64748B", "fontSize": 11},
            "name": "Hits",
            "nameTextStyle": {"color": "#64748B", "fontSize": 11},
        },
        "series": [
            {
                "name": "Ocorrências",
                "type": "bar",
                "barMaxWidth": 36,
                "data": dados_barras,
                "label": {
                    "show": True,
                    "position": "top",
                    "color": "#F3F5F9",
                    "fontSize": 11,
                    "fontWeight": "bold",
                    ":formatter": "(p) => (p.value > 0 ? String(p.value) : '')",
                },
            }
        ],
    }


def _estilo_badge_ngrama(indice: int) -> str:
    paletas = [
        ("background:#221E3D;color:#DDD6FE;border:1px solid #7C5CFF;"),
        ("background:#0B3542;color:#67E8F9;border:1px solid #06B6D4;"),
        ("background:#0D3B2E;color:#6EE7B7;border:1px solid #10B981;"),
        ("background:#3B280A;color:#FCD34D;border:1px solid #F59E0B;"),
    ]
    return paletas[indice % len(paletas)] + "border-radius:999px;padding:3px 12px;font-size:12px;font-weight:700;"


def renderizar_tela_momentos(
    estado: dict[str, Any],
    executor: ThreadPoolExecutor,
    eventos: "queue.Queue[dict[str, Any]]",
    on_cortar_momento: Callable[[str, float, str], None],
    on_adicionar_lista: Optional[Callable[[str, float, str], None]] = None,
    on_abrir_cortador: Optional[Callable[[], None]] = None,
) -> None:
    """Renderiza a Tela 2: URL + Planilha de N-gramas -> Histograma + Tabela de Momentos."""
    st = estado["momentos"]

    async def _ao_fazer_upload(e) -> None:
        try:
            if hasattr(e, "file") and e.file is not None:
                nome = e.file.name
                conteudo = await e.file.read()
            else:
                nome = getattr(e, "name", "planilha.xlsx")
                conteudo = e.content.read()
            df = carregar_tabela_ngramas(conteudo, nome_arquivo=nome)
            st["df_tabela"] = df
            st["nome_tabela"] = nome
            st["com_stopwords"] = detectar_se_tabela_tem_stopwords(df)
            ui.notify(f"Planilha '{nome}' carregada ({len(df)} n-gramas)!", type="positive")
            eventos.put({"tipo": "refresh_momentos"})
        except Exception as erro:
            ui.notify(f"Erro ao ler planilha: {erro}", type="negative")

    def _usar_ultima_planilha() -> None:
        caminho = estado.get("ultima_planilha") or _obter_ultima_planilha()
        if not caminho or not Path(caminho).is_file():
            ui.notify("Nenhuma planilha gerada encontrada ainda. Gere uma no Modo 1 ou faça upload.", type="warning")
            return
        try:
            df = carregar_tabela_ngramas(caminho)
            st["df_tabela"] = df
            st["nome_tabela"] = Path(caminho).name
            st["com_stopwords"] = detectar_se_tabela_tem_stopwords(df)
            ui.notify(f"Planilha '{st['nome_tabela']}' carregada ({len(df)} termos)!", type="positive")
            eventos.put({"tipo": "refresh_momentos"})
        except Exception as erro:
            ui.notify(f"Erro ao carregar planilha: {erro}", type="negative")

    def _iniciar_localizacao() -> None:
        if st["executando"]:
            ui.notify("Já existe uma análise em andamento.", type="warning")
            return

        url = str(inp_url.value or "").strip()
        if not url:
            ui.notify("Informe a URL ou ID do vídeo do YouTube.", type="warning")
            return
        if st["df_tabela"] is None or st["df_tabela"].empty:
            ui.notify("Carregue uma tabela de n-gramas (.xlsx/.csv) ou clique em 'Usar última'.", type="warning")
            return

        st["url_video"] = url
        st["top_k"] = int(inp_topk.value or 15)
        st["tolerancia_s"] = float(inp_tol.value or 30.0)
        st["com_stopwords"] = bool(sw_stop.value)
        intervalo_sel = sel_intervalo.value
        st["intervalo_min"] = None if intervalo_sel == "Auto" else int(intervalo_sel)
        st["faixa_selecionada"] = None
        st["executando"] = True
        st["erro"] = ""
        st["resultado"] = None
        eventos.put({"tipo": "refresh_momentos"})

        df_copia = st["df_tabela"].copy()
        top_k = st["top_k"]
        tol = st["tolerancia_s"]
        com_sw = st["com_stopwords"]
        interv = st["intervalo_min"]

        def _worker() -> None:
            try:
                res = localizar_momentos_video(
                    link_ou_id=url,
                    df_ngramas=df_copia,
                    top_k=top_k,
                    tolerancia_segundos=tol,
                    considerar_stopwords=com_sw,
                    intervalo_histograma_min=interv,
                )
                eventos.put({"tipo": "momentos_concluido", "dados": res})
            except Exception as exc:
                eventos.put({"tipo": "momentos_erro", "msg": str(exc)})

        executor.submit(_worker)

    with ui.column().classes("w-full gap-5"):
        # Cabeçalho
        with ui.column().classes("gap-0.5"):
            ui.label("Localizar Momentos-Chave no Vídeo").classes("text-2xl font-bold text-white")
            ui.label(
                "Informe a URL de um vídeo específico e a tabela de n-gramas (.xlsx/.csv) para descobrir os trechos com maior concentração de termos virais."
            ).classes("text-sm text-slate-400")

        # Card dos 2 insumos + controles compactos
        with ui.card().classes("ac-card p-5 w-full gap-4"):
            with ui.row().classes("w-full gap-5 items-stretch flex-wrap"):
                # Insumo 1 — URL do vídeo
                with ui.column().classes("flex-1 min-w-[300px] gap-1.5"):
                    ui.label("INSUMO 1 — URL DO VÍDEO ESPECÍFICO").classes(
                        "text-[11px] font-bold tracking-wider text-violet-300"
                    )
                    inp_url = ui.input(
                        value=st["url_video"],
                        placeholder="https://www.youtube.com/watch?v=...",
                    ).props("dark outlined clearable").classes("w-full font-mono text-sm")
                    inp_url.on("keydown.enter", _iniciar_localizacao)
                    ui.label(
                        "Aceita link completo (watch?v=, youtu.be, /live, /shorts) ou ID puro • Consulta o cache local primeiro"
                    ).classes("text-[11px] text-slate-500")

                # Insumo 2 — Planilha de n-gramas
                with ui.column().classes("flex-1 min-w-[320px] gap-1.5"):
                    with ui.row().classes("w-full justify-between items-center"):
                        ui.label("INSUMO 2 — TABELA DE N-GRAMAS (.XLSX / .CSV)").classes(
                            "text-[11px] font-bold tracking-wider text-emerald-300"
                        )
                        ui.button(
                            "Usar última gerada",
                            icon="history",
                            on_click=_usar_ultima_planilha,
                        ).props("flat dense no-caps").style(
                            "background:#221E3D;color:#DDD6FE;border:1px solid #7C5CFF;"
                            "border-radius:7px;padding:2px 10px;font-size:11px;font-weight:700;"
                        )

                    if st["df_tabela"] is not None:
                        with ui.row().classes(
                            "w-full items-center justify-between px-3 py-2 rounded-xl"
                        ).style("background:#0D211C;border:1px solid #10B981;"):
                            with ui.row().classes("items-center gap-2.5"):
                                ui.label("XLSX").style(
                                    "background:#0D3B2E;color:#6EE7B7;border:1px solid #10B981;"
                                    "border-radius:6px;padding:3px 8px;font-size:11px;font-weight:700;"
                                )
                                with ui.column().classes("gap-0"):
                                    ui.label(st["nome_tabela"]).classes("text-xs font-bold text-white")
                                    ui.label(
                                        f"{len(st['df_tabela'])} termos carregados • conjunto_palavras, frequencia"
                                    ).classes("text-[11px] text-emerald-300")

                    ui.upload(
                        label="Carregar planilha (.xlsx ou .csv)",
                        auto_upload=True,
                        on_upload=_ao_fazer_upload,
                    ).props('accept=".xlsx,.xls,.csv" flat bordered dark dense color=deep-purple-5').classes(
                        "w-full"
                    )

            ui.separator().classes("bg-slate-800")

            # Linha de controles + botão principal
            with ui.row().classes("w-full items-center justify-between gap-4 flex-wrap"):
                with ui.row().classes("items-center gap-4 flex-wrap"):
                    inp_topk = ui.number(
                        label="Usar Top K termos",
                        value=st["top_k"],
                        min=1,
                        max=500,
                        step=5,
                    ).props("dark outlined dense").classes("w-40")

                    inp_tol = ui.number(
                        label="Evitar repetições (seg)",
                        value=st["tolerancia_s"],
                        min=0,
                        max=300,
                        step=5,
                    ).props("dark outlined dense").classes("w-44")

                    sel_intervalo = ui.select(
                        options=["Auto", 1, 2, 5, 10],
                        value="Auto" if st["intervalo_min"] is None else st["intervalo_min"],
                        label="Faixa do histograma (min)",
                    ).props("dark outlined dense").classes("w-48")

                    sw_stop = ui.switch(
                        "Manter stopwords",
                        value=st["com_stopwords"],
                    ).props("color=deep-purple-5")

                btn_loc = ui.button(
                    "Localizar Momentos no Vídeo",
                    icon="search",
                    on_click=_iniciar_localizacao,
                ).props("no-caps").classes("px-6 py-2.5 text-sm font-bold text-white").style(
                    "background:#7C5CFF;border-radius:10px;"
                )
                if st["executando"]:
                    btn_loc.disable()

        # Carregando / erro
        if st["executando"]:
            with ui.card().classes("ac-card p-4 w-full"):
                with ui.row().classes("items-center gap-3"):
                    ui.spinner(size="sm", color="deep-purple-5")
                    ui.label("Analisando legenda do vídeo e mapeando ocorrências dos n-gramas...").classes(
                        "text-sm text-slate-200"
                    )

        if st["erro"]:
            with ui.card().classes("ac-card p-4 w-full"):
                with ui.row().classes("items-center gap-2 text-rose-400"):
                    ui.icon("error_outline")
                    ui.label(f"Erro: {st['erro']}").classes("text-sm")

        # Resultados: Histograma + Tabela de Momentos
        res: Optional[dict[str, Any]] = st["resultado"]
        if res:
            hist = res["histograma"]
            ocorrencias_brutas = res["ocorrencias_brutas"]
            momentos = res["momentos"]
            pico = hist.get("pico")
            faixa_idx = st["faixa_selecionada"]

            # 1. Card do Histograma de Ocorrências
            with ui.card().classes("ac-card p-5 w-full gap-3"):
                with ui.row().classes("w-full justify-between items-center flex-wrap gap-2"):
                    with ui.row().classes("items-center gap-3 flex-wrap"):
                        ui.label("Histograma de Ocorrências no Vídeo").classes(
                            "text-lg font-bold text-white"
                        )
                        ui.label(f"{len(ocorrencias_brutas)} ocorrências totais").style(
                            "background:#0D3B2E;color:#6EE7B7;border:1px solid #10B981;"
                            "border-radius:999px;padding:3px 12px;font-size:12px;font-weight:700;"
                        )
                        if pico:
                            ui.label(
                                f"Pico: {pico['faixa_label']} ({pico['contagem']} hits)"
                            ).style(
                                "background:#221E3D;color:#DDD6FE;border:1px solid #7C5CFF;"
                                "border-radius:999px;padding:3px 12px;font-size:12px;font-weight:700;"
                            )
                        origem_lbl = "Legenda: cache local (0s)" if res.get("veio_do_cache") else "Legenda: YouTube"
                        ui.label(origem_lbl).style(
                            "background:#0B3542;color:#67E8F9;border:1px solid #06B6D4;"
                            "border-radius:999px;padding:3px 12px;font-size:12px;font-weight:700;"
                        )

                    with ui.row().classes("items-center gap-3 text-xs text-slate-400"):
                        ui.label(f"Intervalo por barra: {hist['intervalo_min']} min").classes("font-mono")
                        ui.label("● Pico alto").style("color:#7C5CFF;font-weight:700;")
                        ui.label("● Médio").style("color:#10B981;font-weight:700;")
                        ui.label("● Normal").style("color:#06B6D4;font-weight:700;")

                if not res.get("tem_transcricao"):
                    ui.label(
                        "Não foi possível obter legenda em português para este vídeo."
                    ).classes("text-sm text-amber-300 py-4")
                else:
                    def _ao_clicar_barra(ev) -> None:
                        idx_clicado = ev.data_index
                        st["faixa_selecionada"] = None if st["faixa_selecionada"] == idx_clicado else idx_clicado
                        eventos.put({"tipo": "refresh_momentos"})

                    ui.echart(
                        _construir_opcoes_histograma(hist, faixa_idx),
                        on_point_click=_ao_clicar_barra,
                    ).classes("w-full h-[240px] rounded-xl")

                    if faixa_idx is not None and 0 <= faixa_idx < len(hist["bins"]):
                        b_sel = hist["bins"][faixa_idx]
                        with ui.row().classes("items-center gap-2"):
                            ui.label(
                                f"Filtro ativo na faixa {b_sel['faixa_label']} ({b_sel['contagem']} hits)"
                            ).classes("text-xs font-bold text-amber-300")
                            ui.button(
                                "Limpar filtro",
                                icon="close",
                                on_click=lambda: (
                                    st.__setitem__("faixa_selecionada", None),
                                    eventos.put({"tipo": "refresh_momentos"}),
                                ),
                            ).props("flat dense no-caps").classes("text-xs text-slate-300")

            # 2. Card da Tabela de Momentos Encontrados
            momentos_visiveis = list(momentos)
            if faixa_idx is not None and 0 <= faixa_idx < len(hist["bins"]):
                b_sel = hist["bins"][faixa_idx]
                # Na faixa filtrada, mostra todas as ocorrências daquele intervalo para máxima precisão
                momentos_visiveis = [
                    o
                    for o in ocorrencias_brutas
                    if b_sel["inicio_s"] <= o["segundos"] <= b_sel["fim_s"]
                ]

            if st["ordem"] == "freq":
                momentos_visiveis = sorted(
                    momentos_visiveis,
                    key=lambda m: (-m["frequencia_tabela"], m["segundos"]),
                )

            with ui.card().classes("ac-card p-5 w-full gap-3"):
                with ui.row().classes("w-full justify-between items-center flex-wrap gap-3"):
                    with ui.column().classes("gap-0"):
                        ui.label(
                            f"Momentos Encontrados no Vídeo ({len(momentos_visiveis)})"
                        ).classes("text-lg font-bold text-white")
                        ui.label(
                            "Clique em uma barra do histograma acima para filtrar por faixa ou envie o trecho direto para o Cortador."
                        ).classes("text-xs text-slate-400")

                    with ui.row().classes("items-center gap-2 flex-wrap"):
                        def _mudar_ordem(e) -> None:
                            st["ordem"] = e.value
                            eventos.put({"tipo": "refresh_momentos"})

                        ui.select(
                            options={"tempo": "Ordenar: Tempo (00:00 -> Fim)", "freq": "Ordenar: Maior Freq. na Tabela"},
                            value=st["ordem"],
                            on_change=_mudar_ordem,
                        ).props("dark outlined dense").classes("w-64")

                        if momentos_visiveis:
                            def _baixar_momentos() -> None:
                                arq = exportar_momentos_excel(momentos_visiveis, res["video_id"])
                                ui.download(str(arq))
                                ui.notify(f"Planilha salva em {arq.name}", type="positive")

                            ui.button(
                                "Baixar Momentos (.xlsx)",
                                icon="file_download",
                                on_click=_baixar_momentos,
                            ).props("no-caps").style(
                                "background:#0D3B2E;color:#6EE7B7;border:1px solid #10B981;"
                                "border-radius:10px;padding:7px 14px;font-weight:700;"
                            )

                        qtd_fila = len(estado["cortador"]["lista_cortes"])
                        if qtd_fila > 0 and on_abrir_cortador is not None:
                            ui.button(
                                f"Ir para Lista ({qtd_fila})",
                                icon="playlist_play",
                                on_click=on_abrir_cortador,
                            ).props("no-caps").style(
                                "background:#7C5CFF;color:#FFFFFF;"
                                "border-radius:10px;padding:7px 14px;font-weight:700;"
                            )

                if not momentos_visiveis:
                    ui.label(
                        "Nenhum dos Top K n-gramas da planilha foi encontrado neste vídeo. "
                        "Tente aumentar o Top K ou verificar se o toggle 'Manter stopwords' corresponde à planilha."
                    ).classes("text-sm text-slate-400 py-6 text-center w-full")
                else:
                    # Descobre quais trechos deste vídeo já estão na fila do Cortador
                    na_fila: set[tuple[str, str]] = set()
                    url_cortador = str(estado["cortador"].get("url_video") or "").strip()
                    mesmo_video = False
                    if url_cortador and st["url_video"]:
                        try:
                            mesmo_video = extrair_video_id(url_cortador) == extrair_video_id(st["url_video"])
                        except ValueError:
                            mesmo_video = url_cortador == st["url_video"]
                    if mesmo_video:
                        na_fila = {
                            (item["inicio"], item["fim"])
                            for item in estado["cortador"]["lista_cortes"]
                        }

                    mapa_cores: dict[str, int] = {}
                    with ui.column().classes("w-full gap-2"):
                        for idx_m, m in enumerate(momentos_visiveis[:100], start=1):
                            if m["ngrama"] not in mapa_cores:
                                mapa_cores[m["ngrama"]] = len(mapa_cores)
                            ini_prev = formatar_tempo(max(0.0, m["segundos"] - 10.0))
                            fim_prev = formatar_tempo(m["segundos"] + 45.0)
                            ja_adicionado = (ini_prev, fim_prev) in na_fila

                            with ui.row().classes(
                                "w-full items-center justify-between gap-3 px-3 py-2.5 rounded-xl flex-wrap"
                            ).style("background:#111622;border:1px solid #1C2336;"):
                                with ui.row().classes("items-center gap-3 flex-1 min-w-[320px] flex-wrap"):
                                    ui.label(f"{idx_m:2d}").classes("text-xs font-mono text-slate-500 w-6")
                                    ui.label(m["minutagem"]).style(
                                        "background:#0B3542;color:#67E8F9;border:1px solid #0E7490;"
                                        "border-radius:7px;padding:3px 10px;font-family:monospace;font-size:12px;font-weight:700;"
                                    )
                                    ui.label(m["ngrama"]).style(_estilo_badge_ngrama(mapa_cores[m["ngrama"]]))
                                    ui.label(f"{m['frequencia_tabela']}x").classes(
                                        "text-xs font-mono font-bold text-amber-300"
                                    )
                                    ui.label(f'"{m["trecho"]}"').classes(
                                        "text-xs text-slate-300 italic flex-1 min-w-[220px]"
                                    )

                                with ui.row().classes("gap-2 shrink-0"):
                                    if on_adicionar_lista is not None:
                                        btn_add = ui.button(
                                            "Na lista" if ja_adicionado else "+ Lista",
                                            icon="check" if ja_adicionado else "playlist_add",
                                            on_click=lambda u=st["url_video"], s=m["segundos"], ng=m["ngrama"]: on_adicionar_lista(u, s, ng),
                                        ).props("flat dense no-caps").style(
                                            (
                                                "background:#0D3B2E;color:#6EE7B7;border:1px solid #10B981;"
                                                if not ja_adicionado
                                                else "background:#0B2620;color:#34D399;border:1px solid #065F46;"
                                            )
                                            + "border-radius:8px;padding:5px 12px;font-size:12px;font-weight:700;"
                                        )
                                        if ja_adicionado:
                                            btn_add.disable()
                                    ui.button(
                                        "Cortar",
                                        icon="content_cut",
                                        on_click=lambda u=st["url_video"], s=m["segundos"], ng=m["ngrama"]: on_cortar_momento(u, s, ng),
                                    ).props("flat dense no-caps").style(
                                        "background:#221E3D;color:#DDD6FE;border:1px solid #7C5CFF;"
                                        "border-radius:8px;padding:5px 12px;font-size:12px;font-weight:700;"
                                    )
                                    ui.link("YouTube ↗", m["link_youtube"], new_tab=True).style(
                                        "background:#1B2233;color:#F3F5F9;border:1px solid #232B3E;"
                                        "border-radius:8px;padding:5px 12px;font-size:12px;font-weight:600;text-decoration:none;"
                                    )
