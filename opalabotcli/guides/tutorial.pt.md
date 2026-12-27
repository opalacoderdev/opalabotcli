# OpalaBot — Guia de uso

O **OpalaBot** é um agente de IA gratuito para o terminal: lê e edita os arquivos dos seus
projetos, roda comandos, pesquisa na web, escreve código e documentos, e fica de olho em coisas
com monitores em segundo plano. Ele roda na sua máquina, e a IA roda num modelo local do Ollama
ou num provedor que você conecta com a sua própria chave. Não há conta do OpalaBot, cobrança
nem serviço em nuvem nosso.

`/guide` lista os tópicos abaixo e `/guide <tópico>` abre um. Não é preciso ter um modelo para
lê-los.

## overview :: Como o OpalaBot funciona?

O OpalaBot é um agente de IA com quem você conversa no terminal. Ele trabalha dentro de um
**projeto**, que é uma pasta sua: lê e edita os arquivos, roda comandos, pesquisa na web, cria
documentos do Office, segue **skills** em trabalhos especializados e passa tarefas auxiliares
(leituras longas, condensar logs, pesquisa na web) para agentes helpers.

O caminho normal:

1. **Conecte um modelo.** A primeira execução oferece opções prontas; `/connect` adiciona
   qualquer outro provedor. Veja *Como cadastro um provedor e um modelo?*
2. **Abra um projeto.** Na pasta em que você quer trabalhar, rode `opalabotcli --here`.
3. **Diga o que você quer**, no seu idioma. Cada ferramenta que o agente usa aparece na hora.
4. **Confira o resultado**, e volte atrás com `/undo` se discordar. Veja *Como desfaço o que o
   agente fez?*

O agente roda em um de três **modos**. `Shift+Tab` alterna entre eles e `/mode` escolhe um; um
projeto novo começa em **auto**:

- **auto** — age sem perguntar a cada passo;
- **plan** — não altera nada: reúne contexto e propõe um plano para você aprovar;
- **edit** — pergunta antes de cada alteração e de cada comando que não seja só de leitura.

O OpalaBot também tem uma espécie de **"consciência de si mesmo"**: o agente enxerga a própria
configuração (os provedores e modelos cadastrados, o modelo deste chat) e a muda quando você
pede, com a sua aprovação: "cadastre o modelo X no meu provedor Y", "use o modelo Z neste
chat". Veja *O OpalaBot consegue se configurar sozinho?*

`/help` lista todos os comandos, e `/guide` abre este guia.

## command-line :: Como uso a sessão do terminal?

**Como iniciar** — `opalabotcli` abre a sessão interativa. Na pasta de um projeto, ele oferece
esse projeto; `--here` abre o projeto da pasta atual, ou cria um ali, sem passar pelo menu;
`--project <nome>` escolhe pelo nome.

**Uma pergunta só** — `opalabotcli -p "corrija os testes que falham"` executa um turno e sai,
que é a forma de usar em um script. `-p -` lê o pedido da entrada padrão:
`git diff | opalabotcli -p -`.

