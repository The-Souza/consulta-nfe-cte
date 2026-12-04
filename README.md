# Consulta NF-e / CT-e — Canhotos

Aplicativo desktop para consultar associações NF-e → CT-e e fazer upload de canhotos via API interna. Desenvolvido com Python e CustomTkinter — sem necessidade de browser ou cópia manual de tokens.

> **Origem:** este projeto foi desenvolvido originalmente para uso interno em uma transportadora. O código foi estruturado de forma genérica (via `.env`) para que qualquer empresa com uma API compatível possa adaptá-lo ao seu ambiente.

## Download

A última versão do executável está sempre disponível em:

[**⬇ Baixar última versão**](https://github.com/The-Souza/consulta-nfe-cte/releases/latest/download/consulta-nfe-cte.zip)

> Após o download, extraia o `.zip`, adicione seu arquivo `.env` e o ícone na pasta antes de executar `consulta-nfe-cte.exe`.

## Funcionalidades

### Consulta NF-e / CT-e

- Login automático com e-mail e senha
- Busca por intervalo de NF-e
- Tabela de resultados com status: ✅ Com CT-e / ⚠ Sem CT-e / ❌ Não cadastrada e indicador de imagem cadastrada
- Histórico de consultas com restauração em um clique
- Exportação para Excel
- Salvamento seguro de credenciais (Windows Credential Manager)

### Upload Canhotos

- **Carregar:** a pasta de trabalho guarda as fotos dos canhotos (`.jpg`, `.jpeg` e `.png`), de vários dias misturados. O app lê a NF-e de cada uma em segundo plano, pelo QR code do canhoto ou, sem ele, por OCR (Tesseract)
- **Conferir:** lista com NF-e, data e status de cada foto, com filtros e ações em lote; o painel mostra a foto na posição certa e a data escrita no canhoto, ampliada. O app consulta o portal em segundo plano e avisa duplicatas, NF-es já enviadas e canhotos que não serão aceitos. Dá para conferir só pelo teclado, e o andamento fica salvo na pasta
- **Enviar:** resumo por data de entrega e envio com andamento, pausa e "Tentar de novo" nas falhas. Só canhotos `PENDENTE` recebem a imagem; as enviadas vão para `enviados/` e as já aprovadas para `ja-aprovadas/`, na pasta da data de entrega, e a foto original para `originais/`

## Requisitos

- Python 3.13+
- Dependências listadas em `requirements.txt`
- [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki) instalado (usado para ler a NF-e das fotos sem QR code)

## Instalação e execução

```powershell
# 1. Clone o repositório
git clone https://github.com/The-Souza/consulta-nfe-cte.git
cd consulta-nfe-cte

# 2. Crie e ative o ambiente virtual
python -m venv .venv
.venv\Scripts\Activate.ps1

# 3. Instale as dependências
pip install -r requirements.txt

# 4. Configure as variáveis de ambiente
copy .env.example .env
# Edite o .env com os valores do seu sistema

# 5. Execute
python script.py
```

## Variáveis de ambiente

Copie `.env.example` para `.env` e preencha os valores:

| Variável         | Descrição                                                                                       |
| ---------------- | ----------------------------------------------------------------------------------------------- |
| `LOGIN_URL`      | URL do endpoint de login                                                                        |
| `CANHOTOS_URL`   | URL do endpoint de consulta/upload de canhotos                                                  |
| `SIGLA_SISTEMA`  | Identificador do sistema (header da requisição)                                                 |
| `PROGRAMA`       | Nome do módulo (header da requisição)                                                           |
| `APP_NAME`       | Identificador do app para a barra de tarefas                                                    |
| `APP_SUBTITLE`   | Subtítulo exibido na tela de login                                                              |
| `ICON_FILE`      | Nome do arquivo de ícone (ex: `icon.ico`)                                                       |
| `TESSERACT_PATH` | Caminho para o executável do Tesseract (padrão: `C:\Program Files\Tesseract-OCR\tesseract.exe`) |
| `SUPABASE_URL`   | URL do projeto Supabase com a tabela de motoristas (opcional)                                   |
| `SUPABASE_ANON_KEY` | Chave publishable do projeto (`sb_publishable_...`), só leitura (opcional)                   |

### Motorista e data de entrega (opcional)

A Consulta mostra o motorista e a data de entrega de cada NF-e lendo a tabela `entregas` de um projeto Supabase. Para criar a tabela, rode `supabase/001_entregas.sql` no SQL Editor do projeto: ele liga o RLS e deixa a chave publishable só com leitura.

Sem `SUPABASE_URL` e `SUPABASE_ANON_KEY`, ou se o Supabase estiver fora do ar, a consulta funciona normalmente e as colunas de motorista mostram "—". Use apenas a chave publishable: a secret key ignora o RLS e nunca deve ir para o `.env`.

## Enviar planilha (só no PC de quem mantém a planilha)

O utilitário **Enviar planilha** lê a planilha de entregas (`.xlsx`) e atualiza a tabela `entregas` do Supabase, de onde a Consulta tira o motorista e a data. É um programa separado do app, com configuração própria.

- Lê a primeira aba, com o cabeçalho na linha 1. As colunas de NF-e, motorista, data de entrega e CT-e (opcional) são escolhidas na tela e sugeridas pelo título.
- Grava só o que mudou: NF-es novas e as que tiveram motorista, data ou CT-e alterados. Nada é apagado da tabela.
- **Conferir sem enviar** mostra quantas linhas seriam novas, atualizadas e ignoradas, sem gravar nada.
- Lê uma cópia da planilha, então funciona com o Excel aberto e nunca altera o arquivo.

### Configuração

Copie `enviar_planilha.env.example` para `enviar_planilha.env`, na raiz do projeto ou ao lado do `enviar-planilha.exe`:

| Variável              | Descrição                                                                       |
| --------------------- | ------------------------------------------------------------------------------- |
| `SUPABASE_URL`        | URL do projeto Supabase                                                         |
| `SUPABASE_SECRET_KEY` | Chave secreta (`sb_secret_...`), a única que pode gravar na tabela              |
| `PLANILHA_PATH`       | Planilha aberta na primeira vez (opcional). Cole o caminho **sem aspas**        |

> A chave secreta ignora o RLS. Ela fica só no `enviar_planilha.env`, que está no `.gitignore`, e **nunca** vai para o `.env` do app, para o git ou para outra máquina.

### Executar e gerar o executável

```powershell
# Pelo código
python enviar_planilha.py

# Executável em dist\enviar-planilha\
.\build_enviar.ps1
```

Depois do build, copie o `enviar_planilha.env` para `dist\enviar-planilha\`. O utilitário não entra no release do GitHub.

## Gerando o executável

```powershell
# Instale o PyInstaller
pip install pyinstaller

# Execute o script de build
.\build.ps1
```

O executável será gerado em `dist\consulta-nfe-cte\`. Antes de distribuir, copie seu `.env` e o arquivo de ícone para essa pasta.

> O arquivo `.env` nunca é embutido no executável — ele deve estar na mesma pasta que `consulta-nfe-cte.exe` na máquina de destino.

## Desenvolvimento

```powershell
# Dependências de desenvolvimento (inclui as do app)
pip install -r requirements-dev.txt

# Lint e testes (os mesmos que rodam no CI)
ruff check .
pytest
```

- O CI roda lint e testes em todo push e PR para `develop` e `master`.
- Tags com hífen (ex.: `v2.0.0-alpha.0`) geram o executável como **pré-lançamento**; o link "Baixar última versão" aponta sempre para a última versão estável.
- As mudanças de cada versão ficam no [CHANGELOG](CHANGELOG.md).

## Licença

Distribuído sob a licença [MIT](LICENSE). Sinta-se livre para usar, modificar e distribuir.

## Estrutura do projeto

O código fica em `src/`. Na raiz ficam só os pontos de entrada, os builds e a configuração; os arquivos locais (`.env`, `config.json`, `enviar_planilha.env`) também ficam na raiz, ou ao lado do `.exe`.

```
consulta-nfe-cte/
├── script.py           # Ponto de entrada do app
├── enviar_planilha.py  # Ponto de entrada do utilitário Enviar planilha
├── build.ps1           # Build do consulta-nfe-cte.exe
├── build_enviar.ps1    # Build do enviar-planilha.exe
├── src/
│   ├── api.py          # Chamadas HTTP (login, consulta, upload)
│   ├── config.py       # Carrega .env e exporta constantes
│   ├── credentials.py  # Armazenamento seguro de credenciais (keyring)
│   ├── local_config.py # Preferências locais (config.json): e-mail e pasta de trabalho
│   ├── drivers.py      # Motoristas e datas de entrega (Supabase)
│   ├── ocr.py          # OCR da NF-e nas fotos sem QR
│   ├── conference/     # Regras da conferência: datas, status, lote, progresso, pastas e portal
│   ├── image_pipeline/ # Leitura das fotos: QR, tira, nitidez e área da data
│   ├── sheet_sync/     # Enviar planilha: leitura da planilha, comparação, envio ao Supabase e janela
│   ├── ui/
│   │   ├── app.py      # Janela principal e navegação entre telas
│   │   ├── conference/ # Tela de conferência (Upload)
│   │   ├── frames/     # Telas: login, início, consulta e upload
│   │   ├── widgets/    # Componentes reaproveitados
│   │   └── workers/    # Threads: consulta, leitura, portal, imagens e envio
│   └── utils/          # Excel, arquivos, status, consulta de NF-e e resultados da consulta
├── tests/              # Testes (pytest), nas mesmas pastas da src/; core/ testa os módulos soltos
├── tools/              # Scripts de desenvolvimento (ícones, recortes de teste)
├── assets/             # Ícones do Lucide
├── supabase/           # SQL da tabela de motoristas (entregas)
├── .env.example        # Modelo de variáveis de ambiente
├── enviar_planilha.env.example  # Modelo da configuração do Enviar planilha
├── pyproject.toml      # Configuração do ruff e do pytest
├── requirements.txt
└── requirements-dev.txt
```
