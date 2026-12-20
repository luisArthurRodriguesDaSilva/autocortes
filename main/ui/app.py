"""
Interface Gráfica 100% Python (NiceGUI) — AutoCortes N-gramas Studio.

Menu lateral navegável com 3 modos:
1. Extrator Top 500      -> Pesquisa termo no YouTube e gera Excel dos 500 n-gramas.
2. Localizar Momentos    -> URL de um vídeo + tabela de n-gramas -> Histograma + Minutagens.
3. Cortador de Vídeo     -> Baixa e recorta trechos exatos (início/fim) de um vídeo do YouTube.

Execução:
    python3.11 main/ui/app.py             # Abre no navegador local (http://127.0.0.1:8080)
    python3.11 main/ui/app.py --native    # Abre como janela desktop (pywebview)
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import queue
import sys
from typing import Any

_MAIN_DIR = Path(__file__).resolve().parent.parent
if str(_MAIN_DIR) not in sys.path:
    sys.path.insert(0, str(_MAIN_DIR))

from nicegui import app, ui

from core.cortador_video import CORTES_DIR, VIDEOS_TEMP_DIR, resolver_ffmpeg
from core.extracao_ngramas import CACHE_LEGENDAS_DIR, RESULTADOS_EXCEL_DIR, extrair_video_id
from core.localizar_momentos import carregar_tabela_ngramas, detectar_se_tabela_tem_stopwords, formatar_tempo
from ui.tela_cortador import renderizar_tela_cortador
from ui.tela_extrator import renderizar_tela_extrator
from ui.tela_momentos import renderizar_tela_momentos

_CSS = """
<style>
  body, .q-page, .nicegui-content {
    background-color: #0B0E14 !important;
    color: #F3F5F9 !important;
    font-family: 'Ubuntu', 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;
  }
  .q-drawer {
    background-color: #0F131C !important;
    border-right: 1px solid #232B3E !important;
  }
  .ac-card {
    background-color: #151A26 !important;
    border: 1px solid #232B3E !important;
    border-radius: 14px !important;
  }
  .ac-nav-item {
    background-color: #111622 !important;
    border: 1px solid #232B3E !important;
    border-radius: 12px !important;
    cursor: pointer;
    transition: border-color 0.15s ease, background-color 0.15s ease;
  }
  .ac-nav-item:hover {
    border-color: #4C3B9E !important;
  }
  .ac-nav-active {
    background-color: #221E3D !important;
    border: 2px solid #5B46C7 !important;
    border-left: 5px solid #7C5CFF !important;
    border-radius: 12px !important;
    cursor: pointer;
  }