**Digitação** — Enter envia; `\` seguido de Enter, ou `Alt+Enter`, quebra a linha. `/` completa
comandos e `@` completa arquivos. Uma linha que começa com `!` é um comando de shell seu, que
roda na pasta do projeto.

**Enquanto ele trabalha** — a resposta vai saindo conforme o modelo escreve, cada chamada de
ferramenta aparece como `⏺ nome_da_ferramenta(...)` com o resultado abaixo, e o raciocínio fica
em tom apagado. `/thoughts off` e `/tools off` silenciam um ou outro. Uma mensagem que você
envia nesse meio-tempo chega ao agente no próximo passo dele.

**Interromper** — `Esc` ou `Ctrl+C` para o turno em execução, não a sessão. O que o agente já
havia escrito é mantido, e `/continue` segue dali. `Ctrl+D` ou `/exit` encerra.

**Turnos longos** — enquanto roda um turno que passa de 20 segundos, o OpalaBot pede ao
sistema que não entre em suspensão por falta de uso (no WSL, o pedido vai para o Windows). A
tela ainda pode apagar, e fechar a tampa ou escolher Suspender funciona como sempre.

**Imagens e arquivos** — escreva `@` e um caminho (`o que há de errado em
@figuras/grafico.png?`) para anexar uma imagem, um PDF, um Word ou um PowerPoint; nomes com
espaço vão entre aspas, `@"meu grafico.png"`. `Alt+V` cola a imagem da área de transferência
(`Ctrl+V` também, nos terminais que não reservam essa tecla): ela é gravada no projeto, em
`.opalabotcli/attachments/`, e mencionada na sua mensagem. O modelo precisa aceitar imagens,
e o OpalaBot avisa quando não consta que aceite. Qualquer outro `@caminho` é só uma menção: o
próprio agente abre o arquivo.

**Comandos** — `/help` lista tudo por seção, e `/help <comando>` mostra os exemplos de um
comando (`/help /models`). Alguns que você vai usar bastante:

| Comando | O que faz |
|---|---|
| `/mode` | `auto`, `plan` ou `edit` |
| `/model`, `/effort` | O modelo deste chat, e quanto ele se esforça para pensar |
| `/clear`, `/resume` | Um chat novo; um anterior |
| `/undo` | Desfaz a última alteração do agente |
| `/cost`, `/usage` | Quanto da janela de contexto está ocupado; os tokens gastos |
| `/continue` | Segue um turno interrompido |

**Nomes do Claude Code** — os comandos que quem usa o Claude Code digita por hábito também
funcionam: `/new` e `/reset` são `/clear`, `/plan` é `/mode plan`, `/status` mostra o projeto,
`/mcp` abre os conectores, `/login` entra no OpenRouter, `/rewind` é `/undo`. `/alias` lista
esses nomes e cria os seus (`/alias /s /mode plan`).

## installation :: Como instalo o OpalaBot?

Você precisa do Python 3.11 ou mais novo e de cerca de 1 GB de disco. Com `pipx` ou `uv`:

```bash
pipx install "git+https://github.com/opalacoderdev/opalabotcli"
# ou
uv tool install "git+https://github.com/opalacoderdev/opalabotcli"
```

`opalabotcli --version` confere. Depois rode `opalabotcli`: sem nenhum modelo cadastrado, ele
oferece um modelo local do Ollama (gratuito, privado), o login no OpenRouter, uma chave do
OpenCode Go, ou pular. No modelo local, você escolhe um de uma lista (de 0,7 a 4,6 GB) que
mostra a memória usada, a licença e se ele aceita imagens. `/quickstart` abre o mesmo menu depois.
Num script, `opalabotcli setup local --list` mostra os mesmos modelos locais e `opalabotcli setup
local --model <id>` instala um sem perguntar nada.

**Atualizar** — `pipx upgrade opalabotcli`, ou `uv tool upgrade opalabotcli`.

**Seus dados** — configurações, chats, credenciais e o catálogo de modelos ficam em
`~/.opalabotcli` (ou na pasta indicada pela variável de ambiente `OPALABOTCLI_HOME`). Cada
projeto guarda os próprios arquivos numa pasta `.opalabotcli` dentro dele.

**Vindo do aplicativo OpalaBot** — `opalabotcli import --dry-run` lista o que seria trazido: o
catálogo de modelos, as conexões, as chaves de API e os conectores MCP. `opalabotcli import`
copia tudo. Os dados do aplicativo são apenas lidos, e os dois podem ficar instalados lado a
lado.

## uninstall :: Como desinstalo o OpalaBot?

Se você usou monitores, remova antes o serviço de login deles:

```bash
opalabotcli monitors service uninstall
```

Depois remova o programa com a ferramenta que o instalou: `pipx uninstall opalabotcli` ou
`uv tool uninstall opalabotcli`.

Seus dados ficam. Para apagá-los também, remova `~/.opalabotcli`, que guarda as configurações,
todos os chats, as chaves de API e, quando o OpalaBot instalou o Ollama para você no Linux, o
próprio Ollama. A pasta `.opalabotcli` de cada projeto guarda as skills, os checkpoints e os
anexos dele. Os seus arquivos nunca são tocados.

## projects :: Como crio e abro um projeto?

Um projeto é uma pasta no seu disco mais o que o OpalaBot guarda sobre ela: modelos, modo,
chats, memória e checkpoints. Cada pasta tem um só.

- **Na pasta atual** — `opalabotcli --here` abre o projeto dela, ou cria um.
- **Pelo menu inicial** — `opalabotcli` sozinho lista seus projetos e oferece criar um ou
  importar uma pasta existente.
- **Dentro de uma sessão** — `/project new` cria um, `/list` mostra todos, `/load <nome>` troca,
  `/project rename <nome>` renomeia, e `/project` mostra o atual.
- `/delete <nome>` remove um projeto do OpalaBot.

**Instruções permanentes** — um arquivo `AGENTS.md` na raiz do projeto é lido a cada turno:
como rodar os testes, convenções, o idioma das respostas. Para instruções que valem em todos os
projetos, escreva `~/.opalabotcli/AGENTS.md`.

**O que o agente lembra sobre você (`/memory`)** — fatos curtos compartilhados entre projetos.
Cada projeto decide se os usa: `/memory read` os mostra ao agente dele, `/memory write` também
deixa que ele registre novos, perguntando a você a cada vez, e `/memory off` é o padrão.
`/memory` lista as entradas; `add`, `edit` e `forget` as alteram. O modelo precisa da
funcionalidade `memory`.

**Qual modelo o projeto usa** — ele segue o padrão global até você dar um próprio a ele com
`/set-main-model <id>`. Não existe modelo embutido: sem nenhum configurado, o agente para e
avisa. Os projetos guardam o id do modelo no catálogo, nunca credenciais, então trocar uma
chave de API vale para todos de uma vez.

## project-settings :: Quais configurações um projeto tem?

`/project` mostra o projeto atual. Cada configuração tem o seu comando:

| Configuração | Comando |
|---|---|
| Modo | `/mode auto`, `/mode plan` ou `/mode edit` |
| Modelo principal | `/set-main-model <id>` |
| Modelo dos helpers | `/set-worker-model <id>` |
| Modelo dos times (experimental) | `/set-team-model <id>`, ou `none` para seguir o dos helpers |
| Skills | `/addskill <nome>`, `/rmskill <nome>` |
| Texto posto antes de cada mensagem sua | `/prompt-prefix <texto>`, ou `clear` |
| Qualquer parâmetro abaixo | `/set-model-param <nome> <valor>` |

Parâmetros, que valem para o agente principal do projeto:

- `num_ctx` — a janela de contexto só para este projeto, quando precisa ser menor que a do
  modelo.
- `auto_compact_threshold` (padrão `0.8`) — quanto da janela enche antes de a conversa ser
  resumida; `1.0` desliga.
- `max_heartbeats` — quantos passos um turno pode dar. Quando acabam, o agente recebe mais uma
  chance de responder, sem novas chamadas de ferramenta.
- `loop_detection_limit` (padrão `3`) — quantas chamadas idênticas de ferramenta são aceitas
  antes de a repetição ser bloqueada; `loop_detection false` desliga a verificação.
- `max_idle_heartbeats` — quantas vezes seguidas o modelo pode manter o turno aberto sem agir.
- `empty_response_reasoning_fallback` — quando um modelo de raciocínio deixa a resposta no
  canal de pensamento e o visível vazio, mostra o raciocínio como resposta.
- `force_vision` — envia imagens mesmo quando não consta que o modelo as aceite.
- `pdf_truncate_pct` (padrão `50`) — quanto da janela livre um documento anexado pode ocupar;
  `pdf_truncate false` o envia inteiro.
- `stream`, `debug` — transmissão da resposta aos poucos, e logs detalhados.

Temperatura, `top_p`, `max_tokens`, a semente e as demais opções de amostragem pertencem ao
**modelo**, no catálogo, e valem em todos os projetos que o usam: veja *Como cadastro um
provedor e um modelo?*

## cli-models :: Como cadastro um provedor e um modelo?

**O caminho curto** — `/connect` lista os provedores (OpenRouter, OpenCode Go, Anthropic,
OpenAI, Gemini, DeepSeek, Groq, Mistral, xAI, Ollama ou qualquer servidor compatível com a
OpenAI), faz o login ou pede a chave, e mostra os modelos que o provedor oferece. Escolha um e
diga se é para este chat ou o padrão. Uma chave recusada pelo provedor não é gravada.

**Ou peça ao agente** — "cadastre o modelo X no meu provedor Y": veja *O OpalaBot consegue se
configurar sozinho?*

O resto desta seção é o mesmo trabalho feito à mão. Um modelo utilizável são dois registros.
Passo a passo, `/add-provider` e `/add-model` perguntam cada campo; em uma linha:

**1. A conexão de provedor** guarda as credenciais, compartilhadas por todos os modelos sob
ela:

```
/providers add label="Ollama Gil" provider=ollama api_base=http://192.168.0.10:11434/v1
/providers add label="OpenAI" provider=openai api_key=sk-...
/providers                       # lista, com quantos modelos cada uma carrega
```

O provedor é o nome que o LiteLLM dá a ele: `ollama`, `openai`, `gemini`, `anthropic`,
`mistral`, `groq`, `openrouter`… Um serviço compatível com a API da OpenAI usa `openai` com o
endereço dele. O id vem do rótulo (`ollama-gil`); passe `id=<seu-id>` para escolher. Rodar
`add` de novo com o mesmo id edita aquela conexão, e omitir `api_key` preserva a chave guardada
— só `api_key=` (vazio) limpa. Uma conexão que ainda tem modelos não é removida.

**2. O modelo de catálogo** nomeia um modelo sob uma conexão, escrito exatamente como o
provedor escreve, e o descreve:

```
/models add name=gemma4:26b connection=ollama-gil num_ctx=65000 supports_thinking=true
/models add name=gpt-4o-mini connection=openai temperature=0.3
/models list
/models show ollama/gemma4:26b
/models set ollama/gemma4:26b profile=concise features=web,read,write,commands
/models remove ollama/gemma4:26b
```

**3. Use o modelo** — neste chat, ou como padrão do projeto:

```
/model ollama/gemma4:26b
/set-main-model ollama/gemma4:26b
```

**4. Ajuste o modelo deste chat** — sem argumento abre um menu com o valor atual marcado; com
argumento, aplica na hora. Estes comandos mudam a entrada do modelo no catálogo, então todo
chat que usa o modelo recebe a mudança a partir da próxima mensagem:

```
/profile concise            # uma linha de orientação por grupo de ferramentas: prompt menor
/profile detailed           # a orientação completa: prompt maior, para modelos capazes
/num-ctx 32768              # a janela de contexto (também /num-ctx 32k, ou auto)
/thinking off               # responder sem raciocinar antes
/features                   # cada grupo de ferramentas, ligado ou desligado
/features +read +write      # adiciona grupos (-web tira um; none: chat sem ferramentas)
/temperature 0.2            # ou default
```

**Campos** — `name`, `connection` (apelido de `connection_id`), `id`, `num_ctx` (apelido
`context`), `supports_thinking` (apelido `thinking`), `requires_single_system_message`,
`prompt_profile` (apelido `profile`: `detailed` ou `concise`), `prompt_features`
(apelido `features`: as funcionalidades separadas por vírgula — `web`, `memory`, `read`,
`write`, `commands`, `documents`, `images`, `skills`, `agents`, `monitors`, `connectors`,
`connector_setup`, `catalog`, `ask`, `tasks` — ou `none`), `orchestrator_policy` (apelido
`policy`: `direct` ou `delegate`), `temperature`, `max_tokens`, `seed`, `top_p`, `top_k`,
`min_p`, `frequency_penalty`, `presence_penalty`, `repetition_penalty`,
`reasoning_effort`, `supports_image_generation`, `image_route`,
`supports_speech_synthesis`, `speech_route`.

Qualquer outro campo é recusado em vez de adivinhado, para que um erro de digitação não
vire uma configuração invisível. Um parâmetro que você *quer* repassar ao provedor se
escreve com prefixo: `extra.keep_alive=30m`.

Valores com espaço vão entre aspas: `label="Meu provedor"`.

## models :: Orquestrador, worker e capacidades do modelo

Um projeto usa **dois papéis de modelo**:

- **Orquestrador** — o agente principal, o modelo com quem você conversa no chat. Ele faz
  a sua tarefa: planeja, lê, faz **todas** as alterações nos seus arquivos, roda comandos e
  escreve as respostas finais. Reserve para ele o seu melhor modelo.
- **Worker** — o modelo dos **helpers**: agentes efêmeros (`run_skill`) que fazem um
  trabalho auxiliar para o agente principal — ler ou resumir um documento longo, extrair
  partes de um arquivo, condensar um log, pesquisar na web — e devolvem o que encontraram.
  Helpers nunca alteram seus arquivos. O trabalho deles é estreito, então um modelo menor
  e mais rápido serve bem e economiza tokens. Uma skill helper também pode indicar o
  próprio modelo.

As skills seguem os mesmos dois tipos. A maioria é um conjunto de instruções que o agente
principal carrega (`load_skill`) e executa ele mesmo; uma skill marcada com `role: helper`
roda como helper.

**Qual modelo roda, e de onde ele vem.** O modelo do chat é resolvido nesta ordem: o
modelo escolhido para o **chat** (`/model`), senão o padrão do **projeto**
(`/set-main-model`), senão o **padrão global** do catálogo (escolhido no `/connect`). Tudo o
que trabalha para o chat usa esse mesmo modelo: a busca na web, a análise de imagens, os
títulos dos chats e os subagentes. Os helpers e os times usam o modelo worker
(`/set-worker-model`), que, se não definido, é o do chat.

Só quando nenhum desses três indica um modelo o OpalaBot lê um arquivo `agents.yaml` (o do
projeto, depois o da pasta de dados do OpalaBot) ou a variável de ambiente `OPALABOTCLI_MODEL`.
Esse é um último recurso, e nunca é silencioso: um aviso mostra o modelo e o arquivo de onde ele
veio. **Não existe modelo embutido**: se nada estiver configurado em lugar nenhum, o recurso
para com uma mensagem dizendo onde escolher um.

Ao cadastrar um modelo no catálogo você pode declarar capacidades:

- **`supports_thinking`** — o modelo aceita um parâmetro de raciocínio (thinking). O
  OpalaBot só envia `think` quando isso está ativado. O raciocínio vem ligado por padrão
  para o orquestrador e desligado para os workers, porque um worker preso num laço de
  raciocínio trava uma chamada de ferramenta, enquanto o raciocínio do orquestrador fica
  visível e é útil para você. Para um modelo `ollama/` com thinking ativado, o OpalaBot
  passa a usar `ollama_chat/` internamente para que o raciocínio possa ser transmitido
  nativamente.
- **Suporte a ferramentas** — não é uma configuração: pertence ao modelo do jeito que está
  instalado. O agente age por meio de ferramentas, e o Ollama recusa as requisições dele com
  `does not support tools` quando não encontra esse suporte no modelo. O OpalaBot pergunta
  ao Ollama quando você cadastra um modelo e avisa. Para conferir por conta própria, rode
  `ollama show <modelo>`: `tools` deve aparecer em *Capabilities*. Um modelo sem isso ainda
  serve para conversar, sem nenhuma funcionalidade (`/features none`) e fora do modo
  plan. Se `ollama show` der erro, esse Ollama não consegue ler o arquivo do modelo
  (alguns modelos muito quantizados exigem um llama.cpp modificado) e ele não vai rodar ali de
  jeito nenhum: sirva-o com o programa que a página dele pede e cadastre esse servidor como
  conexão compatível com OpenAI.
- **`requires_single_system_message`** — alguns templates de chat rejeitam uma
  requisição com mais de uma mensagem `system`, com o erro `system message must be at
  the beginning`. Isso depende do modelo, não do servidor: acontece tanto com modelos
  servidos pelo Ollama (observado com o qwen3.8) quanto com as mesmas famílias servidas
  por um endpoint compatível com OpenAI (vLLM/NIM). Ative essa opção para um modelo
  assim e o OpalaBot passa a unir todas as mensagens de sistema em uma única mensagem
  inicial — só para ele, seja qual for o provedor.
- **Funcionalidades** (`/features`, o campo `prompt_features`) — o que o agente principal pode
  fazer com este modelo, em grupos: veja *Quais ferramentas e funcionalidades estão
  disponíveis?* Cada grupo traz suas ferramentas e o texto de prompt que as descreve, e nada
  mais. **Um modelo novo começa com
  busca na web, comandos e perguntar a você**; acrescente o resto conforme o uso. Sem
  nenhuma funcionalidade o modelo só conversa, como no `ollama run` (o modo plan continua
  oferecendo `create_plan`).
- **Perfil de prompt** (`/profile`, o campo `prompt_profile`: `detailed` ou `concise`) — quanto
  o modelo ouve sobre cada funcionalidade escolhida. **Detalhado** envia a orientação completa
  de cada uma: quando usar cada ferramenta, os erros a evitar, exemplos; com todas as
  funcionalidades, é o prompt que os modelos grandes sempre receberam. **Conciso** envia uma
  linha por funcionalidade e deixa as ferramentas se descreverem sozinhas, para modelos pequenos
  ou locais. Veja a janela mínima logo abaixo, e os prós e contras de cada um em *O que são os
  perfis de prompt e qual devo usar?*
- **Trabalho auxiliar** (o campo `orchestrator_policy`: `direct` ou `delegate`) — quanto
  trabalho auxiliar este modelo, **quando for o orquestrador**, passa para os helpers. Em
  `direct` ele mesmo lê e busca, e só chama um helper para um trabalho grande demais para o
  próprio contexto. Em `delegate` ele manda leitura, resumo, extração, condensação de logs e
  pesquisa na web para os helpers por padrão, e reserva o próprio contexto para a sua tarefa.
  Nas duas, o orquestrador faz todas as alterações ele mesmo.
- **`force_vision`** (`/set-model-param force_vision true`, para o projeto) — declara que um
  modelo aceita imagens quando o LiteLLM não o conhece (um llava ou Qwen-VL local, por exemplo).
  Decide se um helper que roda nesse modelo recebe trabalho com imagens.
- **`num_ctx`** — sobreposição opcional da janela de contexto no nível do catálogo para
  este modelo.

Perfil de prompt e trabalho auxiliar são **duas opções independentes**: a primeira diz
quanto texto o modelo lê, a segunda onde acontecem a leitura e a pesquisa. Qualquer
combinação é válida (o trabalho auxiliar só se aplica com a funcionalidade de skills e
helpers).

### Janela de contexto mínima

Cada requisição do agente carrega o prompt e a declaração das ferramentas antes de
qualquer mensagem sua. Isso tem um tamanho fixo, que cresce com as funcionalidades e com o
perfil, e o `num_ctx` do modelo precisa caber nele com folga para a conversa:

| Seleção | Tamanho fixo da requisição (aprox.) | `num_ctx` mínimo |
| --- | --- | --- |
| Nenhuma funcionalidade (só chat) | ~150 tokens (Conciso), ~2 mil (Detalhado) | **4096** |
| Padrão (web, comandos, perguntar), Conciso | ~3,5 mil tokens | **8192** |
| Padrão, Detalhado | ~7 mil tokens | **16384** |
| Todas, Conciso | ~18 mil tokens | **32768** |
| Todas, Detalhado | ~24 mil tokens | **32768** |

⚠️ **Abaixo do mínimo, o agente não funciona direito.** O Ollama corta a requisição pelo
**início** — justamente as instruções e as ferramentas — e o modelo responde sem saber o que
pode fazer; outros provedores recusam a requisição. `/features`, `/profile` e `/num-ctx` avisam
quando a janela está abaixo do mínimo. Lembre que o "Auto" de um Ollama local é 8192: com muitas
funcionalidades, defina o `num_ctx` explicitamente ou escolha menos. Skills ativas, monitores e
conectores aumentam o tamanho fixo.

Em um computador sem GPU o modelo lê o prompt a poucas centenas de tokens por segundo:
~20 mil tokens levam **minutos** antes da primeira palavra, a cada passo do agente,
enquanto uma requisição de ~3,5 mil começa a responder em segundos. É por isso que o mesmo
modelo parece rápido no `ollama run` (que envia só a sua mensagem) e lento no OpalaBot com
todas as funcionalidades.

### Qual combinação usar

O padrão de um modelo novo é Detalhado + funcionalidades padrão + `direct`. Ajuste
conforme os dois modelos do projeto:

| Seu cenário | Perfil e funcionalidades | Trabalho auxiliar |
| --- | --- | --- |
| Modelo pequeno local rodando na CPU | Conciso, poucas funcionalidades | — |
| Um modelo só para conversar | Qualquer perfil, nenhuma funcionalidade | — |
| Modelo pequeno local em tudo (orquestrador e worker), com GPU | Conciso, as que você usa | `direct` |
| Modelo grande no orquestrador, pequeno no worker | Detalhado, com skills e helpers | `delegate` |
| Modelo grande nos dois papéis (nuvem) | Detalhado, as que você usa | `direct` |

Por que cada linha:

- **Local na CPU → Conciso, poucas funcionalidades.** O custo de ler um prompt de dezenas
  de milhares de tokens a cada passo domina tudo; com poucas ferramentas e uma linha por
  funcionalidade, o modelo começa a responder em segundos e ainda faz o que você escolheu.
- **Pequeno em tudo → prompt curto, direct.** Um modelo pequeno segue melhor um prompt
  curto, e delegar aqui só troca um modelo pequeno por outro: você paga uma ida e volta a
  mais, mais um helper que começa sem memória nenhuma, sem ganhar capacidade.
- **Grande + pequeno → Detalhado, delegate.** É onde os helpers compensam. O modelo
  grande reserva o próprio contexto — o caro, e o que você quer preservar ao longo da
  conversa — para a sua tarefa, enquanto a leitura volumosa e a pesquisa gastam os tokens
  do modelo pequeno. O modelo grande continua fazendo todas as alterações.
- **Grande em tudo → Detalhado, direct.** Contexto sobra e a qualidade não é o
  gargalo; menos idas e voltas significa resposta mais rápida.

Como o orquestrador faz todas as alterações, um orquestrador pequeno com um worker grande
não passa mais a edição para o modelo mais forte: coloque o modelo mais forte no
orquestrador. `delegate` custa uma chamada de modelo a mais por trabalho auxiliar; se as
respostas parecerem lentas, é a primeira opção a rever.

O trabalho auxiliar é definido com `/models set <id> policy=delegate` (ou `direct`).

## prompt-profiles :: O que são os perfis de prompt e qual devo usar?

Cada modelo do catálogo tem um **perfil de prompt**: **Detalhado** ou **Conciso**. Ele
decide **quanto o agente ouve** sobre as funcionalidades escolhidas para aquele modelo,
nunca **o que ele pode fazer**. As ferramentas são as mesmas nos dois: uma funcionalidade
escolhida está disponível em qualquer perfil, e uma que você não escolheu fica de fora nos
dois. As regras que o agente segue também são as mesmas; só muda o tamanho da explicação.

A escolha é feita com `/profile concise` ou `/profile detailed`, para o modelo deste chat, ou
pedindo ao agente. Um modelo novo começa em **Detalhado**.

### O que cada perfil envia

**Detalhado** envia, para cada funcionalidade escolhida, a orientação completa: quando
usar cada ferramenta e quando não usar, os erros a evitar (preferir editar a reescrever um
arquivo, rodar os testes antes de relatar, nunca chutar números de linha…) e
exemplos. Também envia as instruções completas do modo atual (plano, edição, auto) e a
regra completa da busca na web. Com todas as funcionalidades, é o prompt que os modelos
grandes sempre receberam.

**Conciso** envia **uma linha por funcionalidade escolhida** e deixa cada ferramenta se
descrever pela própria declaração, que o modelo recebe nos dois perfis. As instruções do
modo também são curtas.

A escolha é **por modelo**, então cada papel segue o perfil do seu modelo: um orquestrador
grande em Detalhado pode chamar helpers que rodam num modelo pequeno em Conciso, no mesmo
turno. Um helper em Conciso também recebe a versão curta de uma skill de helper quando a
skill traz uma.

### Detalhado: prós e contras

✅ **Prós**

- O agente escolhe a ferramenta certa com mais frequência e segue as regras com mais
  confiabilidade, porque ouviu quando e por que usar cada uma, não só como.
- Menos passos desperdiçados: menos chamadas com argumentos errados, menos tentativas
  repetidas, menos edições que sobrescrevem um arquivo inteiro.
- Tira o máximo dos modelos grandes, que aproveitam bem a orientação a mais.

❌ **Contras**

- Um prompt maior em **toda** requisição (com as funcionalidades padrão, cerca de 7 mil
  tokens contra cerca de 3,5 mil no Conciso; com todas, cerca de 24 mil contra cerca de
  18 mil).
- Exige uma janela de contexto maior: **16384** com as funcionalidades padrão, onde o
  Conciso funciona com **8192**.
- Mais lento e mais caro: cada passo do agente lê o prompt inteiro de novo. Num modelo
  hospedado, custa mais tokens de entrada; num modelo local, atrasa cada resposta.

### Conciso: prós e contras

✅ **Prós**

- Um prompt bem menor, que cabe em janelas de contexto menores e deixa mais espaço para a
  conversa e os seus arquivos.
- Muito mais rápido em modelos locais: num computador sem GPU, ler ~20 mil tokens leva
  **minutos** antes da primeira palavra, a cada passo, enquanto ~3,5 mil começa a responder
  em segundos.
- Mais barato por requisição em provedores pagos.
- Modelos pequenos muitas vezes seguem melhor um prompt curto do que um longo que não
  conseguem manter em atenção.

❌ **Contras**

- Menos orientação: um modelo menor pode usar mal uma ferramenta, chamá-la com argumentos
  errados, esquecer um passo (rodar os testes depois de uma mudança, por exemplo) ou
  pular uma regra que ouviu em uma linha só.
- Um modelo grande abre mão de parte da qualidade por uma economia de que raramente
  precisa.

### Qual usar

| Seu modelo | Perfil |
| --- | --- |
| Modelo grande hospedado (Claude, GPT, Gemini, modelos abertos grandes na nuvem) | **Detalhado** |
| Modelo local com GPU e folga na janela de contexto | **Detalhado** se couber na janela mínima, senão **Conciso** |
| Modelo local pequeno, ou qualquer modelo na CPU | **Conciso**, com poucas funcionalidades |
| Modelo de helper (worker) para trabalhos pequenos | **Conciso** costuma bastar |

Sinais de que você deve **mudar para Conciso** (ou escolher menos funcionalidades): um aviso diz
que a janela de contexto está abaixo do mínimo; a primeira palavra demora muito a cada passo; o
Ollama registra `truncating input prompt`; o agente age como se não conhecesse as próprias
ferramentas, que é o que acontece quando as instruções são cortadas pelo início.

Sinais de que você deve **mudar para Detalhado**: o agente chama a ferramenta errada,
repete chamadas com argumentos inválidos, reescreve arquivos inteiros em vez de editá-los
ou pula etapas — e a janela do modelo comporta o mínimo do Detalhado.

Perfil e funcionalidades se somam: a economia mais eficaz numa máquina lenta é **Conciso e
só as funcionalidades que você usa**. A tabela de janelas mínimas está em *Orquestrador,
worker e capacidades do modelo*.

## settings :: Quais configurações eu devo usar?

**Janela de contexto (`/num-ctx`)** — a configuração mais importante para modelos locais. O
número que você define é o limite real, seja o que for que o modelo anuncie. Dimensione pela
sua VRAM (veja *Dicas para modelos locais (Ollama)*) e nunca abaixo do mínimo do perfil e das
funcionalidades do modelo (veja *Orquestrador, worker e capacidades do modelo*): o `/num-ctx`
avisa quando fica abaixo.

**Modo (`/mode`)** — **auto** para o dia a dia, **plan** para ver o que o agente pretende antes
que ele toque em algo, **edit** para aprovar cada alteração.

**Funcionalidades (`/features`)** — ligue só o que você usa. Cada grupo acrescenta suas
ferramentas a toda requisição, e cada skill ativa também pesa.

**Raciocínio (`/thinking`, `/effort`)** — deixe desligado, a menos que a documentação do modelo
confirme o suporte. Se um modelo local de raciocínio às vezes deixa a resposta em branco, rode
`/set-model-param empty_response_reasoning_fallback true`.

**Chamadas repetidas (`loop_detection_limit`, padrão `3`)** — diminua se um modelo pequeno
costuma ficar em laço; aumente só para um trabalho que repete de propósito.

**Geração de imagens (`/image-gen`)** — `/image-gen model <id>` escolhe o modelo que desenha, e
`size` e `folder` definem os padrões. O modelo precisa estar marcado como capaz de gerar imagens
(`/models set <id> supports_image_generation=true`), e o modelo do chat precisa da
funcionalidade `images` (`/features +images`).

**Sandbox Docker (`/sandbox`)** — veja *O que é o sandbox Docker e como ele funciona?*

**Hooks** — ficam no arquivo `~/.opalabotcli/hooks.json`: veja *Como uso plugins e hooks?*

## self-config :: O OpalaBot consegue se configurar sozinho?

Sim. O OpalaBot tem uma espécie de **"consciência de si mesmo"**: o assistente sabe como ele
próprio está configurado e pode mudar essa configuração quando você pede. Não é preciso
decorar comandos: basta dizer o que você
quer, por exemplo:

- "Cadastre o DeepSeek V4.1 Flash na minha conexão do OpenCode Go."
- "Crie uma conexão com a OpenAI e registre o gpt-4o-mini."
- "Use o glm-5.3 como modelo principal deste chat."
- "Coloque o qwen3:32b como modelo dos helpers em todo o projeto."
- "Aumente a janela de contexto do gemma4 para 65000 tokens."
- "Remova o modelo X do catálogo."
- "Conecte o servidor MCP do GitHub." / "Adicione o conector do Notion." / "Desligue o conector
  Fetch."

### O que o assistente consegue fazer

- **Consultar** o catálogo: as conexões de provedor (ele só vê *se* há uma chave de API,
  nunca a chave), os modelos cadastrados com suas configurações, o modelo padrão global e
  os modelos que este chat usa (principal, worker e time), dizendo de onde vem cada
  escolha.
- **Cadastrar, editar e remover conexões de provedor**: rótulo, provedor (o slug do
  LiteLLM, como `openai`, `anthropic`, `openrouter`, `ollama`) e URL base. Um serviço
  compatível com a API da OpenAI usa `provider=openai` com a URL base dele.
- **Pedir a sua chave de API** para uma conexão, ou trocá-la (veja abaixo como).
- **Cadastrar, editar e remover modelos** do catálogo: nome, janela de contexto
  (`num_ctx`), suporte a raciocínio, perfil de prompt, política de helpers, temperatura e
  os demais campos de *Orquestrador, worker e capacidades do modelo*.
- **Trocar o modelo em uso**: o principal (o próprio assistente), o worker (os helpers) ou
  o do time, só **neste chat** ou como **padrão do projeto**.

- **Configurar conectores MCP** (com a funcionalidade `connector_setup`): listar os conectores e
  os prontos, adicionar um pronto ou um servidor próprio (uma URL, ou um comando local),
  conectá-lo, escolher quais ferramentas dele o assistente pode usar, desligá-lo ou removê-lo.
  Tokens e outros segredos são pedidos no mesmo campo de senha das chaves de API. O assistente
  não muda a **política de aprovação** de um conector (sempre perguntar / seguir o modo) nem
  aponta um conector existente para outro servidor: isso fica com você (`/connectors approval`).
  Um conector que ele adiciona sempre pergunta antes de cada chamada. As ferramentas de um
  conector novo chegam ao assistente a partir da sua próxima mensagem. Veja *Como conecto
  serviços externos (conectores MCP)?*

Uma conexão que ainda tem modelos não é removida: o assistente remove os modelos antes, se
você pedir.

### Quando o assistente diz que uma funcionalidade está desligada

O que o assistente pode fazer é escolhido **por modelo**, com `/features`. Mudar o catálogo
exige `catalog`, que os modelos configurados pelo `/quickstart` e pelo `/connect` já têm;
conectores exigem `connector_setup`. Se você pede algo para o qual o modelo não tem
ferramenta, um modelo no perfil **Detalhado** diz qual funcionalidade falta. Ligue-a
(`/features +connector_setup`), repita o pedido, e funciona. O perfil **Conciso** não envia
essa dica; com ele, confira `/features` por conta própria.

### Sua chave de API nunca passa pelo assistente

Quando uma conexão precisa de chave, o OpalaBot abre um **campo de senha** só para você:
a digitação não aparece. A chave vai direto para o catálogo na sua máquina:
não aparece no chat nem no histórico, não fica no log e **não é enviada ao provedor do
modelo de IA**. O assistente fica sabendo apenas se você informou uma chave ou não.

Por isso, **nunca cole uma chave de API no chat**: o que você digita no chat vai para o
modelo de IA. Se o assistente pedir a chave na conversa, recuse e peça que ele use o
campo de senha.

### Você aprova cada alteração

O catálogo é compartilhado por todos os projetos e guarda credenciais, por isso **toda
alteração pede a sua confirmação, inclusive no modo auto**. A pergunta descreve a
alteração exata (por exemplo, o nome do modelo, a conexão e os campos), e você responde
*sim*, *não* ou *sempre* (com *sempre*, o assistente deixa de perguntar por aquele mesmo
tipo de alteração). Consultar o catálogo não pede confirmação.

Um campo desconhecido ou digitado errado é recusado antes de qualquer pergunta, em vez de
virar uma configuração que não faz nada.

### E no modo plan?

No modo **plan** nada é alterado. O assistente coloca as alterações no plano que propõe;
quando você aprova o plano, ele as executa, ainda pedindo a confirmação de cada uma. Para
ele agir direto, use o modo **auto** (o padrão de um projeto novo) ou **edit**.

### Quando a mudança vale

- Uma troca de modelo vale **a partir da sua próxima mensagem**: a resposta em andamento
  termina no modelo atual.
- Um modelo escolhido **para este chat** vale só nele. Um modelo escolhido como **padrão
  do projeto** vale para os chats que não escolheram um modelo próprio: se este chat tem
  o seu, o assistente avisa que é ele que continua valendo aqui.

### Bom saber

- O assistente precisa do **nome do modelo exatamente como o provedor o escreve**. Se não
  souber, ele pode pesquisar na web; confira o nome na página do provedor quando houver
  dúvida.
- Ele não cria contas nem obtém chaves de API: isso é com você, no site do provedor.
- Só o assistente principal tem esse poder. Helpers e membros de times não alteram o
  catálogo.
- Tudo o que o assistente faz aqui você também pode fazer à mão: veja *Como cadastro um
  provedor e um modelo?*

## local-models :: Dicas para modelos locais (Ollama)

Rodar localmente é gratuito e privado, e funciona bem quando você respeita os limites.

- **Ollama 0.30.5 ou mais recente.** Versões anteriores não suportam chamadas de
  ferramenta corretamente, e é por meio delas que o assistente lê e edita seus arquivos.
- **Escolha um modelo que realmente suporte tool calling.** Um modelo sem isso conversa,
  mas não consegue fazer nada no seu projeto. Qwen2.5-Coder e famílias equivalentes com
  suporte a ferramentas são a escolha segura.
- **Dimensione o `num_ctx` pela sua VRAM, não pela ambição.** Um contexto que não cabe na
  VRAM transborda para a RAM do sistema e o modelo fica inutilizavelmente lento. Pontos
  de partida aproximados: ~8 GB de VRAM → modelo de 7B com contexto de 8K–16K; ~12–16 GB
  → modelo de 7B–14B com 16K–32K; menos de 6 GB → modelo de 3B, e encare isso como uma
  forma de conhecer o OpalaBot, não de fazer trabalho de verdade.
- ⚠️ **Respeite a janela mínima do modelo.** Com todas as funcionalidades ele precisa de
  `num_ctx` ≥ 32768; abaixo do mínimo o Ollama corta as instruções e as ferramentas do
  início da requisição. Se a sua VRAM (ou RAM) só comporta 8K–16K, use o perfil Conciso e
  poucas funcionalidades (o padrão Conciso pede 8192).
- **Sem GPU, ou com um modelo de poucos bilhões de parâmetros, use o perfil Conciso com
  poucas funcionalidades.** Na CPU, o prompt com ~50 ferramentas leva minutos para ser lido
  a cada passo; com o padrão em Conciso a requisição tem ~3,5 mil tokens e o modelo responde
  em segundos — perto do que você vê no `ollama run`.
- **Use um modelo worker menor que o orquestrador.** Workers são executores de
  ferramentas; não precisam da qualidade de raciocínio que você quer no chat.
- **Com modelos pequenos nos dois papéis e GPU, use o perfil Conciso e trabalho auxiliar
  `direct`.** O prompt curto é mais fácil de seguir, e delegar entre dois modelos pequenos
  acrescenta uma ida e volta sem acrescentar capacidade. Se o orquestrador for um modelo grande
  e o worker pequeno, a recomendação se inverte: Detalhado + `delegate`. Veja a tabela no tópico
  sobre modelos.
- **Mantenha o thinking desligado nos workers.** Um modelo local de raciocínio, diante de
  uma entrada complexa, pode ficar em laço por muito tempo dentro de uma chamada de
  ferramenta.
- **Rode `/set-model-param empty_response_reasoning_fallback true`** se o seu modelo local de
  raciocínio escrever a resposta no canal de pensamento em vez do canal de resposta visível.
- **Mantenha poucas skills ativas.** Cada uma custa contexto em todos os turnos.
- **Seja realista.** Modelos locais pequenos são ótimos para edições curtas, formatação e
  comandos simples. Eles sofrem com documentos longos, grandes volumes de dados
  e refatorações de vários passos — que é o assunto do tópico sobre modelos em nuvem.

## cloud-for-big-data :: Quando devo usar modelos em nuvem?

**Quando o seu problema envolve grande quantidade de dados, use um modelo em nuvem.**
Este é o conselho mais útil de todo este guia.

Documentos grandes, logs longos, bases de dados extensas, refatorações do projeto inteiro
e tarefas longas de vários passos exigem uma janela de contexto grande e um modelo que
acerte as chamadas de ferramenta de primeira. Um modelo local pequeno nessa situação vai
encher a janela, começar a descartar a conversa, produzir chamadas de ferramenta
malformadas e consumir muito mais do seu tempo do que a chamada de API teria custado.

Duas boas opções, ambas pelo `/connect` ou pelo `/providers add`:

- **Ollama Cloud** — o mesmo Ollama que você já conhece, com os modelos rodando na
  infraestrutura deles. Cadastre uma conexão com provedor `ollama`, URL base
  `https://ollama.com` e a sua chave; os nomes dos modelos trazem o sufixo `:cloud`. O
  OpalaBot reconhece esses ids e aplica uma janela de 65K por padrão. É o menor degrau se
  você já usa o Ollama local.
