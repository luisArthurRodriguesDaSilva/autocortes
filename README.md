# AutoCortes — N-gramas Studio

**Português** | [English](#english)

Aplicativo **100% Python (NiceGUI)** com **menu lateral navegável** para descobrir os termos (n-gramas) mais recorrentes nos vídeos mais populares de um tema no YouTube, localizar os minutos exatos em que esses termos aparecem em um vídeo específico (com **Histograma interativo**) e gerar cortes em **MP4** (`16:9` ou `9:16`).

---

## Visão Geral das Telas

O menu fixo à esquerda permite alternar livremente entre os **3 modos do sistema** sem perder o progresso, seguindo o fluxo em 3 passos: **Extrair Top 500 -> Localizar Momentos -> Cortar em MP4**.

### Tela 1 — Extrator Top 500 N-gramas

![Tela 1 — Extrator Top 500 N-gramas](para%20readme/PRINT%20TELA%201.png)

**O que faz:** pesquisa um assunto no YouTube, analisa as legendas dos vídeos mais visualizados e gera uma planilha Excel (`.xlsx`) com os **500 conjuntos de palavras (n-gramas)** que mais se repetem.

* **Termo de pesquisa no YouTube:** palavra ou assunto usado para buscar os vídeos mais populares (ordenados por visualizações via `sp=CAMSAhAB`).
* **Tamanho do n-grama (palavras):** define quantas palavras compõem cada expressão analisada (ex.: `3` para trigramas, `4`, `5`, `6`...).
* **Vídeos mais populares:** quantidade de vídeos retornados pela busca para entrar no ranking (padrão: `20`).
* **Manter stopwords:** alterna entre manter ou remover palavras muito comuns da língua (*de, que, o, a...*).
* **Buscar Vídeos e Gerar Excel (Top 500):** executa a coleta usando **cache local de legendas** (`main/dados/cache_legendas/`), pausa interna anti-bloqueio (5–10 s) e proteção para continuar usando apenas o cache em caso de bloqueio de IP. Ao concluir, exibe a prévia da tabela, libera o download do `.xlsx` e oferece o atalho direto **"Usar no Modo 2"**.

---

### Tela 2 — Localizar Momentos-Chave no Vídeo

![Tela 2 — Localizar Momentos-Chave no Vídeo](para%20readme/PRINT%20TELA%202.png)

**O que faz:** cruza a legenda de um **vídeo específico** com uma **planilha de n-gramas** para revelar visualmente (em um histograma) e em lista os minutos exatos onde os termos mais fortes aparecem.

* **Insumo 1 — URL do Vídeo Específico:** aceita link completo (`watch?v=`, `youtu.be`, `/live`, `/shorts`) ou o ID do vídeo; consulta primeiro o cache local.
* **Insumo 2 — Tabela de N-gramas (`.xlsx` / `.csv`):** permite fazer upload de qualquer planilha gerada anteriormente ou clicar em **Usar última gerada** para carregar automaticamente o último Excel do Modo 1.
* **Usar Top K termos:** quantidade dos principais n-gramas da planilha que serão buscados na legenda do vídeo (padrão: `15`).
* **Evitar repetições (seg):** janela mínima em segundos para agrupar ocorrências muito próximas do mesmo termo (padrão: `30`).
* **Faixa do histograma (min):** define o intervalo de tempo de cada barra do gráfico (`Auto`, `1 min`, `2 min`, `5 min`, `10 min`, etc.).
* **Manter stopwords:** ajustado automaticamente conforme a planilha carregada, podendo ser alterado manualmente.
* **Localizar Momentos no Vídeo:** gera o **Histograma interativo de ocorrências** (clicar em uma barra filtra a tabela abaixo apenas para aquela faixa de tempo) e lista cada momento com minutagem, n-grama encontrado, frequência na tabela, trecho da legenda e 3 ações rápidas:
  * **`+ Lista`:** envia o trecho (`[-10s, +45s]`) para a fila do Cortador **sem sair da Tela 2**.
  * **`Cortar`:** abre o Modo 3 já preenchido com o link e o intervalo daquele momento.
  * **`YouTube ↗`:** abre o vídeo direto no segundo exato no navegador (`&t=...s`).

---

### Tela 3 — Cortador de Vídeo do YouTube

![Tela 3 — Cortador de Vídeo do YouTube](para%20readme/PRINT%20TELA%203.png)

**O que faz:** baixa o vídeo do YouTube na qualidade escolhida e recorta um ou vários trechos em **MP4** com player embutido para revisão e download.

* **URL ou ID do Vídeo do YouTube:** link do vídeo a ser baixado (reaproveitado automaticamente em cache local em `main/dados/videos_temp/` para que novos cortes do mesmo vídeo sejam imediatos).
* **Início e Fim (`MM:SS` ou `HH:MM:SS`):** intervalo do recorte desejado.
* **Nome do corte (opcional):** rótulo usado no nome do arquivo `.mp4` gerado.
* **`+ Adicionar à lista`:** enfileira vários trechos para cortar tudo em lote (também alimentada diretamente pelo botão `+ Lista` da Tela 2).
* **Qualidade do vídeo baixado:** escolha entre **360p**, **480p**, **720p HD (recomendado)** e **1080p Full HD**.
* **Formato de saída:**
  * **16:9 Original (Corte instantâneo):** recorte sem re-encode (*stream copy*), concluído em menos de 1 segundo após o download.
  * **9:16 Vertical (MoviePy rápido):** recorte vertical centralizado para Shorts/Reels processado via **MoviePy** em múltiplas threads.
* **Cortes Salvos:** galeria com player de vídeo embutido e botão **Baixar MP4** para todos os arquivos gerados em `main/dados/cortes/`.

---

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
para readme/
├── PRINT TELA 1.png           # Captura da Tela 1 (Extrator Top 500)
├── PRINT TELA 2.png           # Captura da Tela 2 (Localizar Momentos)
└── PRINT TELA 3.png           # Captura da Tela 3 (Cortador de Vídeo)
```

---

# English

A **100% Python (NiceGUI)** desktop/web studio with a fixed left navigation menu connecting **3 screens** to research viral n-grams on YouTube, locate exact timestamps via an interactive histogram, and export MP4 clips.

## Screens Overview

1. **Screen 1 — Top 500 N-gram Extractor (`PRINT TELA 1.png`):** searches a YouTube topic sorted by popularity (`sp=CAMSAhAB`), fetches Portuguese transcripts using a local cache and 5–10 s anti-block delay (falling back to cache-only on IP block), and exports the Top 500 n-grams to Excel (`.xlsx`).
2. **Screen 2 — Locate Key Moments (`PRINT TELA 2.png`):** takes a target YouTube video URL + an n-grams table (`.xlsx`/`.csv` upload or *"Usar última gerada"*), renders an interactive **occurrences histogram** (click any bar to filter), and lists exact timestamps with YouTube `&t=...s` links, one-click **Cut**, and **`+ Lista`** batch queueing without leaving Screen 2.
3. **Screen 3 — YouTube Video Cutter (`PRINT TELA 3.png`):** downloads the full video in the selected resolution (**360p**, **480p**, **720p**, or **1080p**) with local cache reuse, cuts single or queued intervals in **16:9** (instant stream copy) or **9:16 vertical** (multithreaded MoviePy), and provides an inline MP4 player and download button.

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
