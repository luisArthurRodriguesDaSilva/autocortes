# Como Executar o AutoCortes — N-gramas Studio (`main/`)

Aplicativo gráfico **100% em Python (NiceGUI)** com **menu lateral navegável** entre **3 telas integradas**:

1. **Extrator Top 500:** pesquisa um termo no YouTube, analisa os vídeos mais populares (com cache local e pausa anti-bloqueio) e gera a planilha **Excel (`.xlsx`)** com os 500 n-gramas mais frequentes.
2. **Localizar Momentos:** recebe a **URL de um vídeo específico** + uma **planilha de n-gramas (`.xlsx`/`.csv`)**, exibe o **Histograma interativo de ocorrências** ao longo do vídeo e lista os minutos exatos com trecho da legenda, link direto no YouTube e atalho para cortar.
3. **Cortador de Vídeo:** baixa e recorta trechos exatos (`MM:SS` ou `HH:MM:SS`) de um vídeo do YouTube em **16:9** ou **9:16**, com suporte a corte único ou fila de múltiplos cortes, player MP4 embutido e download.

---

## 1. Pré-requisitos

* **Python 3.11+**
* **FFmpeg:** o sistema usa o `ffmpeg` do sistema ou o binário embutido do `imageio_ffmpeg`/`moviepy` automaticamente.

---

## 2. Instalação das Dependências

A partir da **raiz do repositório** (`autocortes/`):

### Opção A — Instalar direto no Python 3.11
```bash
python3.11 -m pip install -r main/requirements.txt
```

### Opção B — Usar ambiente virtual isolado
```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r main/requirements.txt
```

---

## 3. Como Executar a Interface Gráfica

### Modo Navegador Local (abre automaticamente em `http://127.0.0.1:8080`)
```bash
python3.11 main/ui/app.py
```

### Modo Janela Desktop Nativa (via `pywebview`)
```bash
python3.11 main/ui/app.py --native
```

### Opções extras
```bash
# Trocar a porta caso a 8080 esteja ocupada
python3.11 main/ui/app.py --port 8090

# Subir sem abrir o navegador automaticamente
python3.11 main/ui/app.py --no-browser
```

---

## 4. Como Usar os 3 Modos no Menu Lateral

### Modo 1 — Extrator Top 500 (`Buscar termo → Excel`)
1. Digite o termo de pesquisa (ex.: `cortes podcast`), escolha o tamanho `N` do n-grama, quantidade de vídeos populares (padrão `20`) e se deseja manter *stopwords*.
2. Clique em **Buscar Vídeos e Gerar Excel (Top 500)**.
3. Ao finalizar, clique em **Baixar Excel (.xlsx)** ou diretamente em **Usar no Modo 2 (Localizar Momentos)**.

### Modo 2 — Localizar Momentos (`Vídeo + Tabela → Histograma`)
1. Cole a **URL do vídeo específico** no Insumo 1.
2. Faça upload da planilha `.xlsx`/`.csv` no Insumo 2 (ou clique em **Usar última gerada**).
3. Ajuste **Top K termos**, **tolerância (seg)** e **faixa do histograma** e clique em **Localizar Momentos no Vídeo**.
4. **Clique em qualquer barra do Histograma** para filtrar a tabela abaixo apenas para aquela faixa de tempo.
5. Em cada momento encontrado, clique em **YouTube ↗** (abre no segundo exato) ou em **Cortar** (envia o vídeo + janela `[-10s, +45s]` já preenchidos para o Modo 3).

### Modo 3 — Cortador de Vídeo (`URL + Início/Fim → MP4`)
1. Cole a URL do vídeo do YouTube (ou venha direto do Modo 2 com tudo preenchido).
2. Informe **Início** e **Fim** (`MM:SS` ou `HH:MM:SS`) e um nome opcional — corte direto 1 trecho ou clique em **+ Adicionar à lista** para cortar vários em lote.
3. Escolha qualidade (**Alta 1080p** ou **Rápida**) e formato (**16:9 Original** ou **9:16 Vertical**) e clique em **Baixar e Cortar Vídeo**.
4. Assista aos cortes no player embutido e clique em **Baixar MP4**.

---

## 5. Estrutura de Pastas e Onde os Arquivos Ficam Salvos

```text
main/
├── core/
│   ├── busca_youtube.py       # Busca os 20 vídeos mais populares (sp=CAMSAhAB)
│   ├── extracao_ngramas.py    # Cache de legendas, Top 500 n-gramas e exportação Excel
│   ├── localizar_momentos.py  # Leitura .xlsx/.csv, busca de ocorrências e histograma
│   └── cortador_video.py      # Download seletivo (yt-dlp) + corte FFmpeg/MoviePy (16:9 e 9:16)
├── ui/
│   ├── app.py                 # Menu lateral navegável e orquestração das 3 telas (NiceGUI)
│   ├── tela_extrator.py       # Tela 1: Extrator Top 500
│   ├── tela_momentos.py       # Tela 2: Localizar Momentos + Histograma ECharts
│   └── tela_cortador.py       # Tela 3: Cortador de Vídeo + Player MP4
├── dados/
│   ├── cache_legendas/        # Legendas em cache (<video_id>.json)
│   ├── resultados_excel/      # Planilhas Top 500 e listas de momentos (.xlsx)
│   ├── videos_temp/           # Trechos/vídeos temporários baixados
│   └── cortes/                # Cortes finais prontos (.mp4)
├── tests/
│   └── test_app.py            # Testes automatizados dos 3 modos
└── requirements.txt
```

---

## 6. Como Rodar os Testes Automatizados

```bash
python3.11 -m unittest discover -s main/tests -v
```

---

## 7. Solução de Problemas Comuns

* **Modo `--native` não abre janela no Linux:** o `pywebview` exige backend GTK/Qt (`sudo apt install -y python3-gi gir1.2-webkit2-4.1`). Sem `--native` (`python3.11 main/ui/app.py`), funciona imediatamente no navegador local.
* **Bloqueio temporário de IP do YouTube nas legendas:** o app verifica **sempre** o cache local de todos os vídeos do array e, caso detecte bloqueio de IP, para de consultar o YouTube mantendo todas as leituras de cache e gerando o Excel parcial com o que já foi obtido.