- **Provedores de API** — o **OpenRouter** dá uma única chave e uma única conexão para
  modelos de vários fabricantes, o que facilita trocar de modelo sem recadastrar
  credenciais (slug de provedor `openrouter`, URL base `https://openrouter.ai/api/v1`).
  Gemini, OpenAI, Anthropic, Mistral, Groq e Together AI também são suportados
  diretamente.

Um híbrido prático que funciona bem: mantenha um modelo local como **worker** para os
passos mecânicos baratos e use um modelo em nuvem como **orquestrador** para o
raciocínio. `/set-worker-model` define o primeiro e `/model`, o segundo.

## context :: Como funciona a janela de contexto aqui?

`/cost` (também `/context`) mostra quanto da janela está ocupado, e a linha de status mostra
isso enquanto você digita. O número é o que o provedor cobrou pela última requisição, não um
palpite, medido contra o `num_ctx`, que é o limite real.

- **Quando ela enche, a conversa é resumida.** Acima de 80% (`auto_compact_threshold`), o
  agente escreve um resumo detalhado — pedidos, arquivos, decisões, trabalho pendente — e segue
  a partir dele. As mensagens continuam no chat. `/compact` faz isso quando você quiser, e
  `/compact foque nos testes que falham` diz o que importa.
- **`read_file` recusa um arquivo que não cabe** no que resta, e diz ao agente como lê-lo em
  partes. Uma leitura grande demais empurraria as instruções para fora da janela.