</style>
"""

_MODOS = [
    ("extrator", "1", "Extrator Top 500", "Buscar termo -> Excel"),
    ("momentos", "2", "Localizar Momentos", "Vídeo + Tabela -> Histograma"),
    ("cortador", "3", "Cortador de Vídeo", "URL + Início/Fim -> MP4"),
]


def _criar_estado_inicial() -> dict[str, Any]:
    return {
        "aba_ativa": "extrator",
        "ultima_planilha": None,
        "extrator": {
            "termo": "",
            "tamanho_n": 3,
            "qtd_videos": 20,
            "com_stopwords": False,
            "executando": False,
            "progresso": 0.0,
            "mensagem": "",
            "erro": "",
            "resultado": None,
        },
        "momentos": {
            "url_video": "",
            "df_tabela": None,
            "nome_tabela": "",
            "top_k": 15,
            "tolerancia_s": 30.0,
            "intervalo_min": None,
            "com_stopwords": False,
            "ordem": "tempo",
            "faixa_selecionada": None,
            "executando": False,
            "erro": "",
            "resultado": None,
        },
        "cortador": {
            "url_video": "",
            "inicio": "00:00",
            "fim": "00:45",
            "nome_corte": "",
            "qualidade": "720p",
            "formato": "16:9",
            "lista_cortes": [],
            "executando": False,
            "progresso": 0.0,
            "mensagem": "",
            "erro": "",
        },
    }


def construir_aplicacao() -> None:
    for pasta in (CACHE_LEGENDAS_DIR, RESULTADOS_EXCEL_DIR, VIDEOS_TEMP_DIR, CORTES_DIR):
        pasta.mkdir(parents=True, exist_ok=True)

    app.add_media_files("/cortes", str(CORTES_DIR))

    executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="autocortes")
    app.on_shutdown(lambda: executor.shutdown(wait=False, cancel_futures=False))

    @ui.page("/")
    def pagina_principal() -> None:
        ui.dark_mode(True)
        ui.add_head_html(_CSS)

        eventos: "queue.Queue[dict[str, Any]]" = queue.Queue()
        estado = _criar_estado_inicial()

        def _mudar_aba(slug: str) -> None:
            estado["aba_ativa"] = slug
            area_sidebar.refresh()
            area_conteudo.refresh()

        def _ir_para_momentos_com_planilha(caminho_xlsx: Path) -> None:
            try:
                df = carregar_tabela_ngramas(caminho_xlsx)
                estado["momentos"]["df_tabela"] = df
                estado["momentos"]["nome_tabela"] = caminho_xlsx.name
                estado["momentos"]["com_stopwords"] = detectar_se_tabela_tem_stopwords(df)
                estado["ultima_planilha"] = caminho_xlsx
            except Exception as erro:
                ui.notify(f"Erro ao abrir planilha: {erro}", type="negative")
            _mudar_aba("momentos")

        def _ir_para_cortador_com_momento(url: str, segundos: float, ngrama: str) -> None:
            ini = max(0.0, segundos - 10.0)
            fim = segundos + 45.0
            estado["cortador"]["url_video"] = url
            estado["cortador"]["inicio"] = formatar_tempo(ini)
            estado["cortador"]["fim"] = formatar_tempo(fim)
            estado["cortador"]["nome_corte"] = ngrama.replace(" ", "_")[:36]
            ui.notify(
                f"Momento {formatar_tempo(segundos)} enviado ao Cortador ({formatar_tempo(ini)} - {formatar_tempo(fim)})!",
                type="info",
            )
            _mudar_aba("cortador")

        def _adicionar_momento_a_lista(url: str, segundos: float, ngrama: str) -> None:
            ini = max(0.0, segundos - 10.0)
            fim = segundos + 45.0
            ini_txt = formatar_tempo(ini)
            fim_txt = formatar_tempo(fim)
            cortador_st = estado["cortador"]

            # Se mudou de vídeo em relação à fila atual, inicia uma nova lista para evitar misturar tempos
            url_anterior = str(cortador_st.get("url_video") or "").strip()
            if url_anterior and cortador_st["lista_cortes"]:
                try:
                    if extrair_video_id(url_anterior) != extrair_video_id(url):
                        cortador_st["lista_cortes"].clear()
                except ValueError:
                    if url_anterior != url:
                        cortador_st["lista_cortes"].clear()

            cortador_st["url_video"] = url
            cortador_st["inicio"] = ini_txt
            cortador_st["fim"] = fim_txt

            if any(
                item["inicio"] == ini_txt and item["fim"] == fim_txt
                for item in cortador_st["lista_cortes"]
            ):
                ui.notify(f"Trecho {ini_txt} - {fim_txt} já está na lista de cortes.", type="warning")
                return

            nome_limpo = ngrama.replace(" ", "_")[:36] or f"corte_{len(cortador_st['lista_cortes']) + 1}"
            cortador_st["lista_cortes"].append(
                {
                    "inicio": ini_txt,
                    "fim": fim_txt,
                    "duracao": round(fim - ini, 1),
                    "nome": nome_limpo,
                }
            )
            ui.notify(
                f"Trecho {ini_txt} - {fim_txt} adicionado à lista ({len(cortador_st['lista_cortes'])} na fila)!",
                type="positive",
            )
            area_sidebar.refresh()
            area_conteudo.refresh()

        @ui.refreshable
        def area_sidebar() -> None:
            # Logo
            with ui.row().classes("items-center gap-3 px-4 pt-5 pb-4 w-full"):
                with ui.element("div").style(
                    "width:40px;height:40px;border-radius:11px;background:#7C5CFF;"
                    "display:flex;align-items:center;justify-content:center;"
                ):
                    ui.icon("table_chart", color="white").classes("text-2xl")
                with ui.column().classes("gap-0"):
                    ui.label("AutoCortes").classes("text-lg font-bold leading-tight text-white")
                    ui.label("N-gramas Studio").classes("text-xs text-slate-400")

            # Menu navegável entre os 3 modos
            ui.label("MODOS DO SISTEMA").classes(
                "text-[11px] font-bold tracking-wider text-slate-500 px-4 pb-2 pt-2"
            )
            with ui.column().classes("w-full px-3 gap-2.5"):
                for slug, num, titulo, subtitulo in _MODOS:
                    ativo = estado["aba_ativa"] == slug
                    classe = "ac-nav-active w-full px-3 py-2.5" if ativo else "ac-nav-item w-full px-3 py-2.5"
                    with ui.element("div").classes(classe).on("click", lambda s=slug: _mudar_aba(s)):
                        with ui.row().classes("items-center gap-3 no-wrap"):
                            ui.label(num).style(
                                (
                                    "background:#7C5CFF;color:#FFFFFF;"
                                    if ativo
                                    else "background:#1E2538;color:#94A3B8;"
                                )
                                + "width:28px;height:28px;border-radius:8px;display:flex;align-items:center;"
                                "justify-content:center;font-weight:700;font-size:13px;flex-shrink:0;"
                            )
                            with ui.column().classes("gap-0 flex-1"):
                                with ui.row().classes("items-center justify-between w-full no-wrap gap-1"):
                                    ui.label(titulo).classes(
                                        "text-sm font-bold leading-tight "
                                        + ("text-white" if ativo else "text-slate-300")
                                    )
                                    if slug == "cortador" and estado["cortador"]["lista_cortes"]:
                                        ui.label(f"{len(estado['cortador']['lista_cortes'])}").style(
                                            "background:#0D3B2E;color:#6EE7B7;border:1px solid #10B981;"
                                            "border-radius:999px;padding:1px 7px;font-size:11px;font-weight:700;"
                                        )
                                ui.label(subtitulo).classes(
                                    "text-[11px] " + ("text-violet-300" if ativo else "text-slate-500")
                                )

            # Guia rápido em 3 passos
            with ui.card().classes("ac-card mx-3 mt-5 p-3 w-[calc(100%-1.5rem)]"):
                ui.label("FLUXO EM 3 PASSOS").classes(
                    "text-[11px] font-bold tracking-wider text-slate-500 mb-1.5"
                )
                ui.label("1. Gere o Excel dos Top 500 n-gramas.").classes("text-[11px] text-slate-300")
                ui.label("2. Veja o histograma e ache os minutos.").classes("text-[11px] text-slate-300")
                ui.label("3. Recorte os trechos em MP4 no Modo 3.").classes("text-[11px] text-slate-300")

            ui.space()

            # Status do sistema no rodapé
            qtd_cache = len(list(CACHE_LEGENDAS_DIR.glob("*.json"))) if CACHE_LEGENDAS_DIR.exists() else 0
            tem_ffmpeg = resolver_ffmpeg() is not None
            with ui.card().classes("ac-card mx-3 mb-3 p-3 w-[calc(100%-1.5rem)]"):
                ui.label("STATUS DO SISTEMA").classes(
                    "text-[11px] font-bold tracking-wider text-slate-500 mb-2"
                )
                for cor, txt in (
                    ("#10B981", f"Cache local: {qtd_cache} legendas"),
                    ("#10B981" if tem_ffmpeg else "#F59E0B", "FFmpeg pronto" if tem_ffmpeg else "FFmpeg (fallback MoviePy)"),
                    ("#06B6D4", "Pausa anti-bloqueio: 5-10s"),
                ):
                    with ui.row().classes("items-center gap-2 py-0.5"):
                        ui.element("span").style(
                            f"width:8px;height:8px;border-radius:50%;background:{cor};display:inline-block;"
                        )
                        ui.label(txt).classes("text-[11px] text-slate-300")

        @ui.refreshable
        def area_conteudo() -> None:
            aba = estado["aba_ativa"]
            if aba == "momentos":
                renderizar_tela_momentos(
                    estado,
                    executor,
                    eventos,
                    on_cortar_momento=_ir_para_cortador_com_momento,
                    on_adicionar_lista=_adicionar_momento_a_lista,
                    on_abrir_cortador=lambda: _mudar_aba("cortador"),
                )
            elif aba == "cortador":
                renderizar_tela_cortador(estado, executor, eventos)
            else:
                renderizar_tela_extrator(
                    estado,
                    executor,
                    eventos,
                    on_ir_para_momentos=_ir_para_momentos_com_planilha,
                )

        # Layout com Drawer fixo à esquerda + área principal
        with ui.left_drawer(value=True, fixed=True).props("width=272 bordered").classes(
            "p-0 flex flex-col"
        ):
            area_sidebar()

        with ui.column().classes("w-full max-w-[1440px] mx-auto px-6 py-6"):
            area_conteudo()

        # Sincronização leve com threads em background
        def _sincronizar() -> None:
            precisa_refresh = False
            precisa_sidebar = False

            while True:
                try:
                    ev = eventos.get_nowait()
                except queue.Empty:
                    break

                tipo = ev["tipo"]
                if tipo in {"refresh_extrator", "refresh_momentos", "refresh_cortador"}:
                    precisa_refresh = True
                    if tipo == "refresh_cortador":
                        precisa_sidebar = True
                elif tipo == "extrator_progresso":
                    estado["extrator"]["progresso"] = ev["pct"]
                    estado["extrator"]["mensagem"] = ev["msg"]
                    precisa_refresh = True
                elif tipo == "extrator_concluido":
                    estado["extrator"]["executando"] = False
                    estado["extrator"]["progresso"] = 100.0
                    estado["extrator"]["resultado"] = ev["dados"]
                    if ev["dados"].get("caminho_excel"):
                        estado["ultima_planilha"] = ev["dados"]["caminho_excel"]
                        ui.notify("Excel Top 500 gerado com sucesso!", type="positive")
                    precisa_refresh = True
                    precisa_sidebar = True
                elif tipo == "extrator_erro":
                    estado["extrator"]["executando"] = False
                    estado["extrator"]["erro"] = ev["msg"]
                    ui.notify(f"Erro no Extrator: {ev['msg']}", type="negative")
                    precisa_refresh = True
                elif tipo == "momentos_concluido":
                    estado["momentos"]["executando"] = False
                    estado["momentos"]["resultado"] = ev["dados"]
                    qtd_m = len(ev["dados"].get("momentos") or [])
                    ui.notify(f"Análise concluída: {qtd_m} momento(s) localizado(s)!", type="positive")
                    precisa_refresh = True
                    precisa_sidebar = True
                elif tipo == "momentos_erro":
                    estado["momentos"]["executando"] = False
                    estado["momentos"]["erro"] = ev["msg"]
                    ui.notify(f"Erro ao localizar momentos: {ev['msg']}", type="negative")
                    precisa_refresh = True
                elif tipo == "cortador_progresso":
                    estado["cortador"]["progresso"] = ev["pct"]
                    estado["cortador"]["mensagem"] = ev["msg"]
                    precisa_refresh = True
                elif tipo == "cortador_concluido":
                    estado["cortador"]["executando"] = False
                    estado["cortador"]["progresso"] = 100.0
                    estado["cortador"]["lista_cortes"].clear()
                    ui.notify(f"{len(ev['dados'])} corte(s) MP4 gerado(s) com sucesso!", type="positive")
                    precisa_refresh = True
                    precisa_sidebar = True
                elif tipo == "cortador_erro":
                    estado["cortador"]["executando"] = False
                    estado["cortador"]["erro"] = ev["msg"]
                    ui.notify(f"Erro ao cortar vídeo: {ev['msg']}", type="negative")
                    precisa_refresh = True

            if precisa_sidebar:
                area_sidebar.refresh()
            if precisa_refresh:
                area_conteudo.refresh()

        ui.timer(0.4, _sincronizar)


def executar_gui(native: bool = False, port: int = 8080, abrir_navegador: bool = True) -> None:
    construir_aplicacao()
    ui.run(
        title="AutoCortes — N-gramas Studio",
        dark=True,
        native=native,
        window_size=(1440, 900) if native else None,
        port=port,
        show=abrir_navegador and not native,
        reload=False,
    )


if __name__ in {"__main__", "__mp_main__"}:
    parser = argparse.ArgumentParser(description="AutoCortes N-gramas Studio (3 Telas)")
    parser.add_argument("--native", action="store_true", help="Abre como janela desktop (pywebview)")
    parser.add_argument("--port", type=int, default=8080, help="Porta local (padrão: 8080)")
    parser.add_argument("--no-browser", action="store_true", help="Não abre o navegador automaticamente")
    args = parser.parse_args()
    executar_gui(native=args.native, port=args.port, abrir_navegador=not args.no_browser)
