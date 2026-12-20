"""
Testes automatizados dos 3 modos do AutoCortes N-gramas Studio:
1. Extrator Top 500 (busca, cache local, bloqueio de IP em modo somente-cache, Excel .xlsx)
2. Localizar Momentos (leitura .xlsx/.csv, busca de n-gramas, histograma por faixas, exportação Excel)
3. Cortador de Vídeo (parseamento MM:SS/HH:MM:SS, corte real ponta-a-ponta FFmpeg em 16:9 e 9:16)
4. Interface NiceGUI (sintaxe e importação dos 4 módulos de UI)

Execute com:
    python3.11 -m unittest discover -s main/tests -v
"""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

MAIN_DIR = Path(__file__).resolve().parent.parent
if str(MAIN_DIR) not in sys.path:
    sys.path.insert(0, str(MAIN_DIR))

from core import busca_youtube, cortador_video, extracao_ngramas, localizar_momentos


class TestAutoCortesTresTelas(unittest.TestCase):
    # === MODO 1: EXTRATOR TOP 500 ===
    def test_extrair_video_id_formatos(self) -> None:
        for url in (
            "https://www.youtube.com/watch?v=NVaELVPF3Ns",
            "https://youtu.be/NVaELVPF3Ns?si=abc",
            "https://www.youtube.com/shorts/NVaELVPF3Ns",
            "NVaELVPF3Ns",
        ):
            self.assertEqual(extracao_ngramas.extrair_video_id(url), "NVaELVPF3Ns")

    def test_busca_videos_populares_html(self) -> None:
        ids = [f"vidA00000{i:02d}" for i in range(22)]
        html = "<html><script>var ytInitialData = " + json.dumps(
            {"contents": [{"videoRenderer": {"videoId": v}} for v in ids]}
        ) + ";</script></html>"

        class FakeResp:
            def read(self): return html.encode("utf-8")
            def __enter__(self): return self
            def __exit__(self, *a): return False

        with patch.object(busca_youtube, "urlopen", return_value=FakeResp()):
            links = busca_youtube.buscar_videos_populares("cortes podcast", quantidade=20)

        self.assertEqual(len(links), 20)
        self.assertEqual(links[0], "https://www.youtube.com/watch?v=vidA0000000")

    def test_gerar_excel_com_cache_e_leitura_xlsx(self) -> None:
        transcricoes = {
            "NVaELVPF3Ns": [{"text": "o mercado financeiro do brasil cresceu muito"}],
            "JRWDuQ0eWYk": [{"text": "o mercado financeiro do brasil mudou agora"}],
        }
        chamadas_yt: list[str] = []

        class FakeYT:
            def fetch(self, video_id, languages=None):
                chamadas_yt.append(video_id)
                return transcricoes[video_id]

        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / "cache"
            saida_dir = Path(tmp) / "excel"
            links_fake = [
                "https://www.youtube.com/watch?v=NVaELVPF3Ns",
                "https://www.youtube.com/watch?v=JRWDuQ0eWYk",
            ]

            with patch.object(extracao_ngramas, "buscar_videos_populares", return_value=links_fake), \
                 patch.object(extracao_ngramas, "YouTubeTranscriptApi", return_value=FakeYT()), \
                 patch.object(extracao_ngramas, "_pausar_entre_requisicoes"):

                res1 = extracao_ngramas.gerar_excel_ngramas_por_termo(
                    "mercado financeiro",
                    tamanho_conjunto=3,
                    considerar_stopwords=False,
                    quantidade_videos=2,
                    diretorio_saida=saida_dir,
                    cache_dir=cache_dir,
                )
                self.assertEqual(chamadas_yt, ["NVaELVPF3Ns", "JRWDuQ0eWYk"])
                arq_xlsx = res1["caminho_excel"]
                self.assertIsNotNone(arq_xlsx)
                self.assertTrue(arq_xlsx.is_file())

                df_lido = pd.read_excel(arq_xlsx)
                self.assertEqual(list(df_lido.columns), ["conjunto_palavras", "frequencia"])
                self.assertEqual(df_lido.iloc[0]["conjunto_palavras"], "mercado financeiro brasil")
                self.assertEqual(int(df_lido.iloc[0]["frequencia"]), 2)

                res2 = extracao_ngramas.gerar_excel_ngramas_por_termo(
                    "mercado financeiro",
                    tamanho_conjunto=3,
                    considerar_stopwords=False,
                    quantidade_videos=2,
                    diretorio_saida=saida_dir,
                    cache_dir=cache_dir,
                )
                self.assertEqual(chamadas_yt, ["NVaELVPF3Ns", "JRWDuQ0eWYk"])
                self.assertEqual(res2["resumo"]["lidos_do_cache"], 2)

    def test_bloqueio_ip_continua_usando_cache_restante(self) -> None:
        RequestBlocked = type("RequestBlocked", (Exception,), {})
        chamadas: list[str] = []

        class FakeYT:
            def fetch(self, video_id, languages=None):
                chamadas.append(video_id)
                if video_id == "JRWDuQ0eWYk":
                    raise RequestBlocked("YouTube is blocking requests from your IP")
                return [{"text": "mercado financeiro brasil hoje"}]

        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            (cache_dir / "vidCache001.json").write_text(
                json.dumps([{"text": "mercado financeiro brasil cresceu"}]),
                encoding="utf-8",
            )
            with patch.object(extracao_ngramas, "YouTubeTranscriptApi", return_value=FakeYT()), \
                 patch.object(extracao_ngramas, "_pausar_entre_requisicoes"):
                df, resumo = extracao_ngramas.extrair_ngrams_videos(
                    ["NVaELVPF3Ns", "JRWDuQ0eWYk", "0cx24eRlqNE", "vidCache001"],
                    tamanho_conjunto=3,
                    considerar_stopwords=False,
                    cache_dir=cache_dir,
                )
            self.assertTrue(resumo["bloqueado_ip"])
            self.assertEqual(chamadas, ["NVaELVPF3Ns", "JRWDuQ0eWYk"])
            self.assertEqual(resumo["lidos_do_cache"], 1)
            self.assertEqual(int(df.iloc[0]["frequencia"]), 2)

    # === MODO 2: LOCALIZAR MOMENTOS + HISTOGRAMA ===
    def test_carregar_planilha_localizar_momentos_e_histograma(self) -> None:
        df_base = pd.DataFrame(
            {
                "conjunto_palavras": ["mercado financeiro brasil", "banco central brasil"],
                "frequencia": [48, 35],
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            arq_xlsx = Path(tmp) / "top500.xlsx"
            df_base.to_excel(arq_xlsx, index=False)

            df_carregado = localizar_momentos.carregar_tabela_ngramas(arq_xlsx)
            self.assertEqual(len(df_carregado), 2)
            self.assertFalse(localizar_momentos.detectar_se_tabela_tem_stopwords(df_carregado))

            transcricao = [
                {"start": 620.0, "duration": 5.0, "text": "O mercado financeiro do brasil mudou muito"},
                {"start": 640.0, "duration": 5.0, "text": "O mercado financeiro do brasil reagiu rápido"},
                {"start": 700.0, "duration": 5.0, "text": "E o banco central do brasil anunciou hoje"},
                {"start": 1800.0, "duration": 5.0, "text": "No fim, o mercado financeiro do brasil cresceu"},
            ]
            res = localizar_momentos.localizar_momentos_em_transcricao(
                transcricao=transcricao,
                df_ngramas=df_carregado,
                video_id="6Tsp_6vqbWo",
                top_k=10,
                tolerancia_segundos=30.0,
                considerar_stopwords=False,
                intervalo_histograma_min=5,
            )
            # 4 ocorrencias brutas; 620s e 640s estao a 20s (<30s) -> 3 momentos na tabela
            self.assertEqual(len(res["ocorrencias_brutas"]), 4)
            self.assertEqual(len(res["momentos"]), 3)
            self.assertEqual(res["ngramas_distintos_encontrados"], 2)
            self.assertIsNotNone(res["histograma"]["pico"])
            # Faixa 10:00 - 15:00 (600s a 900s) concentra 3 hits (620, 640, 700)
            self.assertEqual(res["histograma"]["pico"]["contagem"], 3)
            self.assertEqual(res["histograma"]["pico"]["faixa_label"], "10:00 - 15:00")

            arq_mom = localizar_momentos.exportar_momentos_excel(
                res["momentos"], "6Tsp_6vqbWo", diretorio_saida=Path(tmp)
            )
            self.assertTrue(arq_mom.is_file())
            df_mom = pd.read_excel(arq_mom)
            self.assertEqual(len(df_mom), 3)
            self.assertIn("link_youtube", df_mom.columns)

    # === MODO 3: CORTADOR DE VÍDEO ===
    def test_parsear_tempo_para_segundos(self) -> None:
        self.assertEqual(cortador_video.parsear_tempo_para_segundos("14:22"), 862.0)
        self.assertEqual(cortador_video.parsear_tempo_para_segundos("01:18:40"), 4720.0)
        self.assertEqual(cortador_video.parsear_tempo_para_segundos("95"), 95.0)
        self.assertEqual(cortador_video.parsear_tempo_para_segundos(42.5), 42.5)
        for invalido in ("", "-5", "10:75", "1:70:00", "abc"):
            with self.assertRaises(ValueError):
                cortador_video.parsear_tempo_para_segundos(invalido)

    def test_cortar_video_real_ffmpeg_16_9_e_9_16(self) -> None:
        ffmpeg_bin = cortador_video.resolver_ffmpeg()
        if not ffmpeg_bin:
            self.skipTest("FFmpeg não encontrado.")

        with tempfile.TemporaryDirectory() as tmp:
            fonte = Path(tmp) / "fonte.mp4"
            proc = subprocess.run(
                [
                    ffmpeg_bin, "-y", "-v", "error",
                    "-f", "lavfi", "-i", "color=c=0x151A26:s=640x360:d=3",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    str(fonte),
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)

            corte_16 = cortador_video.cortar_video_arquivo(
                fonte, 0.5, 2.0, formato="16:9", nome_saida="teste_h", diretorio_saida=Path(tmp)
            )
            corte_9 = cortador_video.cortar_video_arquivo(
                fonte, 0.5, 2.0, formato="9:16", nome_saida="teste_v", diretorio_saida=Path(tmp)
            )
            self.assertTrue(corte_16.is_file() and corte_16.stat().st_size > 1000)
            self.assertTrue(corte_9.is_file() and corte_9.stat().st_size > 1000)

            from moviepy import VideoFileClip

            with VideoFileClip(str(corte_16)) as c16:
                self.assertEqual(tuple(c16.size), (640, 360))
                self.assertGreaterEqual(c16.duration, 1.0)
            with VideoFileClip(str(corte_9)) as c9:
                # Mantém altura nativa (360) com crop 9:16 centralizado (202x360), sem upscale lento
                self.assertEqual(tuple(c9.size), (202, 360))
                self.assertAlmostEqual(c9.duration, 1.5, delta=0.25)

    def test_ytdlp_reconhece_ffmpeg_resolvido(self) -> None:
        ffmpeg_bin = cortador_video.resolver_ffmpeg()
        if not ffmpeg_bin:
            self.skipTest("FFmpeg não encontrado.")
        import yt_dlp
        from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor

        ydl = yt_dlp.YoutubeDL({"ffmpeg_location": str(ffmpeg_bin), "quiet": True})
        pp = FFmpegPostProcessor(ydl)
        self.assertTrue(pp.available)
        self.assertTrue(Path(pp.executable).is_file())

    # === INTERFACE NICEGUI ===
    def test_import_e_sintaxe_todas_as_telas(self) -> None:
        for py_file in MAIN_DIR.rglob("*.py"):
            compile(py_file.read_text(encoding="utf-8"), str(py_file), "exec")
        import ui.app as app_mod
        import ui.tela_extrator
        import ui.tela_momentos
        import ui.tela_cortador

        self.assertTrue(callable(app_mod.executar_gui))
        self.assertTrue(callable(ui.tela_extrator.renderizar_tela_extrator))
        self.assertTrue(callable(ui.tela_momentos.renderizar_tela_momentos))
        self.assertTrue(callable(ui.tela_cortador.renderizar_tela_cortador))


if __name__ == "__main__":
    unittest.main()