- **`read_content_pos` lê um arquivo grande em páginas** e avisa quando há mais. A receita
  normal é `search_code` para achar as linhas e depois só aquele trecho.

## chat-memory :: Chats e memória

**Chats** — um projeto guarda muitas conversas, cada uma com histórico e contexto próprios,
então uma longa sessão de depuração não pesa no chat em que você escreve. `/clear` começa um
novo e mantém os outros; `/resume` reabre um; `/chat` lista todos; `/rename` dá nome ao atual;
`/history` o mostra.

**Memória** — com a funcionalidade `memory` (`/features +memory`), o agente guarda fatos que
valem ser lembrados e pode pesquisar as conversas anteriores do projeto. Ele mesmo os escreve;
você não precisa gerenciar isso.

**Apagar** — `/clear_chat` esvazia o chat atual, inclusive a memória dele. `/clear_project_data`
apaga a memória do projeto e **todos** os chats, e pergunta antes.

**Mensagens durante um turno** — o que você digita enquanto o agente trabalha chega a ele no
próximo passo, então dá para corrigi-lo sem interromper.

## undo :: Como desfaço o que o agente fez?

`/undo` volta atrás na última alteração. O OpalaBot salva um checkpoint do projeto antes e
depois de cada turno que altera arquivos, num repositório Git só dele
(`.opalabotcli/.shadowgit`), separado do seu: seus commits, branches e histórico nunca são
tocados, e o projeto nem precisa usar Git.

