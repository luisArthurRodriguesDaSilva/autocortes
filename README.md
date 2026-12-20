# AutoCortes — N-gramas Studio

**Português** | [English](#english)

Aplicativo **100% Python (NiceGUI)** para descobrir os termos (n-gramas) mais recorrentes nos vídeos mais populares de um tema no YouTube, localizar os minutos exatos em que esses termos aparecem em um vídeo específico (com **Histograma interativo**) e gerar os cortes em **MP4** (`16:9` ou `9:16`).

## Funcionalidades (3 Telas Navegáveis)

1. **Extrator Top 500 (`main/ui/tela_extrator.py`):**
   * Pesquisa um termo no YouTube ordenado por popularidade (`sp=CAMSAhAB`).
   * Coleta legendas em português com **cache local** (`main/dados/cache_legendas/`), pausa anti-bloqueio de 5–10s e modo somente-cache em caso de bloqueio de IP.
   * Exporta a planilha **Excel (`.xlsx`)** com os 500 n-gramas mais frequentes.
2. **Localizar Momentos (`main/ui/tela_momentos.py`):**
   * Recebe a URL de um vídeo específico + a planilha de n-gramas (`.xlsx` ou `.csv`).
   * Exibe um **Histograma interativo** de ocorrências por faixa de tempo (clique em qualquer barra para filtrar a tabela).
   * Permite abrir o segundo exato no YouTube (`&t=...s`), exportar os momentos em `.xlsx`, enviar direto para o Cortador ou adicionar múltiplos trechos à fila (`+ Lista`).
3. **Cortador de Vídeo (`main/ui/tela_cortador.py`):**
   * Baixa o vídeo na qualidade escolhida (**360p**, **480p**, **720p** ou **1080p**) com cache local em `main/dados/videos_temp/`.
   * Realiza corte único ou em lote: corte instantâneo em **16:9** (*stream copy*) e corte vertical em **9:16** via **MoviePy**, com player embutido e download dos MP4s.

## Como Executar

Consulte o passo a passo completo em [COMO_EXECUTAR.md](COMO_EXECUTAR.md). Resumo rápido:

```bash
python3.11 -m pip install -r main/requirements.txt
python3.11 main/ui/app.py          # Abre no navegador local (http://127.0.0.1:8080)
python3.11 main/ui/app.py --native # Abre como janela desktop (pywebview)
```

Para rodar os testes automatizados:

```bash
python3.11 -m unittest discover -s main/tests -v
```

## Estrutura do Projeto

```text
main/
├── core/
│   ├── busca_youtube.py       # Scraping dos vídeos mais populares
│   ├── extracao_ngramas.py    # Cache de legendas, Top 500 n-gramas e exportação Excel
│   ├── localizar_momentos.py  # Leitura .xlsx/.csv, busca de timestamps e histograma
│   └── cortador_video.py      # Download (yt-dlp) + cortes 16:9 e 9:16 (MoviePy/FFmpeg)
├── ui/
│   ├── app.py                 # Menu lateral navegável e orquestração das 3 telas
│   ├── tela_extrator.py       # Tela 1: Extrator Top 500
│   ├── tela_momentos.py       # Tela 2: Localizar Momentos + Histograma
│   └── tela_cortador.py       # Tela 3: Cortador de Vídeo + Player MP4
├── tests/
│   └── test_app.py            # Testes automatizados dos 3 modos
└── requirements.txt
data_analisys/
├── funcoes.py                 # Funções consolidadas para análise em scripts/notebooks
└── testes.ipynb               # Notebook de testes das funções de análise
```

---

# English

A **100% Python (NiceGUI)** desktop/web studio for extracting the top 500 recurring n-grams from YouTube's most popular videos for a search term, locating exact timestamps of those n-grams in a target video via an interactive **Histogram**, and exporting single or batch **MP4** clips (`16:9` fast stream copy or `9:16` vertical via MoviePy).

## Quick Start

```bash
python3.11 -m pip install -r main/requirements.txt
python3.11 main/ui/app.py          # Local web UI (http://127.0.0.1:8080)
python3.11 main/ui/app.py --native # Native desktop window (pywebview)
```

Run tests:

```bash
python3.11 -m unittest discover -s main/tests -v
```

> Only download and reuse videos when you have the right to do so, following YouTube's Terms of Service and applicable copyright law.
