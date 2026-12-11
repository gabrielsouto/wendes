# Wendes 🤖🎙️

**Wendes** é um agente de IA que entra na sua reunião diária (daily) no [Jitsi Meet](https://meet.jit.si), conduz a rodada falando em português, transcreve o que cada pessoa disse, gera a ata automaticamente com um LLM e distribui por e-mail ou webhook.

Toda a IA roda **localmente** (Whisper para transcrição, Piper para voz, LLM via qualquer endpoint OpenAI-compatible) — o único tráfego externo é o próprio áudio da reunião pela infraestrutura do Jitsi.

## O que ele faz

- **Entra sozinho na sala** — funciona com `https://meet.jit.si/<Sala>` (sala pública) e `https://moderated.jitsi.net/<Sala>` (bot como moderador, equipe via guest link).
- **Facilita a daily por voz**: faz a chamada, pergunta a cada pessoa ("O que você fez ontem?", etc. — configurável), respeita timebox, detecta fim de fala por silêncio e faz follow-up de impedimentos via LLM.
- **Comandos via chat**: `/comece`, `/pular`, `/encerrar`, `/permitir <nome>`, `/ajuda` — restritos a admins autenticados com `/auth <código>` por mensagem privada (veja [Comandos e admins](#comandos-e-admins)).
- **Modo stealth**: entra mudo, só grava e transcreve; `/fim` no chat encerra e envia a ata.
- **Ata automática**: retranscreve a gravação com um modelo maior após a reunião, resume com o LLM e envia por e-mail (SMTP, em HTML com o markdown como alternativa) e/ou webhook. Reuniões longas são condensadas em blocos antes do resumo final, e respostas que estourem o limite de tokens são continuadas automaticamente.
- **Ata garantida**: se a reunião cair no meio (Jitsi fora, navegador travado) ou o serviço for parado, a ata é gerada mesmo assim com o que foi gravado, com um aviso de reunião interrompida no topo.
- **Transcrição orientada**: os nomes da equipe e o vocabulário do `config.yaml` viram *hotwords* do Whisper, reduzindo erros com jargões e nomes próprios.
- **Histórico**: cada reunião fica em `data/` com gravação, transcrição (`transcript.txt`/`.json`), log e ata; `wendes resummarize <data>` regera a ata sem reentrar na sala reusando a transcrição salva (`--retranscribe` força nova transcrição; `--no-email` só regera o arquivo). O registro entra no histórico logo que o bot entra na sala, então o `resummarize` encontra até uma reunião cujo processo morreu. Para um termo transcrito errado numa ata já enviada, `wendes errata <data> "errado=certo" …` troca o texto literalmente (diferencia maiúsculas) nos arquivos da reunião, no histórico, nas ações e no índice de busca, e envia aos mesmos destinatários um e-mail "Correção: …" com a tabela "Onde se lê / Leia-se" e as seções da ata afetadas. Use `--dry-run` para ver antes e `--no-email` para só corrigir; se alguma troca não for encontrada, nada é alterado. Para a troca valer nas próximas reuniões, inclua também o termo em `stt.corrections`.

## Requisitos

- Linux com PipeWire/PulseAudio (`pactl`), `xvfb-run` e Python ≥ 3.11
- Um endpoint LLM OpenAI-compatible (vLLM, Ollama, llama.cpp, OpenAI...)
- Uma voz do [Piper](https://github.com/rhasspy/piper/blob/master/VOICES.md) em pt-BR (ou do seu idioma, adaptando as frases)

## Instalação

```bash
git clone https://github.com/gabrielsouto/wendes.git
cd wendes
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/playwright install chromium   # ou aponte browser.executable_path para um Chromium

# Baixe uma voz do Piper para models/ (exemplo pt-BR):
mkdir -p models
wget -P models https://huggingface.co/rhasspy/piper-voices/resolve/main/pt/pt_BR/faber/medium/pt_BR-faber-medium.onnx
wget -P models https://huggingface.co/rhasspy/piper-voices/resolve/main/pt/pt_BR/faber/medium/pt_BR-faber-medium.onnx.json
```

## Configuração

```bash
cp config.example.yaml config.yaml   # sala, equipe, perguntas, LLM, e-mail...
cp .env.example .env                 # segredos (token Firebase, senha SMTP, chave do LLM)
```

Edite `config.yaml` com a URL da sua sala, os membros da equipe e o endpoint do seu LLM. Todos os campos estão comentados no arquivo. Os mais usados:

| Opção | Padrão | O que faz |
|---|---|---|
| `commands.require_code` | `true` | Admin só se autentica com o código da sessão (`/auth` em privado). Veja abaixo. |
| `commands.admin_emails` | `[]` | Quem recebe o código de admin por e-mail (usa o SMTP de `distribution`). |
| `commands.admins` | `[]` | Com `require_code: false`, nomes exatos de admin (ignora acentos e maiúsculas; inclui os aliases do membro). |
| `meeting.timebox_per_person_seconds` | `120` | Tempo total de cada pessoa, repartido entre as perguntas que faltam. O aviso de tempo e o follow-up de impedimento contam no total. |
| `meeting.min_seconds_per_question` | `30` | Piso de escuta por pergunta, mesmo com o tempo da pessoa esgotado. |
| `stt.device` | `cpu` | `cpu`, `cuda` ou `auto` (cuda se houver GPU). Em cuda, use `compute_type: float16` ou `int8_float16`. |
| `stt.cpu_threads` | `0` | Threads do Whisper ao vivo e em lote (`0` = todos os núcleos). |
| `browser.executable_path` | `""` | Chromium a usar. Vazio: `/usr/bin/chromium-browser` se existir, senão o do Playwright. |
| `date_format` | `%Y-%m-%d` | Formato da data na ata e no assunto do e-mail (strftime, ex.: `%d/%m/%Y`). Pastas, banco e CLI continuam em ISO. |
| `LLM_API_KEY` (no `.env`) | vazio | Chave do endpoint LLM, para OpenAI e afins. vLLM/Ollama locais dispensam. |

Para o bot autenticar no Jitsi (obrigatório no `moderated.jitsi.net`, e necessário no `meet.jit.si` se você quiser que ele abra a sala sozinho), gere um refresh token do Firebase uma única vez: veja [docs/OBTER_REFRESH_TOKEN.md](docs/OBTER_REFRESH_TOKEN.md).

## Uso

```bash
scripts/setup_audio.sh        # cria os dispositivos de áudio virtuais (idempotente)
.venv/bin/wendes check        # valida áudio, TTS, LLM, navegador, STT e token
scripts/run_wendes.sh join-test   # teste: entra na sala, fala e lista participantes
scripts/run_wendes.sh run         # conduz a daily completa
scripts/run_wendes.sh stealth     # só grava/transcreve; /fim encerra
scripts/run_wendes.sh assist      # assistente de qualquer reunião (ver "Modo assistente")
.venv/bin/wendes resummarize 2026-07-03   # regera a ata de uma data (--retranscribe, --no-email)
```

### Comandos e admins

O nome no Jitsi é livre: qualquer pessoa pode entrar como "Fulana da Silva". Por isso, **por padrão (`commands.require_code: true`) o nome não dá permissão nenhuma** — isto mudou em relação às versões anteriores, que aceitavam nomes parecidos com os de `commands.admins`.

1. A cada execução o bot gera um código de 6 dígitos e o entrega por três canais: no log (`journalctl --user -u wendes@run`), no arquivo `data/<data>/<hora>/admin_code.txt` (permissão 0600) e por e-mail para `commands.admin_emails`, se o SMTP estiver configurado.
2. O admin manda `/auth <código>` **por mensagem privada ao bot** no chat do Jitsi (clique no nome do bot → mensagem privada).
3. A partir daí os comandos dessa pessoa funcionam no chat público até o fim da reunião. A permissão fica presa ao participante, não ao nome.

Se o `/auth` for mandado no chat público, o código é considerado vazado: o bot ignora o comando, gera um código novo, avisa no chat e entrega o novo código pelos mesmos canais. Três códigos errados do mesmo participante bloqueiam novas tentativas dele naquela reunião. `/permitir <nome>` (só para admin autenticado) delega a permissão a outro participante presente.

Para voltar ao modo por nome, use `require_code: false`: vale só o nome exato (sem diferenciar acentos, maiúsculas e espaços extras) de `commands.admins` e os aliases desses membros em `team.members`.

### Em segundo plano / agendamento (systemd)

As units de usuário em [systemd/](systemd/) rodam o bot em segundo plano, sem depender de terminal aberto. A unit é um template: a instância escolhe o modo (`wendes@run` ou `wendes@stealth`).

```bash
mkdir -p ~/.config/systemd/user
cp systemd/wendes@.service systemd/wendes.timer ~/.config/systemd/user/
# ajuste WorkingDirectory/ExecStart no .service, e no .timer o horário e o modo (Unit=)
systemctl --user daemon-reload
loginctl enable-linger $USER   # mantém o serviço vivo sem sessão aberta

systemctl --user start wendes@stealth           # inicia agora, em segundo plano
journalctl --user -u wendes@stealth -f          # acompanha os logs
systemctl --user enable --now wendes.timer      # ou: dispara sozinho nos dias úteis
systemctl --user stop wendes@stealth            # encerra a reunião e gera a ata
```

O `systemctl --user stop` (ou um Ctrl+C no terminal) encerra a reunião como `/encerrar` ou `/fim` e gera a ata antes de sair. O `ExecStop` da unit ([scripts/stop_wendes.sh](scripts/stop_wendes.sh)) manda o SIGTERM só ao processo Python e espera a ata ficar pronta; só depois o systemd derruba o Xvfb e o Chromium. O `TimeoutStopSec=1h` dá tempo para a retranscrição. Um segundo sinal sai na hora, sem ata. O código de saída é 1 quando a reunião caiu no meio, mesmo com a ata gerada, para o systemd registrar a falha.

## Modo assistente (`wendes assist`)

Além de conduzir a daily, o Wendes pode participar de **qualquer reunião** como assistente visível: transcreve ao vivo, mantém notas (tópicos, decisões, ações, perguntas em aberto), responde perguntas por chat ou voz, constrói artefatos (documento, diagrama, cronograma, checklist, tabela) e publica tudo numa página ao vivo. No fim, gera a ata, exporta a página para abrir offline e grava as ações para cobrar na próxima reunião da mesma sala. A especificação completa está em [docs/SPEC_MODO_ASSISTENTE.md](docs/SPEC_MODO_ASSISTENTE.md).

```bash
scripts/run_wendes.sh assist [--url <sala>]     # ou systemctl --user start wendes@assist
scripts/run_wendes.sh assist --silent         # assist completo, sem interação por voz
scripts/run_wendes.sh assist --record-only    # só grava; transcreve no final
.venv/bin/wendes assist --replay 2026-11-18 --hora 09:30 --speed 4   # sem Jitsi, a partir do recording.wav
.venv/bin/wendes ask "o que decidimos sobre o banco?" [--date 2026-11-18]
.venv/bin/wendes serve                           # histórico: reuniões, páginas, busca e perguntas
.venv/bin/wendes reindex                         # (re)indexa o histórico para a busca
.venv/bin/wendes send-actions 2026-11-18         # reenvia o webhook de ações
.venv/bin/wendes errata 2026-11-18 "WSCI=WSSEI" [--dry-run]   # corrige termos e envia e-mail de correção
```

**Assist silencioso.** Use `assist --silent` ou `assistant.silent: true` no `config.yaml` (inclusive com `wendes@assist`). Mantém o aviso de gravação no chat, a transcrição ao vivo, as notas, os artefatos, a página e a ata. Desativa toda fala, os gatilhos por voz e `/cobrar` (use `/pendencias`); os demais comandos de chat continuam disponíveis. Diferentemente de `stealth`, continua usando Whisper e LLM ao vivo. Não execute os dois modos simultaneamente na mesma sessão de áudio.

**Só gravação.** Use `assist --record-only` ou `assistant.record_only: true` quando a máquina não acompanha a transcrição ao vivo. O Whisper ao vivo não é carregado; a transcrição em lote, as notas e a ata saem depois do encerramento. Implica o modo silencioso; os comandos do chat (`/pausar`, `/wendes`, artefatos, `/fim` etc.) seguem funcionando, só o `/resumo` avisa que não há notas ao vivo. O aviso no chat vem de `assistant.greeting_record_only`.

**Comandos no chat** (`/ajuda` lista os que a pessoa pode usar):

| Comando | Quem | Efeito |
|---|---|---|
| `/wendes <pergunta>` ou `@wendes …` | `permissions.ask` | Pergunta sobre a reunião (e, com permissão, sobre as anteriores) |
| "Wendes, …" por voz | membros | Mesma coisa, falando; reunião anterior só pelo chat |
| `/resumo`, `/acoes`, `/pendencias` | todos | Recap, ações desta reunião, pendências anteriores |
| `/doc`, `/diagrama`, `/cronograma`, `/checklist`, `/tabela` `[#id] <pedido>` | `permissions.artifacts` | Cria artefato, ou nova versão com `#id` |
| `/pausar`, `/retomar` | todos | Pausa a gravação (grava silêncio) |
| `/link` | admin | Envia o link da página no privado |
| `/cobrar` | admin | Lê em voz alta as pendências e pergunta se foram resolvidas |
| `/tela`, `/tela off` | admin | Experimental: compartilha a página como tela do bot ([docs/TELA_COMPARTILHADA.md](docs/TELA_COMPARTILHADA.md)) |
| `/fim` (ou `/encerrar`) | admin | Encerra e gera a ata |

Os admins se autenticam com `/auth <código>` no privado, como no modo daily.

**Página ao vivo.** Sobe em `assistant.web.host:port` com um token novo por execução; o link com token fica em `data/<data>/<hora>/page_link.txt` (0600) e vai no privado para os admins via `/link`. Para abrir de outra máquina, use `host: 0.0.0.0` e `public_base_url`. Sem token: 403. A página não usa CDN: marked, DOMPurify e mermaid ficam em `src/wendes/assistant/web/static/vendor/` (atualize com `scripts/vendor_js.sh`, que confere os sha256).

**No fim da reunião** saem, em `data/<data>/<hora>/`: `ata.md` (a partir das notas ao vivo; o rodapé aponta a página), `page/index.html` (autocontida, abre offline), `transcript.json` (retranscrição em lote, usada na busca), `notes.json`, `artifacts/` e `actions_payload.json`. O fechamento sempre roda um *catch-up* das notas sobre o que a transcrição ao vivo deixou de fora (sessão que caiu, rodada final que falhou); no só gravação, as notas saem da transcrição em lote. Cada rodada das notas olha no máximo ~1.200 tokens de transcrição; se o LLM devolver JSON inválido (resposta cortada), a janela é reduzida e, no limite, o trecho é pulado com aviso no `run.log`. Se mesmo assim as notas ficarem vazias, o resumo da ata sai direto da transcrição (e diz isso); pendências antigas que ninguém mencionou ficam só na seção própria, fora do resumo.

**`wendes serve`.** Servidor persistente do histórico em `assistant.web.port + 1`. Exige `WENDES_WEB_TOKEN` no `.env` (não sobe sem ele); abra `http://<host>:<porta>/?token=<token>` uma vez e o cookie vale dali em diante.

**Configuração.** Tudo em `assistant:`, `actions:`, `data_retention:` e nos campos novos de `llm:`/`distribution:` do [config.example.yaml](config.example.yaml). Os principais:

| Chave | Padrão | O que faz |
|---|---|---|
| `llm.context_tokens` | `8192` | Janela do modelo; os orçamentos de notas e perguntas derivam daqui |
| `llm.structured_output` | `json_object` | `none`, `json_object`, `vllm_guided` ou `ollama_format` |
| `assistant.notes.interval_s` | `120` | Rodada de notas (ou antes, a cada `min_new_chars`) |
| `assistant.permissions.history` | `admins` | Quem consulta reuniões anteriores (só pelo chat e sem desconhecidos na sala) |
| `assistant.unknown_participant` | `warn` | `allow`, `warn`, `pause` ou `leave` quando entra alguém fora do `team.members` |
| `assistant.speakers.enabled` | `false` | Atribuição de falante pelo nível de áudio do Jitsi; ligue só depois da medição de [docs/SPIKE_FALANTES.md](docs/SPIKE_FALANTES.md) |
| `distribution.actions_webhook_url` | `""` | POST das ações estruturadas no fim |
| `data_retention.recording_days` | `30` | Apaga `recording.wav` antigos (ata e notas nunca são apagadas) |

**Hardware.** O cenário de referência é o **LLM em GPU** (vLLM) e o Whisper ao vivo na CPU. Se o LLM dividir a CPU com o Whisper, a transcrição atrasa; acima de `assistant.stt.max_lag_s` o bot descarta o áudio mais antigo e marca uma lacuna, e a página mostra o atraso. A fila do LLM prioriza perguntas humanas sobre notas e tarefas de fundo.

**Replay.** `wendes assist --replay` roda o pipeline inteiro (transcrição, falantes a partir de `audio_levels.jsonl`, notas, perguntas, artefatos e página) sobre uma gravação, com um "chat" no terminal: digite `/resumo` ou `/wendes quem ficou de revisar o PR?`. `--speed 0` vai o mais rápido possível. É a ferramenta para ajustar prompts sem reunião.

**Testes manuais** (dependem de Jitsi, GPU ou rede e não rodam no CI): medição da Fase 0 (`scripts/spike_speakers.py` + `scripts/eval_speakers.py`); página atualizando em outra máquina; `page/index.html` abrindo offline no Firefox e no Chrome; reunião real de 1 h com memória estável, ata, uma pergunta, um artefato e um `/resumo`; `/tela` no meet.jit.si.

## Como funciona

O bot abre a sala num Chromium headless (Playwright) sob Xvfb. O áudio flui por dispositivos virtuais do PulseAudio: o TTS (Piper) toca num sink que é remapeado como "microfone" do navegador, e o áudio da sala sai num sink cujo monitor é gravado e transcrito ao vivo pelo faster-whisper. Um LLM (qualquer endpoint OpenAI-compatible) decide follow-ups e escreve a ata; se estiver indisponível, o bot segue com regras fixas e a ata sai com um resumo básico.

```
Piper TTS ──▶ bot_mic_sink ──▶ bot_mic (mic virtual) ──▶ Chromium/Jitsi
Chromium/Jitsi ──▶ bot_out ──▶ gravação + faster-whisper ──▶ LLM ──▶ ata
```

## Limitações conhecidas

- No `meet.jit.si`, o nome da sala é público/adivinhável — para reuniões sensíveis, prefira o `moderated.jitsi.net` (guest link com hash) ou um Jitsi self-hosted (basta trocar `room.url`).
- A ata do modo stealth não atribui falas a pessoas. A diarização (*dominant speaker* do Jitsi casado com a transcrição) foi removida por ser pouco confiável, e o LLM é instruído a citar nomes apenas quando eles aparecem no conteúdo da própria fala.
- Se a versão do Jitsi carregada não tiver `sendPrivateTextMessage`, as respostas ao `/auth` ("autenticado", "código inválido") saem no chat público. Elas nunca contêm o código.
- As frases faladas e os comandos são em pt-BR ([src/wendes/facilitator/prompts_ptbr.py](src/wendes/facilitator/prompts_ptbr.py)) — traduzir para outro idioma é editar um arquivo e trocar a voz do Piper.

## Desenvolvimento

```bash
.venv/bin/pip install -e .[dev]
.venv/bin/pytest
.venv/bin/ruff check src tests scripts
```

Os testes não dependem de Jitsi, navegador, PulseAudio, modelos baixados nem de LLM no ar: usam os fakes de [tests/conftest.py](tests/conftest.py). O CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) roda o ruff e o pytest em Python 3.11 e 3.12.

## Licença

[MIT](LICENSE)