- `/checkpoints` lista os checkpoints; `/restoreckp <id>` leva o projeto de volta a um deles.
- `/commit <mensagem>` salva um checkpoint agora, com nome.
- `/removechk <id>` remove um.

⚠️ **`/undo` e `/restoreckp` devolvem o projeto inteiro ao estado anterior.** O que você editou à
mão depois do último checkpoint se perde junto. Se tiver alterações suas a preservar, rode
`/commit <mensagem>` antes, e use `/restoreckp` no checkpoint que você quer.

Arquivos que o seu `.gitignore` exclui ficam fora dos checkpoints. Também fica fora o que um
comando fez além do projeto: pacotes instalados, bancos de dados, um `git push`.

## tools-features :: Quais ferramentas e funcionalidades estão disponíveis?

O que o agente pode fazer é escolhido por modelo, em grupos. `/features` mostra os grupos, e
`/features +read +write` liga alguns. Um modelo novo começa com `web`, `commands` e `ask`.

| Grupo | O que traz |
|---|---|
| `web` | Pesquisar na web e ler páginas |
| `memory` | Lembrar fatos, pesquisar conversas anteriores |
| `read` | Ler e buscar arquivos |
| `write` | Criar e editar arquivos, pelo trecho exato em vez do arquivo inteiro |
| `commands` | Rodar comandos e scripts Python, também em segundo plano |
| `documents` | Criar arquivos do Word (`.docx`) e do PowerPoint (`.pptx`) |
| `images` | Olhar imagens, e gerá-las (veja *Quais configurações eu devo usar?*) |
| `skills` | Skills e helpers |
| `agents` | Subagentes, e times (experimental) |
| `monitors` | Monitores em segundo plano (experimental) |
| `connectors` | Ferramentas dos servidores MCP que você conectou |
| `connector_setup` | Configurar conectores para você |
| `catalog` | Cadastrar provedores e modelos para você |
| `ask` | Fazer a você uma pergunta com opções para escolher |
| `tasks` | Manter uma lista de tarefas visível em trabalhos longos |

Algumas têm um tópico próprio:

- **Agentes Monitores (Experimental)** — *O que são os agentes monitores e como usá-los?*
- **Times de Agentes (Experimental)** — *Como crio um time de agentes (brainstorms, ciclos de
  revisão)?*
- **Sandbox Docker (Experimental)** — *O que é o sandbox Docker e como ele funciona?*
- **Conectores (MCP)** — *Como conecto serviços externos (conectores MCP)?*

A pesquisa na web consulta buscadores e, quando eles falham, o próprio modelo do chat.
`/web-search` a liga ou desliga, e escolhe os buscadores, só o modelo ou uma ferramenta de um
servidor MCP.

## asset-store :: Como funcionam as skills, e onde consigo mais?

Uma **skill** é uma pasta com instruções em Markdown, e às vezes scripts, que ensina ao agente
um trabalho especializado.

- **Conseguir uma** — `/list_assets skill` lista as que vêm com o OpalaBot, e
  `/load_asset skill <nome>` instala uma no projeto (`.opalabotcli/skills/<nome>/`), com as
  skills de que ela precisa.
- **Ligar** — `/addskill <nome>` ativa a skill neste projeto, e `/rmskill <nome>` desativa.
  `/skills` lista todas, com as ativas marcadas; `/lsskills`, só as ativas.
- **Rodar** — o agente escolhe uma skill sozinho quando o seu pedido combina com a descrição
  dela, ou você digita `/<nome>` seguido do que ela deve trabalhar (`/grill-with-docs meu
  plano`). Algumas só rodam quando você as digita.
- **Escrever a sua** — uma pasta com um `SKILL.md` em `.opalabotcli/skills/`. A cópia do projeto
  é usada no lugar de uma skill de mesmo nome que vem com o OpalaBot.

O agente precisa da funcionalidade `skills` (`/features +skills`). Cada skill ativa acrescenta
a descrição dela a toda requisição, então ative só o que você usa. Skills também podem vir num
plugin: veja *Como uso plugins e hooks?*

## skill-pack :: Como uso as skills de engenharia (grill-with-docs, tdd, code-review…)?

O OpalaBot traz um pacote de 26 skills para planejar e construir software, adaptadas
das skills de Matt Pocock (licença MIT). Elas levam você de uma ideia até código testado
e revisado, em passos pequenos e deliberados.

### Instalando

`/load_asset skill grill-with-docs` instala a skill e o que ela precisa; depois ative cada uma
com `/addskill` (aqui: `grilling`, `domain-modeling`, `grill-with-docs`).

As skills instaladas ficam em `<projeto>/.opalabotcli/skills/`. `/skills` lista todas.

### Rodando uma skill

Digite `/`, escolha a skill e escreva depois do nome o que ela deve trabalhar:

```
/grill-with-docs quero exportar os chats para PDF
```

A linha que você digitou fica no chat; o agente recebe as instruções da skill junto com
o seu texto. Algumas skills (as que *conduzem* um fluxo, como `grill-with-docs`,
`to-spec` ou `implement`) rodam **só** quando você as digita. Outras (`tdd`,
`code-review`, `diagnosing-bugs`, `prototype`, `research`…) também podem ser escolhidas
pelo próprio agente quando o pedido combina, e os fluxos acima as carregam no caminho.

Se não souber qual usar, rode **`/which-skill o que você quer fazer`**: ela indica o
fluxo e avisa quais skills ainda faltam instalar.

### O fluxo principal: ideia → código entregue

1. **`/grill-with-docs <ideia>`** — uma entrevista em rodadas. Cada rodada traz
   perguntas numeradas com uma resposta recomendada (➡️); responda todas de uma vez
   ("1 sim, 2 não, prefiro X"). O agente procura sozinho os fatos no código e na web e só
   pergunta a você o que é decisão. No caminho, registra os termos do projeto no
   `GLOSSARY.md` e oferece registrar decisões difíceis de reverter como ADRs em
   `docs/adr/`. Termina quando não sobra pergunta e confirma com você antes de agir.
2. **`/to-spec`** — transforma a conversa numa especificação (sem novas perguntas).
3. **`/to-tickets`** — divide em tickets pequenos, cada um dizendo quais o bloqueiam.
4. **`/implement`** — constrói com testes primeiro (`tdd`) e fecha com uma revisão em
   dois eixos (`code-review`: os padrões do projeto e a especificação), depois faz o
   commit.
5. **`/retro`** — ao final, sugere melhorias no ambiente do agente (verificações,
   `AGENTS.md`, padrões de código).

Mantenha os passos 1–3 **no mesmo chat**, para a especificação e os tickets partirem do
mesmo raciocínio. Antes do primeiro `/to-spec`, rode uma vez
**`/setup-engineering-skills`**: ela pergunta onde ficam os tickets (GitHub, GitLab ou
arquivos locais em `.scratch/`) e registra isso em `docs/agents/` e no `AGENTS.md`.

### As outras skills

- **Entrevistas:** `/grill-me` (a mesma entrevista, sem gravar arquivos), `grilling` (a
  rotina de entrevista que as outras usam), `/to-questionnaire` (um questionário para
  quem sabe o que você não sabe), `/wait-what` (reexplica a última mensagem com
  palavras simples).
- **Construir e corrigir:** `tdd`, `diagnosing-bugs` (bugs difíceis: primeiro monta uma
  reprodução que falha, depois corrige com um teste de regressão), `code-review`,
  `prototype` (código descartável que responde a uma dúvida de design), `pr` (o formato
  da descrição de um pull request), `wizard` (um script que guia *você* pelos passos que
  só uma pessoa pode fazer, como criar chaves de API).
- **Planejar trabalho grande:** `/wayfinder` (um mapa de tickets de decisão para
  trabalho grande demais para uma sessão), `/triage` (organiza issues que chegam e
  escreve briefings que um agente consegue executar), `/improve-codebase-architecture`
  (um relatório visual de oportunidades de refatoração).
- **Conhecimento:** `research` (lê fontes primárias em segundo plano e salva uma nota
  com citações), `domain-modeling` (o glossário e os ADRs), `codebase-design`
  (vocabulário para projetar módulos), `/teach` (aprender um assunto ao longo de várias
  sessões), `/handoff` (um resumo para outra sessão ou outro agente),
  `writing-for-agents` (como escrever skills e o `AGENTS.md`).

### Bom saber

- O **`AGENTS.md`** na raiz do projeto é lido pelo agente a cada turno: coloque nele as
  instruções permanentes do projeto (como rodar os testes, convenções).
- Várias skills iniciam **subagentes**: agentes auxiliares que só leem (arquivos, Git, a
  web) e devolvem um relatório, vários ao mesmo tempo. Eles nunca alteram seus arquivos;
  o log de atividade os mostra como `subagent:…`.
- Quando um fluxo diz para começar do zero, abra um **novo chat** (`/clear`, ou
  `/chat new <nome>`); os chats anteriores
  continuam. **Não** use `/clear_project_data`: ele apaga todos os chats do projeto.
- Se uma skill responder "installed but not active", ative-a com `/addskill <nome>`.

## local-skills :: Quais skills combinam com modelos locais pequenos?

Skills são arquivos markdown de instruções que ensinam ao assistente uma tarefa especializada. A
maioria são instruções que o assistente carrega e segue ele mesmo; algumas
(`log-table-condenser`, `staged-reader`, `elementary-ops`, `web-search`) são helpers para os
quais ele passa um trabalho auxiliar com `run_skill`, que cria um agente novo e sem memória que
devolve o que encontrou. Para um modelo local pequeno, prefira skills que transformem um
trabalho grande em um **script**, e não em uma conversa longa:

- **`command-line`** — a mais útil de todas. Comandos de terminal, scripts de build,
  trechos de Python, operações em lote sobre arquivos. Quando a tarefa é grande, um
  modelo pequeno se sai muito melhor escrevendo um script Python de dez linhas e
  executando-o do que raciocinando sobre os dados.
- **`log-table-condenser`** — para logs e tabelas grandes (`.jsonl`, `.csv`, `.tsv`,
  `.log`). Ela processa e condensa o arquivo em fluxo, em vez de carregá-lo na janela de
  contexto. Use sempre que um arquivo de dados tiver mais que algumas centenas de linhas.

Regras práticas para modelos pequenos:

- ative duas ou três skills, não todas;
- prefira edições cirúrgicas (`search_code` → `read_content_pos` → `edit_file` ou
  `replace_content_range`) a pedir um arquivo inteiro reescrito — um JSON de chamada de
  ferramenta muito longo é truncado pelo limite de saída;
- se a mesma skill falhar duas vezes seguidas, pare e mude de abordagem; o OpalaBot
  detecta isso e orienta o assistente a parar de redelegar.

## docker-sandbox :: O que é o sandbox Docker e como ele funciona?

> **IMPORTANTE: O sandbox Docker é atualmente um recurso EXPERIMENTAL.** Ele vem desligado e é
> para quem quer que os comandos do agente rodem dentro de um contêiner, em vez de diretamente
> na máquina.

Com ele ligado, os comandos e scripts Python do agente, e os dos helpers, rodam dentro de um
contêiner Docker. Os seus próprios comandos `!` continuam rodando na sua máquina.

- **O que fica isolado** — os processos que o agente inicia. A pasta do projeto é montada com
  leitura e escrita em `/workspace`, e as ferramentas de arquivo do agente a editam na sua
  máquina como antes, então o sandbox não protege a pasta do projeto em si.
- **Seus arquivos continuam seus** — no Linux, os comandos rodam com o seu usuário, e os
  arquivos que eles criam pertencem a você.
- **Ele persiste** — há um contêiner por projeto (`opalabot-sandbox-<hash>`). Pacotes instalados
  com `pip` ficam até ele ser recriado; execute-os com `python3 -m <ferramenta>`. Pacotes do
  sistema (`apt-get`) exigem uma imagem que já os tenha.
- **Skills** fora do projeto são montadas somente leitura, e os scripts delas continuam
  funcionando. Outros scripts fora do projeto são recusados: copie-os para ele antes.

### Como ligar

`/sandbox on` liga para todos os projetos, e `/sandbox off` desliga. `/sandbox` mostra as
configurações e se o Docker está pronto. Baixe a imagem com `/sandbox pull`, porque o sandbox
nunca faz isso no meio de um comando.

`/sandbox image <nome>` troca a imagem (o padrão é `python:3.12-slim`), e
`/sandbox network none` corta a internet (`bridge` a devolve). Trocar qualquer uma das duas
recria o contêiner no próximo comando; `/sandbox recreate` faz isso à mão. Um contêiner recriado
perde o que foi instalado nele.

### Requisitos

- **Linux** — o Docker Engine rodando, e o seu usuário no grupo `docker`
  (`sudo usermod -aG docker $USER`), o que só passa a valer em uma nova sessão de login.
- **Windows e macOS** — o Docker Desktop rodando.

## monitors :: O que são os agentes monitores e como usá-los?

> **IMPORTANTE: Os agentes monitores são atualmente um recurso EXPERIMENTAL.** Eles
> funcionam no Linux (testados no Ubuntu/GNOME), mas as integrações com Windows e macOS
> (notificações, início no login) ainda não foram testadas em máquinas reais, e um
> despertar que retoma uma tarefa com um modelo real ainda não foi verificado de ponta a
> ponta. Espere arestas, acompanhe o que seus monitores fazem e relate problemas.

Um **monitor** observa algo em segundo plano e age quando uma condição é atendida: mostra
uma **notificação na área de trabalho**, **acorda um chat** para o assistente continuar
uma tarefa, ou os dois. Os monitores continuam rodando com o OpalaBot fechado.

### Duas formas de usar

- **Pedir para ser avisado** — basta dizer no chat: *"me avise sempre que o dólar subir
  mais de 10 centavos em relação ao real"*, *"avise quando esta página mudar"*,
  *"me lembre daqui a duas horas de revisar o capítulo 3"*. O assistente cadastra um
  monitor que notifica você a cada disparo (ou uma única vez, se você pedir um só aviso).
- **Deixar o assistente esperar em vez de ficar consultando** — quando uma tarefa depende
  de algo que termina depois (uma compilação longa, um download, um comando iniciado com
  `run_background_command`), o assistente pode cadastrar um monitor, dizer o que está
  esperando e encerrar o turno. Quando a condição é atendida, o chat é acordado com uma
  mensagem **⏰ Monitor** e o assistente continua de onde parou. Se a espera se esgotar
  (verificações demais ou prazo vencido), o chat é acordado mesmo assim, com o motivo,
  para o assistente decidir se espera mais ou pergunta a você se cancela.

**Qual chat é acordado.** Cada monitor que acorda o assistente faz isso de um de dois jeitos:

- **no chat em que foi criado** (o padrão) — o assistente continua com aquela conversa e
  tudo o que lembra dela. É a escolha certa para esperar uma tarefa.
- **num chat novo a cada vez** — cada despertar abre um chat novo no mesmo projeto
  (chamado *⏰ nome do monitor · data e hora*), e a conversa original fica intacta. Ele
  trabalha em segundo plano, e uma notificação avisa quando termina; `/resume` abre o chat.
  Serve para trabalho recorrente, como *"toda vez que o dólar variar, escreva uma análise
  curta"*.
  O chat novo começa vazio, então as instruções do monitor precisam dizer tudo o que o
  assistente precisa saber.

**Uma vez ou sempre.** Um monitor dispara toda vez que a condição é atendida, a menos que
você peça uma única vez (diga no chat). Se você não
disser nada, um monitor que acorda o chat em que foi criado dispara uma vez (ele está
esperando uma tarefa), e os demais continuam disparando.

Peça com suas palavras (*"…e abra um chat novo a cada vez"*). Se o chat que o monitor deveria
acordar foi apagado, o despertar falha com uma notificação em vez de ir para outro chat.

### O que um monitor pode verificar

- **Endereço web (HTTP)** — lê uma página ou uma API JSON; um caminho JSON como
  `USDBRL.bid` ou uma expressão regular extrai o valor. É a opção barata e confiável para
  cotações e endpoints de status.
- **Comando** — roda um comando na pasta do projeto (dentro do sandbox Docker, quando ele
  está ativado) e olha a saída ou o código de saída.
- **Arquivo** — se um arquivo existe, ou se a data de modificação ou o conteúdo mudou.
- **Temporizador** — nenhuma verificação: simplesmente dispara depois do tempo definido.
- **Pergunta ao modelo** — o modelo worker do projeto responde a uma pergunta, com busca
  na web. Use só quando a condição exige julgamento ("só se a notícia envolver IA"): cada
  verificação é uma chamada ao modelo que gasta tokens, por isso o intervalo mínimo é de
  5 minutos.

As condições incluem *mudar*, *variar* (ex.: ±0,10 desde o último aviso), *maior / menor
que*, *igual a*, *contiver*, *casar com o padrão*, *código de saída for*, *existir / não
existir*. A primeira verificação roda no cadastro: se o endereço não responde ou o caminho
JSON não encontra nada, você recebe o erro na hora, em vez de um monitor que falha em
silêncio.

### Onde ele roda

Os monitores rodam num pequeno serviço em segundo plano, `opalabotcli monitors daemon`, separado
das suas sessões. **Iniciar no login** vem ligado por padrão para seus monitores sobreviverem a
uma reinicialização (um serviço `systemd --user` no Linux, a chave `Run` do usuário no Windows);
`opalabotcli monitors service uninstall` desliga. O serviço para sozinho depois de um tempo
quando não há mais nada para observar.

- **Ícone na bandeja** (opcional) — mostra que o serviço está trabalhando, com um menu para
  pausar os monitores ou encerrar o serviço. Ele precisa do extra `tray`
  (`pipx install --force "opalabotcli[tray] @ git+https://github.com/opalacoderdev/opalabotcli"`)
  e, no GNOME, da extensão AppIndicator. `opalabotcli monitors tray off` o desliga.
- **Notificações** — as nativas: a central de notificações do GNOME/KDE no Linux, toasts
  no Windows, a Central de Notificações no macOS. Para ler o que o
  assistente fez, abra o projeto e escolha o chat com `/resume`.
- **Tudo acontece no chat** — o turno de um monitor trabalha sozinho e nunca abre pergunta
  ou pedido de aprovação fora do seu chat (o novo ou o original, conforme você escolheu).
  Se precisar de algo de você — uma resposta, ou aprovação para uma ação que o modo `edit`
  perguntaria —, ele diz isso na resposta naquele chat, e você responde ali. Nada é aprovado
  por você. Por isso, ao pedir um monitor, dê ao assistente detalhes suficientes (o que
  procurar, onde, como relatar) para ele terminar sem perguntar.
- **Um turno por chat** — enquanto um turno em segundo plano roda num chat, uma nova
  mensagem para esse mesmo chat é recusada até ele terminar.

### Gerenciando os monitores

- **No chat** — peça ao assistente para listar, pausar ou cancelar monitores
  (`list_monitors`, `pause_monitor`, `cancel_monitor`).
- **No terminal** — `opalabotcli monitors list`, `info <id>`, `pause <id>`, `resume <id>`,
  `cancel <id>`, `test <id>`, `daemon --status`, `service status|install|uninstall`, `tray
  status|on|off`, `notify-test`; `/monitors` faz o mesmo dentro de uma sessão.

### Cuidados

- Cadastrar um monitor conta como uma ação: no modo **edit** o assistente pergunta antes
  de criar um, e no modo **plan** ele não pode. Um monitor de comando executa o comando
  repetidamente sem ninguém olhando — leia-o antes de aprovar.
- Um monitor que falha cinco verificações seguidas para e avisa você.
- Se as notificações não aparecem, rode
  `opalabotcli monitors notify-test` e confira `opalabotcli monitors daemon --status`. O
  serviço grava um log em `~/.opalabotcli/monitors/daemon.log`.

## agent-teams :: Como crio um time de agentes (brainstorms, ciclos de revisão)?

> **IMPORTANTE: Os times de agentes são atualmente um recurso EXPERIMENTAL.** Eles foram
> testados apenas com modelos simulados; uma sessão longa com modelos reais, o custo e a
> qualidade entre provedores ainda não foram verificados. Espere arestas, acompanhe o time
> enquanto ele trabalha e relate problemas.

Um **time** é um grupo de agentes que o assistente monta para um problema, **só quando você
pede** no chat. Cada agente tem um **papel** e uma **persona**; eles conversam entre si num
**quadro** compartilhado, sob a coordenação de um deles, até o time chegar ao **consenso** que
você descreveu, os limites acabarem ou você encerrá-lo.

**Exemplos do que pedir:**

- *"Crie uma sessão de brainstorm com três agentes — um filósofo, um antropólogo e um
  cientista cognitivo — coordenados por um cientista da computação, para tecer 10 ideias
  promissoras sobre o futuro das sociedades com IA."*
- *"Monte um ciclo de revisão do `artigo.tex`: um escritor corrige o texto, um revisor relata
  os erros, e um coordenador repete até não restar erro crítico."*

**Como funciona:**

- **Você aprova o time antes.** Antes de qualquer coisa rodar, uma confirmação mostra o
  objetivo, a regra de consenso, cada agente e o que ele pode fazer, o modelo e os limites —
  em todos os modos, inclusive o *auto*, porque muitos agentes em muitas rodadas gastam
  tokens. No modo *plan*, o assistente coloca o time no plano; ele começa depois que você
  aprova o plano e, em seguida, o time.
- **O coordenador guarda a conversa inteira; os membros começam do zero** a cada vez que são
  chamados, sabendo só a persona, o objetivo, a regra de consenso, as instruções do
  coordenador e a parte do quadro que ele mostra.
- **O projeto não muda enquanto o time trabalha.** Os membros leem o projeto; um membro que
  escreve (um membro *draft*, como o escritor) escreve só numa cópia, em
  `.opalabotcli/teams/<id>/work/`. Quando o time termina, o assistente mostra o resultado e
  aplica o que você quiser dele, como aplica qualquer outra alteração.
- **Tudo fica guardado** em `.opalabotcli/teams/<id>/`: a topologia (`spec.json`), o quadro
  (`board.md`, `board.jsonl`) e o resultado (`result.json`).

**Acompanhar e encerrar um time.** O terminal mostra o início do time e o trabalho de cada
agente conforme acontece, e o `board.md` pode ser lido a qualquer momento. O primeiro
**Ctrl+C** enquanto um time trabalha o encerra: o coordenador entrega ao assistente o melhor
resultado que o quadro permite, dizendo o que ficou incompleto. Um segundo Ctrl+C interrompe o
turno.

**Qual modelo o time usa.** Todos os agentes de um time rodam no modelo de time do projeto
(`/set-team-model <id>`; `none` volta ao padrão). Se ficar vazio, os times rodam no modelo do
worker.

**Bom saber:**

- Os limites padrão são 6 rodadas e 24 execuções de membros, e um time tem no máximo 8
  membros além do coordenador.
- Os membros não executam comandos, não fazem perguntas a você, não iniciam outros agentes
  nem analisam imagens.
- No modo *edit*, as escritas de um membro *draft* na cópia ainda pedem sua confirmação.
- Um time existe dentro de um turno do chat.

## connectors :: Como conecto serviços externos (conectores MCP)?

Um **conector** liga o OpalaBot a um serviço externo por meio de um **servidor MCP** (Model
Context Protocol). As ferramentas que o servidor oferece — publicar um post, ler issues,
buscar notas — passam a ser ferramentas que o assistente pode usar no chat.

**Pelo catálogo.** `/connectors presets` lista os prontos, e
`/connectors add-preset <nome>` adiciona um:

- **Notion, Linear, Sentry** — OAuth: adicione, e depois `/connectors connect notion` abre o
  navegador para você entrar.
- **GitHub, X (somente leitura)** — precisam de um token:
  `/connectors add-preset github --bearer <token>` (um personal access token do GitHub, ou o
  bearer token do seu app no X).
- **Documentação do X, Hugging Face, DeepWiki, Context7** — abertos, nada para preencher.
- **Arquivos (uma pasta local), Fetch** — rodam no seu computador; precisam do Node.js (`npx`)
  ou do uv (`uvx`).

**Manualmente**, para qualquer outro servidor:

```
/connectors add docs https://example.com/mcp --oauth        # entra pelo navegador
/connectors add api https://example.com/mcp --bearer <token>
/connectors add local http://127.0.0.1:8000/mcp             # http simples só para localhost
/connectors add-stdio fs -- npx -y @modelcontextprotocol/server-filesystem ~/notas
```

A última forma é um programa que o OpalaBot inicia no seu computador com as suas permissões:
use só comandos em que você confia. Com OAuth, o OpalaBot se registra sozinho quando o serviço
permite; para um que exige um app seu, acrescente `--client-id <id>`.

**Ou peça ao assistente.** Com a funcionalidade `connector_setup`, diga "conecte o servidor MCP
do GitHub" ou "adicione um conector para https://exemplo.com/mcp": ele cadastra e conecta,
pedindo sua aprovação da mudança (um comando local é mostrado por inteiro antes) e qualquer
token num campo de senha. Ele não muda a política de aprovação. Veja *O OpalaBot consegue se
configurar sozinho?*

`/connectors` mostra o estado de cada um, e `/connectors tools <nome>`, as ferramentas dele. Um
servidor pode oferecer centenas: `/connectors tools <nome> createPosts,getUsersMe` mantém só
essas. O modelo do chat precisa da funcionalidade `connectors`.

**Aprovação.** Por padrão (`always`), cada chamada mostra um pedido de aprovação
com os argumentos exatos — o texto de um post, o destinatário de uma mensagem — mesmo no modo
auto. Com `/connectors approval <nome> mode`, as chamadas se comportam como as ferramentas nativas
(auto executa, edit pergunta, plan bloqueia). Turnos de monitores em segundo plano nunca
podem usar um conector em `always`.

### Sua conta do X

O X só aceita login por meio de um app registrado nele e cobra o uso da API do dono do app,
por isso o OpalaBot não traz um: você usa o seu (e paga o seu próprio uso).

1. Em **developer.x.com**, crie um projeto e um app, e defina um limite de gastos.
2. Em **User authentication settings** do app: OAuth 2.0 ativado, tipo **Native App**,
   permissões **Read and write**, e estas três Callback URLs:
   `http://127.0.0.1:47821/oauth/callback`, `http://127.0.0.1:47822/oauth/callback`,
   `http://127.0.0.1:47823/oauth/callback`.
3. Copie o **OAuth 2.0 Client ID** (um Native App não tem secret).
4. Adicione o conector e depois entre no X pelo navegador com `/connectors connect x`:
   `/connectors add x https://api.x.com/mcp --oauth --client-id <id> --scope "tweet.read tweet.write users.read offline.access"`.
   `/connectors scopes x <escopos>` muda os escopos depois.

As regras do próprio X continuam valendo: nada de likes ou follows automatizados, e respostas
geradas por IA precisam de aprovação do X; usar um servidor MCP não muda isso. Para só ler, a
entrada **X (somente leitura)** do catálogo usa o bearer token do seu app.

**Bom saber.**

- Descrições e resultados das ferramentas vêm do servidor; o assistente os trata como dados.
- Se um conector disser que precisa de autorização, rode `/connectors connect <nome>`
  de novo. `/connectors disconnect <nome> --forget` apaga as credenciais salvas.
- `/help /connectors` traz todas as formas do comando.

## plugins-hooks :: Como uso plugins e hooks?

**Um plugin** é uma pasta no formato do Claude Code que reúne hooks, servidores MCP e skills:

```
/plugins install ~/meu-plugin       # mostra os comandos que ele roda, e pergunta
/plugins                            # os instalados, e o que cada um traz
/plugins off meu-plugin             # on liga de novo; remove apaga
/plugins approval meu-plugin mode   # as ferramentas dele seguem o modo do chat
```

Um plugin instalado vale em todos os projetos. As skills dele rodam como `/<plugin>:<skill>`, e
as ferramentas MCP perguntam antes de cada chamada, a menos que você escolha `mode`. Agentes,
comandos e outras partes que o OpalaBot não usa são listados na instalação. O mesmo pelo shell:
`opalabotcli plugin install <pasta>`.

**Um hook** é um comando seu que o OpalaBot roda num momento fixo. Eles ficam em
`~/.opalabotcli/hooks.json`, nunca num projeto, e `/hooks` os lista:

| Evento | Quando roda |
|---|---|
| `UserPromptSubmit` | Você enviou uma mensagem: o que ele imprime é acrescentado para o agente, e o código de saída 2 recusa a mensagem |
| `Stop` | A resposta terminou: o código de saída 2 manda o agente de volta ao trabalho |
| `PreCompact`, `PostCompact` | Antes e depois de a conversa ser resumida |
| `SessionEnd` | Você sai do chat |

Este roda os testes sempre que o agente diz que terminou, e o manda de volta quando falham:

```json
{"hooks": {"Stop": [{"hooks": [
  {"type": "command", "command": "python -m pytest -q 1>&2 || exit 2", "timeout": 300}
]}]}}
```

`/help /hooks` traz os detalhes. Instale só plugins, e escreva só hooks, cujos comandos você
conhece e confia: eles rodam com as suas permissões.

## editors :: Posso usar o OpalaBot no meu editor?

Pode, em qualquer editor ou aplicativo que fale o **Agent Client Protocol** (ACP). Cadastre nele
um agente com o comando `opalabotcli` e o argumento `acp`; a documentação do editor diz onde. O
editor inicia o OpalaBot e conversa com ele pela entrada e saída padrão.

- **Ele usa os mesmos dados**: seus modelos, projetos, skills, conectores e plugins.
- **No editor** você tem as respostas, as chamadas de ferramenta, os pedidos de aprovação, os
  comandos com `/`, e a escolha de modelo, modo e esforço de raciocínio, até onde o editor os
  mostra.
- **Configure um modelo antes**, no terminal: rode `opalabotcli` uma vez e use `/quickstart` ou
  `/connect`. Esses menus precisam do terminal.

Para scripts, `opalabotcli -p "..."` executa um turno e sai.
