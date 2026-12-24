# OpalaBot — Guia rápido de uso

Bem-vindo ao **OpalaBot**, um agente de IA livre que trabalha dentro dos seus projetos:
ele lê e edita arquivos, roda comandos, pesquisa na web, escreve código e documentos e
fica de olho nas coisas com monitores em segundo plano. Tudo roda na sua máquina, e a IA
roda em um modelo local do Ollama ou em um provedor que você configura com a sua própria
chave de API. Não há conta, nem cobrança, nem serviço de nuvem do OpalaBot.

Este chat é o seu tutorial. Escolha uma pergunta no menu abaixo e eu respondo na hora —
não é preciso ter nenhum modelo configurado para isso. Depois de cadastrar um modelo,
você também pode digitar suas próprias perguntas aqui: mantenho este guia inteiro na
memória desta conversa.

## overview :: Como o OpalaBot funciona?

O OpalaBot tem três partes trabalhando juntas:

1. **O agente de IA** — um orquestrador de chat que lê e edita seus arquivos, roda
   comandos, pesquisa na web, gera documentos de escritório (.docx, .pptx), faz
   perguntas interativas para tirar dúvidas, segue skills da **Asset Store** em tarefas
   especializadas e passa trabalhos auxiliares (leituras longas, condensar logs,
   pesquisa na web) para agentes helpers.
2. **O espaço de trabalho** — editor de código-fonte com explorador de arquivos,
   terminal e Git, além de pré-visualização de Markdown, HTML e PDF e modo rich text.
   O layout da janela (IDE, Studio, Estudo, CLI, Chat…) é escolhido no seletor da ponta direita
   da barra de status, ao lado dos botões que mostram e ocultam os arquivos do workspace,
   o terminal e o chat. No **layout CLI** o terminal ocupa a janela.
3. **Ferramentas de documentos** — projetos LaTeX têm pré-visualização do PDF lado a
   lado, SyncTeX para pular entre o PDF e a linha `.tex` que o gerou, modo WYSIWYG
   baseado em modelo e compilação local com o Tectonic, sem exigir uma instalação de
   LaTeX no sistema.

O OpalaBot também tem uma espécie de **"consciência de si mesmo"**: o assistente enxerga a
própria configuração (que provedores e modelos estão cadastrados, em que modelo este chat
roda) e pode reconfigurá-la quando você pede, em linguagem natural. Peça "cadastre o modelo
X no meu provedor Y" ou "use o modelo Z neste chat" e ele mesmo faz, com a sua aprovação.
Veja o tópico *O OpalaBot consegue se configurar sozinho?*

O fluxo normal de trabalho é:

- criar ou importar um projeto (um projeto é uma pasta);
- cadastrar uma conexão de provedor e um modelo nas Configurações (ou pedir ao
  assistente que cadastre), e depois selecionar o modelo na barra do chat;
- pedir o que você precisa ao assistente no chat, ou instalar skills/templates pela
  **Asset Store**;
- compilar e conferir o PDF;
- revisar as alterações do assistente no modo **Review** antes de mantê-las.

O assistente roda em um de três **modos**, selecionáveis na barra do chat. Um projeto
novo começa em **auto**:

- **auto** — autonomia total; executa ferramentas sem pedir permissão a cada passo;
- **plan** — não pode modificar nada; reúne contexto e propõe um plano estruturado que
  você aprova antes;
- **edit** — edita arquivos diretamente, mas pergunta antes de rodar comandos no
  terminal.

## self-config :: O OpalaBot consegue se configurar sozinho?

Sim. O OpalaBot tem uma espécie de **"consciência de si mesmo"**: o assistente sabe como ele
próprio está configurado e pode mudar essa configuração quando você pede. Não é preciso
procurar o formulário certo nas Configurações nem decorar comandos: basta dizer o que você
quer, por exemplo:

- "Cadastre o DeepSeek V4.1 Flash na minha conexão do OpenCode Go."
- "Crie uma conexão com a OpenAI e registre o gpt-4o-mini."
- "Use o glm-5.3 como modelo principal deste chat."
- "Coloque o qwen3:32b como modelo dos helpers em todo o projeto."
- "Aumente a janela de contexto do gemma4 para 65000 tokens."
- "Remova o modelo X do catálogo."
- "Conecte o servidor MCP do GitHub." / "Adicione o conector do Notion." / "Desligue o conector Fetch."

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
  os demais campos do tópico *Orquestrador, worker e capacidades do modelo*.
- **Trocar o modelo em uso**: o principal (o próprio assistente), o worker (os helpers) ou
  o do time, só **neste chat** ou como **padrão do projeto**.

- **Configurar conectores MCP** (quando a funcionalidade **Configurar conectores (MCP)** está
  ligada para o modelo): listar os conectores e os prontos, adicionar um pronto ou um servidor
  próprio (uma URL, ou um comando local), conectá-lo, escolher quais ferramentas dele o
  assistente pode usar, desligá-lo ou removê-lo. Tokens e outros segredos são pedidos no mesmo
  campo de senha das chaves de API. O assistente não muda a **política de aprovação** de um
  conector (sempre perguntar / seguir o modo) nem aponta um conector existente para outro
  servidor: isso fica com você, no painel Conectores. Um conector que ele adiciona sempre
  pergunta antes de cada chamada. As ferramentas de um conector novo chegam ao assistente a
  partir da sua próxima mensagem. Veja *Como conecto serviços externos (conectores MCP)?*

Uma conexão que ainda tem modelos não é removida: o assistente remove os modelos antes, se
você pedir.

### Quando o assistente diz que uma funcionalidade está desligada

O que o assistente pode fazer é escolhido **por modelo**, em **Editar Modelos →
Funcionalidades…** (veja *O que são os perfis de prompt…*). Se você pede algo para o qual o
modelo não tem ferramenta — por exemplo, conectar um servidor com **Configurar conectores
(MCP)** desligada — um modelo no perfil **Detalhado** não improvisa: ele diz qual
funcionalidade é necessária e como ligá-la. No terminal, isso é
`/models set <id do modelo> prompt_features=<grupos, separados por vírgula>` (liste todos os
grupos que quer, inclusive os que já estavam ligados). Ligue, repita o pedido, e funciona. O
perfil **Conciso** não envia essa dica; com ele, talvez você precise conferir
**Funcionalidades…** por conta própria.

### Sua chave de API nunca passa pelo assistente

Quando uma conexão precisa de chave, o OpalaBot abre um **campo de senha** só para você
(no terminal, a digitação não aparece). A chave vai direto para o catálogo na sua máquina:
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
- A seleção de modelos na janela se atualiza sozinha depois de cada alteração.

### Bom saber

- O assistente precisa do **nome do modelo exatamente como o provedor o escreve**. Se não
  souber, ele pode pesquisar na web; confira o nome na página do provedor quando houver
  dúvida.
- Ele não cria contas nem obtém chaves de API: isso é com você, no site do provedor.
- Só o assistente principal tem esse poder. Helpers, membros de times e agentes externos
  (Claude Code, Antigravity) não alteram o catálogo.
- Tudo o que o assistente faz aqui você também pode fazer à mão, nas Configurações (veja
  *Como cadastro um provedor e um modelo?*) ou pelos comandos `/providers` e `/models`.

## installation :: Quais sistemas são suportados e como instalo o OpalaBot?

O OpalaBot suporta **Ubuntu 24.04**, **Ubuntu 26.04** e **Windows 11**. O instalador não
exige privilégios de administrador e instala no seu perfil de usuário.

**Ubuntu** (x86_64/amd64, com `curl`): abra um terminal e execute

```bash
curl -fsSL https://raw.githubusercontent.com/opalacoderdev/opalabot/main/install.sh -o opalabot-install.sh
bash opalabot-install.sh
```

Ele baixa a versão para Linux em `~/.local/share/OpalaBot` e cria um atalho na área de
trabalho e o comando `~/.local/bin/opalabot`. Se o `curl` não estiver instalado, instale-o
antes com `sudo apt update && sudo apt install curl`.

**Debian, Ubuntu 22.04+ ou Linux Mint 21+ (pacote `.deb`)**: baixe
`opalabot_<versão>_amd64.deb` na página de
[GitHub Releases](https://github.com/opalacoderdev/opalabot/releases/latest) e instale
com

```bash
sudo apt install ./opalabot_*_amd64.deb
```

O pacote instala para todo o sistema (pede sua senha via `sudo`) e adiciona o OpalaBot ao
menu de aplicativos e o comando `opalabot`.

**Pacote snap**: o OpalaBot também existe como snap, mas o confinamento do snap limita o
que o terminal integrado alcança. Em especial, os **agentes externos** (Claude Code,
Antigravity CLI conectados ao OpalaBot, veja *Como uso o Claude Code ou o Antigravity CLI
com o OpalaBot?*) podem não funcionar nele. Se você quer usá-los, prefira o pacote `.deb`
ou o instalador acima.

**Windows 11**: abra o PowerShell e execute

```powershell
irm https://raw.githubusercontent.com/opalacoderdev/opalabot/main/install.ps1 | iex
```

O aplicativo fica em `%LOCALAPPDATA%\OpalaBot`, com atalhos na Área de Trabalho e no menu
Iniciar.

O OpalaBot roda com as permissões normais do seu usuário, então o terminal integrado e os
comandos do assistente enxergam os mesmos programas que o terminal do sistema. Comandos
administrativos continuam exigindo sua autorização via `sudo`.

## uninstall :: Como desinstalo o OpalaBot?

Primeiro feche o OpalaBot. No Ubuntu, a instalação fornece:

```bash
opalabot-uninstall
```

Esse comando remove o aplicativo e preserva configurações globais, chats, caches,
credenciais e todos os diretórios de projetos. Use `opalabot-uninstall --purge`
somente se também quiser apagar os dados globais do aplicativo; o comando mostra
o diretório exato e pede confirmação. Os diretórios dos projetos nunca são removidos.

Se você instalou o pacote `.deb`, remova-o com `sudo apt remove opalabot`; seus dados e
projetos também são preservados.

No Windows, use **Configurações > Aplicativos > Aplicativos instalados > OpalaBot**
ou o atalho **Desinstalar OpalaBot** no menu Iniciar.

## projects :: Como crio e configuro um projeto?

Um projeto é uma pasta no seu disco mais os metadados que o OpalaBot guarda sobre ela
(modelos selecionados, modo, chats, memória, checkpoints do Git sombra).

- **Novo projeto** — o diálogo "Novo Projeto" pede um nome, uma pasta-mãe e,
  opcionalmente, um modelo inicial. Só é permitido um projeto por pasta.
- **Importar projeto** — aponte o OpalaBot para uma pasta existente que já contenha os
  seus fontes `.tex`.

Duas coisas costumam surpreender quem está começando, e as duas são intencionais:

- **Um projeto começa sem modelo configurado.** O OpalaBot nunca escolhe um modelo por
  você. Enquanto você não selecionar um, o assistente se recusa a rodar e avisa que é
  preciso escolher — ele não cai silenciosamente em algum padrão.
- **Não escolher modelo é um estado válido.** Você pode limpar a seleção nas
  Configurações do Projeto e voltar ao estado não configurado.

Os projetos guardam referências aos modelos por seu ID de catálogo (`<provedor>/<nome>`).
Credenciais globais (chaves de API e URLs base) pertencem ao catálogo global de modelos,
então atualizar uma chave nas Configurações atualiza todos os projetos automaticamente.

## project-settings :: O que significa cada configuração e parâmetro de projeto?

As opções de projeto são editadas no diálogo de Configurações do Projeto (ícone de
engrenagem na barra lateral) e estão organizadas em quatro abas:

### 1. Aba Geral (`geral`)

- **ID Interno e Nome de Exibição** — o `ID Interno` é a chave persistente no banco de
  dados; o `Nome de Exibição` é o título amigável mostrado na interface.
- **Caminho do Projeto e Arquivo Principal** — a pasta absoluta no disco e o arquivo
  `.tex` raiz utilizado como ponto de partida da compilação (ex.: `main.tex`).
- **Compilar LaTeX ao Salvar** — escolha entre `Desativado`, `Parcial` (compilação rápida
  do capítulo/arquivo em foco) ou `Completo` (recompila o documento inteiro a cada
  salvamento).
- **Raiz do Git do Usuário** — caminho opcional para a raiz de um repositório Git externo,
  caso o controle de versão fique fora da pasta do projeto.
- **Modo** — `auto`, `plan` ou `edit`.
- **Descrição** — resumo opcional do projeto fornecido ao assistente como contexto inicial.
- **Compartilhar Memória Principal** — quando ativado, todos os chats do projeto
  compartilham a mesma memória central persistente. Quando desativado, cada chat mantém
  uma memória independente.
- **Forçar Visão (Force Vision)** — força o envio de imagens/visão tanto para o modelo
  orquestrador quanto para o worker, mesmo se a detecção automática do provedor for
  conservadora.
- **Carregar Skills Contextuais** — botão que varre o diretório do projeto em busca de
  skills customizadas em `.opalabotcli/skills` e as registra no projeto.

### 2. Abas Orquestrador e Worker

O projeto configura modelos e parâmetros de execução separados para o **Orquestrador**
(o agente de conversação e planejamento) e o **Worker** (o modelo dos helpers que o
`run_skill` cria). A aba Worker também guarda o **Modelo do Time**, o modelo em que rodam
todos os agentes de um time (experimental; vazio significa o modelo do worker — veja *Como
crio um time de agentes?*). Ambas as abas oferecem:

- **Seleção de Modelo e Monitor de Hardware** — escolha entre os modelos cadastrados.
  Indicadores em tempo real de VRAM da GPU e RAM do sistema sinalizam a adequação do
  modelo (verde = roda com folga, amarelo = pode ser lento, vermelho = risco de estouro
  de VRAM).
- **Parâmetros de Amostragem e LiteLLM**:
  - `temperature` (0,0 a 2,0) — controla criatividade versus determinismo.
  - `max_tokens` — limite máximo de tokens na resposta.
  - `num_ctx` — tamanho da janela de contexto em tokens. **Essencial para modelos locais!**
  - `seed` — semente numérica para respostas reproduzíveis.
  - `top_p`, `top_k`, `min_p`, `frequency_penalty`, `presence_penalty`, `repetition_penalty`.
  - `reasoning_effort` — (`none`, `low`, `medium`, `high`, `xhigh`) para modelos de
    raciocínio com ajuste de esforço (ex.: o1, o3, Gemini, Claude).
  - `thinking` — ativa tokens de raciocínio/pensamento (para o Ollama, o OpalaBot mapeia
    automaticamente para `ollama_chat/` para raciocínio em fluxo contínuo).
  - `stream` — ativa streaming em tempo real das respostas.
- **Parâmetros de Execução do Agente**:
  - `max_heartbeats` — limite de iterações consecutivas de ferramentas por turno. Só é
    usado quando o seletor **Esforço / Orçamento** do chat está em **Personalizado**;
    Baixo, Médio e Alto enviam o próprio orçamento (20, 50, 100) a cada turno. Quando o
    orçamento acaba, o agente é consultado mais uma vez para dar a resposta, sem poder
    chamar mais ferramentas.
  - `max_context_tokens` — teto de orçamento de contexto antes da sumarização.
  - `eviction_threshold` — fração da janela (padrão `0,85`) na qual os turnos antigos
    passam a ser resumidos no resumo corrente.
  - `memory_pressure_threshold` — limiar para compactação agressiva de memória.
  - `loop_detection` e `loop_detection_limit` (padrão `3`) — detecta chamadas de
    ferramenta idênticas com os mesmos argumentos e as bloqueia antes da execução para
    interromper laços infinitos.
  - **`empty_response_reasoning_fallback`** (*Usar Raciocínio Quando a Resposta Estiver Vazia*) —
    quando ativado, caso um modelo de raciocínio concentre toda a resposta no canal de
    pensamento (thinking) e deixe o canal visível em branco, o OpalaBot publica o
    conteúdo do raciocínio como a resposta final em vez de falhar ou gastar turnos extras
    pedindo a resposta de novo.
  - `max_idle_heartbeats` — quantas vezes seguidas o modelo pode chamar `new_heartbeat`
    (manter o turno aberto sem agir) antes de o OpalaBot exigir a resposta.
  - `debug` — ativa logs detalhados de execução.
  - Limites específicos do Worker: `max_iterations` e `max_tool_calls`.

### 3. Aba Prefixo de Prompt (`prefixo`)

- **Prefixo de Prompt do Usuário (`user_prompt_prefix`)** — instruções personalizadas
  adicionadas antes da primeira mensagem do usuário em cada conclusão do chat (por exemplo,
  idioma de preferência, regras de estilo ou orientações gerais). Modifica as respostas do
  assistente sem alterar o histórico de conversas gravado nem ocupar a memória central.

## providers :: Como cadastro um provedor e um modelo?

O cadastro é um **catálogo em duas etapas**, para você digitar as credenciais uma vez só
e reaproveitá-las em todos os modelos que as compartilham.

**Etapa 1 — cadastre uma conexão de provedor** (Configurações → Editar Modelos →
Gerenciar Conexões → Adicionar):

- **Rótulo** — um nome para você, por exemplo "OpenRouter (pessoal)".
- **Provedor** — o slug de provedor do LiteLLM: `ollama`, `openai`, `gemini`,
  `anthropic`, `mistral`, `groq`, `together_ai`, `openrouter`, …
- **Chave de API** — a sua própria chave. Ela fica na sua máquina.
- **URL base da API** — só quando o provedor exige. Exemplos: Ollama local usa
  `http://localhost:11434/v1`; o Ollama Cloud usa `https://ollama.com`; o OpenRouter usa
  `https://openrouter.ai/api/v1`.

**Etapa 2 — cadastre um modelo vinculado a essa conexão** (Configurações → Editar
Modelos → Adicionar):

- **Nome** — o nome do modelo exatamente como o provedor o escreve, por exemplo
  `qwen2.5-coder:7b`, `gpt-5.5`, `gemini-2.5-pro`.
- **Conexão** — escolha a conexão que você criou; as credenciais vêm dela.
- **Capacidades** — veja o tópico "models" abaixo.

O modelo passa a aparecer no catálogo com o id `<provedor>/<nome>`. É esse id que os
projetos guardam, e ele não muda quando você edita as credenciais da conexão — então
trocar uma chave de API não quebra nenhum projeto.

Três atalhos úteis:

- **Peça ao assistente** — "cadastre o modelo X na conexão Y" também funciona; veja *O
  OpalaBot consegue se configurar sozinho?*
- **Importar modelos locais do Ollama** — um botão em Editar Modelos consulta o Ollama
  em execução no endereço `http://127.0.0.1:11434/api/tags` e cadastra tudo que
  encontrar.
- **Apagar uma conexão que ainda tem modelos é recusado.** Isso é proposital: um projeto
  nunca pode acabar apontando para um modelo cujas credenciais não podem ser resolvidas.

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
  próprio modelo; o chat mostra ao agente principal o modelo de cada helper e se ele
  enxerga imagens.

As skills seguem os mesmos dois tipos. A maioria é um conjunto de instruções que o agente
principal carrega (`load_skill`) e executa ele mesmo; uma skill marcada com `role: helper`
roda como helper.

**Qual modelo roda, e de onde ele vem.** O modelo do chat é resolvido nesta ordem: o
modelo escolhido para o **chat** (barra do chat), senão o modelo padrão do **projeto**
(Configurações do Projeto), senão o **padrão global** marcado no catálogo de modelos
(Editar Modelos). Tudo o que trabalha para o chat usa esse mesmo modelo: a busca na web,
a análise de imagens, traduzir ou consultar um trecho selecionado, editar um trecho,
refinar um prompt, os títulos dos chats, os subagentes e os times. Os helpers usam o
modelo worker, que, se não definido, é o do chat.

Só quando nenhum desses três indica um modelo o OpalaBot lê um arquivo `agents.yaml` (o
do projeto, depois o da pasta de dados do OpalaBot) ou a variável de ambiente
`OPALABOTCLI_MODEL`. Esse é um último recurso, pensado sobretudo para o terminal, e nunca é
silencioso: o chat e o terminal mostram um aviso com o modelo e o arquivo de onde ele
veio. **Não existe modelo embutido**: se nada estiver configurado em lugar nenhum, o
recurso para com uma mensagem dizendo onde escolher um.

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
  serve para conversar, com todos os itens em **Funcionalidades…** desmarcados e fora do modo
  de plano. Se `ollama show` der erro, esse Ollama não consegue ler o arquivo do modelo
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
- **Funcionalidades** (`prompt_features`, botão **Funcionalidades…**) — o que o agente
  principal pode fazer com este modelo. O diálogo lista os grupos — busca na web, memória,
  ler e buscar arquivos, escrever e editar arquivos, rodar comandos, LaTeX, documentos
  Office, imagens, skills e helpers, subagentes e equipes, controle da IDE, monitores,
  conectores, catálogo de modelos, perguntar a você —, as ferramentas de cada um e quantos
  tokens, aproximadamente, ele acrescenta a cada requisição. Cada grupo traz suas
  ferramentas e o texto de prompt que as descreve, e nada mais. **Um modelo novo começa com
  busca na web, comandos, LaTeX e perguntar a você**; acrescente o resto conforme o uso. Sem
  nenhuma funcionalidade o modelo só conversa, como no `ollama run` (o modo plan continua
  oferecendo `create_plan`).
- **Perfil de prompt** (`prompt_profile`: `detailed` ou `concise`) — quanto o modelo ouve
  sobre cada funcionalidade escolhida. **Detalhado** envia a orientação completa de cada
  uma: quando usar cada ferramenta, os erros a evitar, exemplos; com todas as
  funcionalidades, é o prompt que os modelos grandes sempre receberam. **Conciso** envia
  uma linha por funcionalidade e deixa as ferramentas se descreverem sozinhas, para modelos
  pequenos ou locais. Veja a janela mínima logo abaixo, e os prós e contras de cada um em
  *O que são os perfis de prompt e qual devo usar?*

  Modelos registrados antes desta versão foram convertidos sem perder ferramentas: os que
  usavam o perfil Completo ficaram Detalhados com todas as funcionalidades; Enxuto, Conciso
  com todas; Mínimo, Conciso com web, memória, ler, escrever, comandos e perguntar; À la
  carte, Conciso com a mesma seleção (quem tinha "Documentos e LaTeX" ganhou LaTeX e
  Documentos Office).
- **Trabalho auxiliar** (`direta` ou `delegada`) — quanto trabalho auxiliar este modelo,
  **quando for o orquestrador**, passa para os helpers. Em `direta` ele mesmo lê e busca,
  e só chama um helper para um trabalho grande demais para o próprio contexto. Em
  `delegada` ele manda leitura, resumo, extração, condensação de logs e pesquisa na web
  para os helpers por padrão, e reserva o próprio contexto para a sua tarefa. Nas duas, o
  orquestrador faz todas as alterações ele mesmo.
- **`force_vision`** (um parâmetro de modelo) — declara que um modelo aceita imagens quando
  o LiteLLM não o conhece (um llava ou Qwen-VL local, por exemplo). Decide se um helper
  que roda nesse modelo recebe trabalho com imagens.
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
| Nenhuma funcionalidade (só chat) | algumas dezenas de tokens (Conciso), ~1,5 mil (Detalhado) | **4096** |
| Padrão (web, comandos, LaTeX, perguntar), Conciso | ~3 mil tokens | **8192** |
| Padrão, Detalhado | ~6 mil tokens | **16384** |
| Todas, Conciso | ~16 mil tokens | **32768** |
| Todas, Detalhado | ~23 mil tokens | **32768** |

O diálogo de funcionalidades e o formulário do modelo mostram o mínimo exato da seleção.

⚠️ **Abaixo do mínimo, o agente não funciona direito.** O Ollama corta a requisição pelo
**início** — justamente as instruções e as ferramentas — e o modelo responde sem saber o
que pode fazer; outros provedores recusam a requisição. O formulário do modelo em
**Editar Modelos** mostra o mínimo e avisa quando a janela está abaixo dele, e a lista de
modelos marca esses modelos com um ⚠. Lembre que o "Auto" de um Ollama local é 8192: com
muitas funcionalidades, defina o `num_ctx` explicitamente ou escolha menos. Skills ativas,
monitores e conectores aumentam o tamanho fixo.

Em um computador sem GPU o modelo lê o prompt a poucas centenas de tokens por segundo:
~20 mil tokens levam **minutos** antes da primeira palavra, a cada passo do agente,
enquanto uma requisição de ~3 mil começa a responder em segundos. É por isso que o mesmo
modelo parece rápido no `ollama run` (que envia só a sua mensagem) e lento no OpalaBot com
todas as funcionalidades.

### Qual combinação usar

O padrão de um modelo novo é Detalhado + funcionalidades padrão + `direta`. Ajuste
conforme os dois modelos do projeto:

| Seu cenário | Perfil e funcionalidades | Trabalho auxiliar |
| --- | --- | --- |
| Modelo pequeno local rodando na CPU | Conciso, poucas funcionalidades | — |
| Um modelo só para conversar | Qualquer perfil, nenhuma funcionalidade | — |
| Modelo pequeno local em tudo (orquestrador e worker), com GPU | Conciso, as que você usa | `direta` |
| Modelo grande no orquestrador, pequeno no worker | Detalhado, com skills e helpers | `delegada` |
| Modelo grande nos dois papéis (nuvem) | Detalhado, as que você usa | `direta` |

Por que cada linha:

- **Local na CPU → Conciso, poucas funcionalidades.** O custo de ler um prompt de dezenas
  de milhares de tokens a cada passo domina tudo; com poucas ferramentas e uma linha por
  funcionalidade, o modelo começa a responder em segundos e ainda faz o que você escolheu.
- **Pequeno em tudo → prompt curto, direta.** Um modelo pequeno segue melhor um prompt
  curto, e delegar aqui só troca um modelo pequeno por outro: você paga uma ida e volta a
  mais, mais um helper que começa sem memória nenhuma, sem ganhar capacidade.
- **Grande + pequeno → Detalhado, delegada.** É onde os helpers compensam. O modelo
  grande reserva o próprio contexto — o caro, e o que você quer preservar ao longo da
  conversa — para a sua tarefa, enquanto a leitura volumosa e a pesquisa gastam os tokens
  do modelo pequeno. O modelo grande continua fazendo todas as alterações.
- **Grande em tudo → Detalhado, direta.** Contexto sobra e a qualidade não é o
  gargalo; menos idas e voltas significa resposta mais rápida.

Como o orquestrador faz todas as alterações, um orquestrador pequeno com um worker grande
não passa mais a edição para o modelo mais forte: coloque o modelo mais forte no
orquestrador. `delegada` custa uma chamada de modelo a mais por trabalho auxiliar; se as
respostas parecerem lentas, é a primeira opção a rever.

A opção fica em **Editar Modelos**, no formulário do modelo, logo abaixo do perfil de
prompt, e aparece como coluna na lista de modelos.

## prompt-profiles :: O que são os perfis de prompt e qual devo usar?

Cada modelo do catálogo tem um **perfil de prompt**: **Detalhado** ou **Conciso**. Ele
decide **quanto o agente ouve** sobre as funcionalidades escolhidas para aquele modelo,
nunca **o que ele pode fazer**. As ferramentas são as mesmas nos dois: uma funcionalidade
escolhida está disponível em qualquer perfil, e uma que você não escolheu fica de fora nos
dois. As regras que o agente segue também são as mesmas; só muda o tamanho da explicação.

A escolha fica em **Editar Modelos**: no formulário do modelo, a linha **Perfil de prompt**
tem os dois botões, ao lado de **Funcionalidades…**. O assistente também pode mudá-lo para
você, e o terminal também (`prompt_profile`, veja *Como cadastro um modelo e um provedor
pelo terminal?*). Um modelo novo começa em **Detalhado**.

### O que cada perfil envia

**Detalhado** envia, para cada funcionalidade escolhida, a orientação completa: quando
usar cada ferramenta e quando não usar, os erros a evitar (preferir editar a reescrever um
arquivo, compilar antes de relatar um trabalho em LaTeX, nunca chutar números de linha…) e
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

- Um prompt maior em **toda** requisição (com as funcionalidades padrão, cerca de 6 mil
  tokens contra cerca de 3 mil no Conciso; com todas, cerca de 23 mil contra cerca de
  16 mil).
- Exige uma janela de contexto maior: **16384** com as funcionalidades padrão, onde o
  Conciso funciona com **8192**.
- Mais lento e mais caro: cada passo do agente lê o prompt inteiro de novo. Num modelo
  hospedado, custa mais tokens de entrada; num modelo local, atrasa cada resposta.

### Conciso: prós e contras

✅ **Prós**

- Um prompt bem menor, que cabe em janelas de contexto menores e deixa mais espaço para a
  conversa e os seus arquivos.
- Muito mais rápido em modelos locais: num computador sem GPU, ler ~20 mil tokens leva
  **minutos** antes da primeira palavra, a cada passo, enquanto ~3 mil começa a responder
  em segundos.
- Mais barato por requisição em provedores pagos.
- Modelos pequenos muitas vezes seguem melhor um prompt curto do que um longo que não
  conseguem manter em atenção.

❌ **Contras**

- Menos orientação: um modelo menor pode usar mal uma ferramenta, chamá-la com argumentos
  errados, esquecer um passo (compilar depois de uma mudança em LaTeX, por exemplo) ou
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

Sinais de que você deve **mudar para Conciso** (ou escolher menos funcionalidades): o
formulário do modelo ou a lista de modelos avisa que a janela de contexto está abaixo do
mínimo (⚠); a primeira palavra demora muito a cada passo; o Ollama registra
`truncating input prompt`; o agente age como se não conhecesse as próprias ferramentas, que
é o que acontece quando as instruções são cortadas pelo início.

Sinais de que você deve **mudar para Detalhado**: o agente chama a ferramenta errada,
repete chamadas com argumentos inválidos, reescreve arquivos inteiros em vez de editá-los
ou esquece de compilar — e a janela do modelo comporta o mínimo do Detalhado.

Perfil e funcionalidades se somam: a economia mais eficaz numa máquina lenta é **Conciso e
só as funcionalidades que você usa**. A tabela de janelas mínimas está em *Orquestrador,
worker e capacidades do modelo*, e o diálogo de funcionalidades e o formulário do modelo
mostram o mínimo exato da sua seleção.

## settings :: Quais configurações eu devo usar?

**Janela de contexto (`num_ctx`)** — esta é a configuração mais importante para modelos
locals. O número que você define é o limite real, independentemente do que o modelo
anuncia: um "modelo de 128K" roda com o `num_ctx` que o seu projeto definir. Dimensione
conforme a sua VRAM (veja o tópico sobre modelos locais) e **nunca abaixo do mínimo do
perfil e das funcionalidades do modelo**, que o formulário em Editar Modelos mostra
(veja o tópico sobre modelos). O indicador de contexto do chat
mede contra esse valor, mostra quanto da janela foi consumido e reporta os tokens que o
provedor realmente cobrou, não uma estimativa.

**Modo** — comece em **auto** no dia a dia. Use **plan** quando quiser revisar o que o
assistente pretende fazer antes de ele tocar em qualquer coisa, e **edit** para
correções rápidas e pontuais.

**Streaming** — deixe ligado. Você vê a resposta sendo produzida e pode interromper uma
execução que está indo pelo caminho errado.

**Limite de detecção de laço** — padrão `3`. Quando o assistente repete a mesma chamada
de ferramenta com os mesmos argumentos essa quantidade de vezes, a repetição é bloqueada
antes de executar e o modelo é orientado a mudar de abordagem. Reduza se um modelo local
pequeno tende a girar em falso; aumente apenas se você tiver um fluxo legitimamente
repetitivo.

**Limiar de evicção** — padrão `0,85`. Os turnos mais antigos começam a ser resumidos e
retirados do contexto de trabalho quando a janela chega a 85% de ocupação, em vez de
esperar o estouro.

**Thinking e Fallback de Raciocínio** — deixe o thinking desligado a menos que a
documentação do modelo confirme o suporte. Se você usa modelos de raciocínio locais (como
DeepSeek-R1 ou variantes Qwen Thinking) e notar que a resposta às vezes fica em branco,
ative `empty_response_reasoning_fallback` nas Configurações do Projeto.

**Skills** — ative só o que você precisa. Cada skill ativa acrescenta a sua descrição ao
prompt de sistema, o que custa contexto em todos os turnos.

### Configurações Globais do IDE (ícone de engrenagem no canto inferior esquerdo)

- **Aparência e Editor** — escala da interface (UI Scale), tema claro/escuro, tamanho da
  fonte, tamanho da tabulação, quebra de linha e minimapa.
- **Ferramentas Externas** — instalador e verificador de status com um clique para
  Tectonic e Pandoc.
- **Produtividade e Mídia**:
  - Idioma de destino para tradução de trechos selecionados.
  - Leitura em voz alta / TTS com vozes locais Piper ou OpenAI.
  - Ditado de áudio por voz com modelos Whisper locais.
  - Configurações de modelo e pasta para geração de imagens (`generate_image`).
- **Sandbox Docker (Experimental)** — executa comandos e scripts do assistente dentro
  de um contêiner Docker isolado em vez do sistema operacional hospedeiro. Por ser um
  recurso **experimental**, vem desativado por padrão.

## asset-store :: Como funcionam a Asset Store, as skills e os templates?

A **Asset Store** (ícone de Loja na barra de atividades) é a central para estender o
OpalaBot com novas capacidades e modelos de documentos LaTeX.

### 1. Skills (aba `Skills`)

Skills são pacotes de instruções em markdown (com scripts opcionais) que ensinam tarefas
especializadas à IA.

- **Sub-aba Catálogo** — navegue e instale skills do repositório no seu projeto
  (`<projeto>/.opalabotcli/skills/<nome>/`).
- **Sub-aba Ativas no projeto** — ative ou desative skills para o projeto atual.
- **Cópias locais e atualizações** — quando uma skill local é instalada, ela substitui a
  versão embutida de mesmo nome. Se o catálogo for atualizado, a Asset Store detecta a
  diferença e exibe o botão **"Atualizar cópia local"**. Para voltar à versão que vem de
  fábrica com o OpalaBot, basta clicar em **"Restaurar embutida"**.
- **Skills que precisam de outras skills** — algumas skills carregam outras enquanto
  trabalham. Instalar uma delas também instala e ativa as que ela precisa (uma cópia
  que você já tenha fica como está).
- **Duas formas de uma skill rodar** — o agente escolhe a skill sozinho quando o seu
  pedido combina com a descrição dela, ou você a roda digitando **`/nome`** no chat,
  seguido do que ela deve trabalhar (`/grill-with-docs meu plano`). Digitar `/` lista os
  comandos e, marcadas como **skill**, as skills que você pode rodar. Algumas skills só
  rodam assim: o agente nem as vê até você digitá-las. Veja o tópico das skills de
  engenharia, logo abaixo.

### 2. Templates LaTeX (aba `Templates LaTeX`)

Templates fornecem estruturas completas de documentos prontos para uso (artigos, teses,
livros, apresentações Beamer, currículos).

- **Instalação em um clique** — os templates são descompactados diretamente na raiz do
  seu projeto.
- **Detecção de conflitos e segurança** — se algum arquivo do template já existir no seu
  projeto, o OpalaBot detecta o conflito, avisa você, lista os arquivos concorrentes e
  pede confirmação explícita antes de sobrescrever.

## skill-pack :: Como uso as skills de engenharia (grill-with-docs, tdd, code-review…)?

A Asset Store traz um pacote de 26 skills para planejar e construir software, adaptadas
das skills de Matt Pocock (licença MIT). Elas levam você de uma ideia até código testado
e revisado, em passos pequenos e deliberados.

### Instalando

- **Na janela:** Asset Store → Skills → Catálogo → instale a skill. As skills de que ela
  precisa vêm junto, e todas são ativadas no projeto.
- **No terminal:** `/load_asset skill grill-with-docs` instala a skill e o que ela
  precisa; depois ative cada uma com `/addskill` (aqui: `grilling`, `domain-modeling`,
  `grill-with-docs`).

As skills instaladas ficam em `<projeto>/.opalabotcli/skills/`. `/skills` lista todas.

### Rodando uma skill

Digite `/` no chat, escolha a skill e escreva depois do nome o que ela deve trabalhar:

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
- Quando um fluxo diz para começar do zero, abra um **novo chat** (Novo Chat no painel
  de chat, `/clear` como no Claude Code, ou `/chat new <nome>`); os chats anteriores
  continuam. **Não** use `/clear_project_data`: ele apaga todos os chats do projeto.
- Se uma skill responder "installed but not active", ative-a com `/addskill <nome>` ou na
  aba *Ativas no projeto* da Asset Store.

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
  forma de conhecer a interface, não de fazer trabalho de verdade.
- ⚠️ **Respeite a janela mínima do modelo.** Com todas as funcionalidades ele precisa de
  `num_ctx` ≥ 32768; abaixo do mínimo o Ollama corta as instruções e as ferramentas do
  início da requisição. Se a sua VRAM (ou RAM) só comporta 8K–16K, use o perfil Conciso e
  poucas funcionalidades (o padrão Conciso pede 8192).
- **Sem GPU, ou com um modelo de poucos bilhões de parâmetros, use o perfil Conciso com
  poucas funcionalidades.** Na CPU, o prompt com ~50 ferramentas leva minutos para ser lido
  a cada passo; com o padrão em Conciso a requisição tem ~3 mil tokens e o modelo responde
  em segundos — perto do que você vê no `ollama run`.
- **Use um modelo worker menor que o orquestrador.** Workers são executores de
  ferramentas; não precisam da qualidade de raciocínio que você quer no chat.
- **Com modelos pequenos nos dois papéis e GPU, use o perfil Conciso e escrita `direta`.** O
  prompt curto é mais fácil de seguir, e delegar entre dois modelos pequenos acrescenta
  uma ida e volta sem acrescentar capacidade. Se o orquestrador for um modelo grande e o
  worker pequeno, a recomendação se inverte: Detalhado + `delegada`. Veja a tabela no tópico
  sobre modelos.
- **Mantenha o thinking desligado nos workers.** Um modelo local de raciocínio, diante de
  uma entrada complexa, pode ficar em laço por muito tempo dentro de uma chamada de
  ferramenta.
- **Ative `empty_response_reasoning_fallback`** se o seu modelo local de raciocínio
  escrever a resposta no canal de pensamento em vez do canal de resposta visível.
- **Mantenha poucas skills ativas.** Cada uma custa contexto em todos os turnos.
- **Seja realista.** Modelos locais pequenos são ótimos para edições curtas, formatação e
  para aprender a interface. Eles sofrem com documentos longos, grandes volumes de dados
  e refatorações de vários passos — que é o assunto do tópico sobre modelos em nuvem.

## local-skills :: Quais skills combinam com modelos locais pequenos?

Skills são arquivos markdown de instruções que ensinam ao assistente uma tarefa
especializada. A maioria são instruções que o assistente carrega e segue ele mesmo;
algumas (`log-table-condenser`, `staged-reader`, `elementary-ops`, `web-search`) são
helpers para os quais ele passa um trabalho auxiliar com `run_skill`, que cria um agente
novo e sem memória que devolve o que encontrou. Para um modelo local pequeno, prefira skills que transformem um trabalho
grande em um **script**, e não em uma conversa longa:

- **`command-line`** — a mais útil de todas. Comandos de terminal, scripts de build,
  trechos de Python, operações em lote sobre arquivos. Quando a tarefa é grande, um
  modelo pequeno se sai muito melhor escrevendo um script Python de dez linhas e
  executando-o do que raciocinando sobre os dados.
- **`log-table-condenser`** — para logs e tabelas grandes (`.jsonl`, `.csv`, `.tsv`,
  `.log`). Ela processa e condensa o arquivo em fluxo, em vez de carregá-lo na janela de
  contexto. Use sempre que um arquivo de dados tiver mais que algumas centenas de linhas.
- **`latex-assistant`** — explica erros do compilador e gera fragmentos de LaTeX e
  matemática. São prompts curtos e bem delimitados, exatamente o que modelos pequenos
  fazem bem.

Saber o que está aberto no editor não exige skill alguma: o assistente já enxerga as abas
abertas, o arquivo em foco e o texto selecionado por meio da ferramenta nativa
`get_editor_state`. Pode dizer "este arquivo" ou "o trecho selecionado" à vontade.

Regras práticas para modelos pequenos:

- ative duas ou três skills, não todas;
- prefira edições cirúrgicas (`search_code` → `read_content_pos` →
  `edit_file` ou `replace_content_range`) a pedir um arquivo inteiro reescrito — um JSON de chamada de
  ferramenta muito longo é truncado pelo limite de saída;
- se a mesma skill falhar duas vezes seguidas, pare e mude de abordagem; o OpalaBot
  detecta isso e orienta o assistente a parar de redelegar.

## tools-features :: Quais ferramentas e recursos estão disponíveis (documentos, busca web, perguntas)?

Além da edição de código LaTeX, o OpalaBot inclui recursos e ferramentas nativas
avançadas:

- **Exportadores Nativos de Documentos (`create_docx_file`, `create_pptx_file`)** — o
  assistente pode gerar arquivos formatados do Microsoft Word (`.docx`) e apresentações do
  PowerPoint (`.pptx`) com cabeçalhos estruturados, tabelas, tópicos e imagens embutidas.
- **Pesquisa na Web ao Vivo** — o assistente pode pesquisar na web em tempo real para
  consultar documentação de pacotes no CTAN, soluções para erros de compilação, citações
  BibTeX e sintaxes de bibliotecas. O mecanismo de busca embutido (e o substituto usado
  quando a metabusca é bloqueada) roda no **modelo do chat**: chat, depois projeto,
  depois o padrão global do catálogo (veja *Orquestrador, worker e capacidades do
  modelo*).
- **Perguntas Interativas ao Usuário (`ask_question`)** — quando o assistente precisa de
  esclarecimentos, escolhas de formato ou confirmação de opções, ele abre uma janela
  interativa (`AskModal`) na interface, permitindo que você responda sem quebrar o fluxo.
- **Confirmações de Segurança** — ações potencialmente destrutivas ou execuções de planos
  exigem confirmação explícita antes de prosseguir.
- **Edição Cirúrgica de Texto** — `search_code`, `read_content_pos`, `edit_file`,
  `replace_content_range` e `write_content_pos` permitem localizar e editar trechos exatos
  sem precisar ler nem reescrever arquivos imensos. O `edit_file` encontra o trecho pelo
  texto exato, então edições anteriores não o deslocam. Essas três últimas só editam arquivo
  já existente; arquivo novo é sempre criado com `write_file`.
- **Anexos e Entrada Multimodal** — arraste e solte imagens, PDFs, textos ou arquivos de
  dados no chat. O OpalaBot extrai o texto dos documentos ou repassa as imagens a modelos
  com capacidade de visão.
- **Geração de Imagens por IA (`generate_image`)** — gera figuras, ilustrações e
  diagramas a partir de descrições textuais diretamente na pasta do projeto (ex.: `figures/`).
- **Ações Rápidas na Seleção de Texto** — selecione qualquer trecho no PDF ou no preview
  para traduzir, ouvir a pronúncia em voz alta ou consultar a IA com um card explicativo.
- **Ditado por Voz** — dite instruções diretamente na caixa do chat usando reconhecimento
  de voz local com Whisper.
- **Painel de Atividades e Pensamentos** — blocos expansíveis "AI Thoughts" nas
  mensagens permitem inspecionar o raciocínio da IA sem poluir o texto final.
- **Sandbox Docker (Experimental)** — execução opcional e isolada de comandos e scripts
  dentro de um contêiner Docker montado na pasta do seu projeto.
- **Agentes Monitores (Experimental)** — observadores em segundo plano que avisam você, ou
  acordam um chat para o assistente retomar uma tarefa, quando algo acontece — mesmo com a
  janela fechada. Veja *O que são os agentes monitores e como usá-los?*
- **Times de Agentes (Experimental)** — a seu pedido, um grupo de agentes com papéis e
  personas (um brainstorm, um ciclo escritor/revisor) trabalha num quadro compartilhado
  sob um coordenador, em cópias, enquanto o painel Agentes mostra o que cada um faz. Veja
  *Como crio um time de agentes (brainstorms, ciclos de revisão)?*
- **Conectores (MCP)** — deixam o assistente usar serviços externos (uma rede social, um
  rastreador de issues, um servidor local) por meio de servidores MCP que você conecta. Veja
  *Como conecto serviços externos (conectores MCP)?*

## docker-sandbox :: O que é o sandbox Docker e como ele funciona?

> **IMPORTANTE: O sandbox Docker é atualmente um recurso EXPERIMENTAL.** Ele vem
> desativado por padrão e é voltado para quem deseja que os comandos e scripts executados
> pela IA rodem dentro de um contêiner em vez de diretamente na sua máquina.

### O que ele faz

Quando ativado, os comandos de terminal do assistente (`run_command`), scripts Python
(`run_python_script`), comandos interativos (`run_interactive_command`) e comandos em
segundo plano (`run_background_command`) rodam dentro de um **contêiner Docker**, em vez
de executar diretamente no sistema operacional hospedeiro. Isso vale tanto para o agente
**Orquestrador** quanto para os sub-agentes **Worker**. O seu próprio terminal integrado
continua rodando na sua máquina.

Principais características:

- **O que fica isolado** — os processos que o assistente inicia. A pasta do projeto é
  montada com leitura e escrita em `/workspace`, então arquivos criados ou modificados ali
  refletem diretamente no seu projeto, e as ferramentas de arquivo do assistente continuam
  editando o projeto na sua máquina como antes. O sandbox não protege a pasta do projeto
  em si.
- **Seus arquivos continuam seus** — no Linux, os comandos rodam com o seu usuário e
  grupo, então os arquivos que eles criam no projeto pertencem a você (com Docker rootless
  ou no Windows/macOS o usuário da imagem é mantido, e o Docker já o mapeia para você).
- **Ambiente persistente** — o OpalaBot mantém um contêiner persistente por projeto
  (`opalabot-sandbox-<hash>`). Pacotes instalados com `pip` (no diretório do usuário, já
  que os comandos não rodam como root) continuam disponíveis nos turnos seguintes até o
  contêiner ser recriado. Execute as ferramentas instaladas com `python3 -m <ferramenta>`.
  Pacotes do sistema (`apt-get`) exigem uma imagem personalizada que já os contenha.
- **Modos de rede** — `bridge` (padrão, permite baixar pacotes e acessar APIs externas)
  ou `none` (sem acesso à internet).
- **Skills** — as pastas de skills fora do projeto são montadas somente leitura, então os
  scripts das skills continuam funcionando. Scripts em qualquer outro lugar fora do projeto
  são recusados: copie-os para o projeto antes.
- **Ferramentas que não estão na imagem** — Tectonic e Pandoc não ficam dentro do
  contêiner; a compilação e a exportação da própria IDE continuam usando os da sua máquina.

### Como configurar

Abra as **Configurações** (ícone de engrenagem no canto inferior esquerdo) e role até a
seção **Sandbox Docker** em Preferências:

1. **Ativar sandbox** — marque "Executar comandos do agente em sandbox Docker".
2. **Imagem Docker** — escolha a imagem (o padrão é `python:3.12-slim`). Se precisar de
   ferramentas específicas (como TeX Live completo ou compiladores), você pode indicar uma
   imagem personalizada.
3. **Rede** — escolha `bridge` ou `none`.
4. **Verificação e status**:
   - Clique em **Verificar Docker** para testar se a CLI do Docker está disponível, se o
     daemon está respondendo, se as permissões estão corretas e se a imagem já foi baixada.
   - Se a imagem ainda não tiver sido baixada, clique em **Baixar Imagem Docker**. O
     sandbox nunca a baixa sozinho no meio de um comando.
   - Trocar a imagem ou a rede recria o contêiner no próximo comando, descartando o que
     foi instalado nele.
   - Se o contêiner estiver em mau estado, ou um comando deixou algo rodando nele, clique
     em **Recriar Sandbox do Projeto** para recriá-lo do zero.

### Requisitos e resolução de problemas

- **Docker Engine / Desktop** precisa estar instalado e em execução na máquina:
  - No Linux: seu usuário precisa estar no grupo `docker`
    (`sudo usermod -aG docker $USER`). **O grupo só passa a valer em uma nova sessão de
    login**: saia da sessão e entre de novo (ou reinicie o computador). Reiniciar apenas o
    OpalaBot não basta, porque ele herda os grupos da sessão em que foi aberto.
  - No Windows/macOS: garanta que o Docker Desktop está em execução e integrado ao WSL2.

Como esse recurso é **experimental**, a execução local padrão continua sendo o padrão.
Se encontrar problemas de permissão ou não necessitar de isolamento em contêiner, você pode
mantê-lo tranquilamente desativado.

## monitors :: O que são os agentes monitores e como usá-los?

> **IMPORTANTE: Os agentes monitores são atualmente um recurso EXPERIMENTAL.** Eles
> funcionam no Linux (testados no Ubuntu/GNOME), mas as integrações com Windows e macOS
> (notificações, início no login) ainda não foram testadas em máquinas reais, e um
> despertar que retoma uma tarefa com um modelo real ainda não foi verificado de ponta a
> ponta. Espere arestas, acompanhe o que seus monitores fazem e relate problemas.

Um **monitor** observa algo em segundo plano e age quando uma condição é atendida: mostra
uma **notificação na área de trabalho**, **acorda um chat** para o assistente continuar
uma tarefa, ou os dois. Os monitores continuam rodando com a janela do OpalaBot fechada.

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
  trabalha **em segundo plano**: a janela nunca sai do que você está fazendo. Ao terminar,
  chega uma notificação, o ícone de radar mostra um contador e o painel de Monitores lista o
  evento em *Eventos recentes* ("Novo evento do monitor …") com **Abrir chat**. Serve
  para trabalho recorrente, como *"toda vez que o dólar variar, escreva uma análise curta"*.
  O chat novo começa vazio, então as instruções do monitor precisam dizer tudo o que o
  assistente precisa saber.

**Uma vez ou sempre.** Um monitor dispara toda vez que a condição é atendida, a menos que
você peça uma única vez (**Disparar só uma vez** no formulário, ou diga no chat). Se você não
disser nada, um monitor que acorda o chat em que foi criado dispara uma vez (ele está
esperando uma tarefa), e os demais continuam disparando.

Peça com suas palavras (*"…e abra um chat novo a cada vez"*) ou escolha no campo
**Acordar um chat** do formulário de Novo monitor. Se o chat que o monitor deveria acordar
foi apagado, o despertar falha com uma notificação em vez de ir para outro chat.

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

Os monitores rodam num pequeno serviço em segundo plano, `opalabotcli monitors daemon`,
separado da janela. **Iniciar no login** vem ligado por padrão para seus monitores
sobreviverem a uma reinicialização (um serviço `systemd --user` no Linux, a chave `Run`
do usuário no Windows); você
pode desligar no painel de Monitores. O serviço para sozinho depois de um tempo quando não
há mais nada para observar.

- **Ícone na bandeja** — enquanto o serviço roda, um ícone do OpalaBot na bandeja do
  sistema mostra que ele está trabalhando em segundo plano, mesmo com a janela fechada
  (fechar a janela continua fechando a janela). O menu mostra os monitores ativos e os
  eventos novos (um ponto vermelho marca os não vistos) e oferece **Abrir o OpalaBot**,
  **Painel de Monitores…**, **Pausar todos os monitores** / **Retomar monitores** e
  **Encerrar o serviço em segundo plano** (os monitores então esperam até o OpalaBot ser
  aberto ou você entrar na sessão de novo). No Ubuntu ele usa a extensão *Ubuntu
  AppIndicators*, ligada por padrão; o GNOME puro precisa da extensão AppIndicator.
  Desligue em **Ícone na bandeja** no painel de Monitores ou com `opalabotcli monitors tray off`.
- **Notificações** — as nativas: a central de notificações do GNOME/KDE no Linux, toasts
  no Windows, a Central de Notificações no macOS. Clicar numa notificação (no Linux e no
  Windows) abre o OpalaBot no chat a que ela pertence.
- **Com a janela aberta** naquele projeto, o despertar roda ali mesmo, como um turno normal
  com streaming. Caso contrário, roda em segundo plano e uma notificação traz a resposta.
- **Tudo acontece no chat** — o turno de um monitor trabalha sozinho e nunca abre pergunta
  ou pedido de aprovação fora do seu chat (o novo ou o original, conforme você escolheu).
  Se precisar de algo de você — uma resposta, ou aprovação para uma ação que o modo `edit`
  perguntaria —, ele diz isso na resposta naquele chat, e você responde ali. Nada é aprovado
  por você. Por isso, ao pedir um monitor, dê ao assistente detalhes suficientes (o que
  procurar, onde, como relatar) para ele terminar sem perguntar.
- **Um turno por chat** — enquanto um turno em segundo plano roda num chat, uma nova
  mensagem para esse mesmo chat é recusada até ele terminar.

### Gerenciando os monitores

- **Painel de Monitores** — o ícone de radar na barra de atividades à esquerda (um contador
  mostra os eventos que você ainda não viu). Mostra os *Eventos recentes* com **Abrir chat** (**Limpar** esvazia essa lista; os chats
  continuam) e lista todos os monitores com tipo (*Espera de
  tarefa* ou *Observação*), gatilho, última verificação, último valor e erros, com
  **Pausar/Retomar**, **Testar** (verifica agora sem alterar nada), **Cancelar/Remover**,
  o histórico de cada monitor, um formulário de **Novo monitor**, o estado do serviço,
  **Iniciar no login**, **Ícone na bandeja** e **Testar notificação**.
- **No chat** — peça ao assistente para listar, pausar ou cancelar monitores
  (`list_monitors`, `pause_monitor`, `cancel_monitor`).
- **No terminal** — `opalabotcli monitors list`, `info <id>`, `pause <id>`, `resume <id>`,
  `cancel <id>`, `test <id>`, `daemon --status`,
  `service status|install|uninstall`, `tray status|on|off`, `notify-test`; `/monitors` faz o mesmo dentro do
  `opalabotcli`.

### Cuidados

- Cadastrar um monitor conta como uma ação: no modo **edit** o assistente pergunta antes
  de criar um, e no modo **plan** ele não pode. Um monitor de comando executa o comando
  repetidamente sem ninguém olhando — leia-o antes de aprovar.
- Um monitor que falha cinco verificações seguidas para e avisa você.
- Se as notificações não aparecem, use **Testar notificação** (ou
  `opalabotcli monitors notify-test`) e confira `opalabotcli monitors daemon --status`. O
  serviço grava um log em `<pasta de dados do OpalaBot>/monitors/daemon.log`.

## agent-teams :: Como crio um time de agentes (brainstorms, ciclos de revisão)?

> **IMPORTANTE: Os times de agentes são atualmente um recurso EXPERIMENTAL.** Eles foram
> testados apenas com modelos simulados; uma sessão longa com modelos reais, o custo e a
> qualidade entre provedores ainda não foram verificados. Espere arestas, acompanhe o painel
> de agentes enquanto um time trabalha e relate problemas.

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

**Acompanhar e encerrar um time.** Enquanto agentes trabalham, um painel **Agentes** acima da
caixa do chat (e um selo *Agentes: N*) mostra cada agente — agente principal, helpers,
subagentes, coordenador e membros — com o que está fazendo agora (a ferramenta e o alvo
dela), quantas ferramentas já usou e há quanto tempo. Um time tem o botão **Quadro**, que abre
o quadro ao vivo, e **Encerrar time e usar resultado parcial**: o time para na hora e o
coordenador entrega ao assistente o melhor resultado que o quadro permite, dizendo o que
ficou incompleto. No terminal, o primeiro **Ctrl+C** enquanto um time trabalha faz o mesmo; um
segundo Ctrl+C interrompe o turno.

**Qual modelo o time usa.** Todos os agentes de um time rodam no **Modelo do Time** do projeto
(Configurações do projeto → aba *Worker*, ou `/set-team-model <id>` no terminal; `none` volta
ao padrão). Se ficar vazio, os times rodam no modelo do worker.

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

**Pelo catálogo.** Abra **Conectores** (ícone de cabo na barra de atividades) → **Adicionar
conector**. O **catálogo** no topo tem entradas prontas: escolha uma, preencha o que ela pede e
salve.

- **Notion, Linear, Sentry** — OAuth: o navegador abre para você entrar assim que salvar.
- **GitHub, X (somente leitura)** — pedem um token (um personal access token do GitHub, ou o
  bearer token do seu app no X).
- **Documentação do X, Hugging Face, DeepWiki, Context7** — abertos, nada para preencher.
- **Arquivos (uma pasta local), Fetch** — rodam no seu computador; precisam do Node.js (`npx`)
  ou do uv (`uvx`).

**Manualmente**, para qualquer outro servidor:

- **URL remota ou local** — o endereço do servidor (`https://…/mcp`; `http://` simples só para
  `localhost`). Escolha a autenticação que o serviço usa: **OAuth** (você entra pelo
  navegador, como ao autorizar o Google Drive), um **token bearer**, ou nenhuma. Com OAuth, o
  OpalaBot se registra sozinho quando o serviço permite; se o serviço exigir um app
  registrado por você, informe o **client id** desse app e, se quiser, os **escopos** a pedir.
- **Comando local** — um servidor que o OpalaBot inicia no seu computador (por exemplo `npx`
  com seus argumentos, um por linha). Ele roda com as suas permissões: use apenas comandos
  em que você confia.

**Ou peça ao assistente.** Com a funcionalidade **Configurar conectores (MCP)** ligada para o
modelo, diga "conecte o servidor MCP do GitHub" ou "adicione um conector para
https://exemplo.com/mcp": ele cadastra e conecta, pedindo sua aprovação da mudança (um comando
local é mostrado por inteiro antes) e qualquer token num campo de senha. Ele não muda a política
de aprovação; isso você faz no painel. Veja *O OpalaBot consegue se configurar sozinho?*

Depois clique em **Conectar** (conectores OAuth conectam ao salvar). O conector aparece como
*conectado* e lista as ferramentas. Em **Ferramentas que o agente pode usar** você pode manter
só as que quiser — um servidor pode oferecer centenas.

**Aprovação.** Por padrão (**Sempre perguntar**), cada chamada mostra um pedido de aprovação
com os argumentos exatos — o texto de um post, o destinatário de uma mensagem — mesmo no modo
auto. Com **Seguir o modo do chat**, as chamadas se comportam como as ferramentas nativas
(auto executa, edit pergunta, plan bloqueia). Turnos de monitores em segundo plano nunca
podem usar um conector em *Sempre perguntar*.

### Sua conta do X

O X só aceita login por meio de um app registrado nele e cobra o uso da API do dono do app,
por isso o OpalaBot não traz um: você usa o seu (e paga o seu próprio uso).

1. Em **developer.x.com**, crie um projeto e um app, e defina um limite de gastos.
2. Em **User authentication settings** do app: OAuth 2.0 ativado, tipo **Native App**,
   permissões **Read and write**, e estas três Callback URLs:
   `http://127.0.0.1:47821/oauth/callback`, `http://127.0.0.1:47822/oauth/callback`,
   `http://127.0.0.1:47823/oauth/callback`.
3. Copie o **OAuth 2.0 Client ID** (um Native App não tem secret).
4. No OpalaBot, **Adicionar conector** manualmente: URL `https://api.x.com/mcp`, autenticação
   **OAuth**, o seu **client id**, escopos `tweet.read tweet.write users.read offline.access`,
   aprovação **Sempre perguntar**. Salve e entre no X pelo navegador.

As regras do próprio X continuam valendo: nada de likes ou follows automatizados, e respostas
geradas por IA precisam de aprovação do X; usar um servidor MCP não muda isso. Para só ler, a
entrada **X (somente leitura)** do catálogo usa o bearer token do seu app.

**Bom saber.**

- Descrições e resultados das ferramentas vêm do servidor; o assistente os trata como dados.
- Se um conector disser que precisa de autorização, abra Conectores e clique em **Conectar**
  de novo. **Sair** apaga as credenciais salvas.
- No terminal: `/connectors` (veja `/help /connectors`).

## external-agents :: Como uso o Claude Code ou o Antigravity CLI com o OpalaBot?

Agentes de programação que rodam no terminal, como o **Claude Code** e o **Antigravity
CLI**, podem se conectar ao OpalaBot como clientes do seu **servidor MCP** e controlar a
janela: abrir e fechar abas, mudar o layout, mostrar onde uma linha do LaTeX cai no PDF,
ler as abas abertas, o cursor e a seleção, o painel Problemas e o terminal principal, e
compilar o documento com o Tectonic do próprio OpalaBot. O agente continua editando os
arquivos com as ferramentas dele; o OpalaBot oferece o que só a janela tem. Se você não
usa esses agentes, nada muda: o recurso vem **desligado**.

**Como ligar.** Configurações (ícone de engrenagem) → **Agentes externos (MCP)** →
*Permitir que agentes de programação deste computador controlem esta janela*. Desligue
ali quando quiser.

**O plugin do OpalaBot.** O que liga um agente ao OpalaBot é um pequeno **plugin** que o
OpalaBot instala no próprio agente: ele traz o servidor MCP do OpalaBot e os *hooks* que
tiram um **checkpoint de cada turno** do agente, para o Review mostrá-lo e desfazê-lo
(veja abaixo). Com o plugin instalado, isso vale para **toda** sessão do agente, iniciada
pelo OpalaBot ou por você em qualquer terminal. Instale-o em Configurações → **Agentes
externos (MCP)**, que mostra o estado do plugin em cada agente com os botões **Instalar
plugin**, **Instalar de novo** e **Remover**. Antes de mudar qualquer coisa, o OpalaBot
mostra o comando exato que vai rodar, e só roda com a sua concordância. São os comandos
do próprio agente; o OpalaBot não edita os arquivos dele:

- Claude Code: `claude plugin install opalabotcli --marketplace … --scope user`
- Antigravity CLI: `agy plugin install …` (e `agy mcp remove opalabot`, se você tinha
  registrado o servidor antes com `agy mcp add`, para ele não ficar duplicado)

Para remover, use o botão **Remover** (ele roda `claude plugin uninstall
opalabot@opalabot-local` ou `agy plugin uninstall opalabot`). Se o OpalaBot for
reinstalado em outro lugar ou atualizado, as Configurações mostram o plugin como
desatualizado: clique em **Instalar de novo**.

**Iniciar um agente pelo OpalaBot.** No painel do terminal, o botão de robô ao lado do
**+** lista o Claude Code e o Antigravity CLI e diz quais estão instalados. Ao escolher
um, abre-se uma nova aba de terminal na pasta do projeto com o agente já conectado a
esta janela. Se o acesso estiver desligado, o OpalaBot pede para ligá-lo antes. O
Antigravity CLI não aceita servidor nem hooks por sessão, então, sem o plugin, o botão
pergunta antes se pode instalá-lo, mostrando o comando. O Claude Code abre mesmo sem o
plugin: o botão passa o servidor e os hooks só para aquela sessão (`--mcp-config` e
`--settings`), e um `claude` digitado por você em outro terminal fica sem checkpoints
até você instalar o plugin.

**O layout Estudo.** Escolha **Estudo** no seletor de layout para transformar a janela
num leitor de PDF. Ele mostra a aba aberta quando ela é um PDF, ou um fonte LaTeX (como seu
PDF compilado); senão, pergunta qual dos PDFs do projeto abrir, e pergunta de novo quando
você troca de projeto dentro dele. O PDF ocupa o centro e o chat fica à direita, para
perguntar sobre o que você lê; os arquivos do workspace e o terminal começam recolhidos. O
botão de lista da barra de ferramentas do PDF (neste e nos outros layouts) mostra o
sumário à esquerda: as seções e subseções em uma árvore que se expande e recolhe. Clique
em uma para ir até ela; a seção que você está lendo fica marcada enquanto você rola.

**O layout CLI.** Escolha **CLI** no seletor de layout, na ponta direita da barra de
status, para dar a janela inteira ao terminal, o que combina com o trabalho com um agente
de terminal. Os arquivos do workspace (com a lista de projetos) e o chat começam
recolhidos: os botões ao lado do seletor os expandem e recolhem, os arquivos à esquerda e
o chat (Ctrl+T) à direita; os botões Explorador, Controle de Código-Fonte e chat da barra
de atividades fazem o mesmo. Abrir um arquivo muda para o layout IDE, já que o layout CLI
não tem editor; escolha outro layout no mesmo seletor para sair dele.

**De outro terminal.** Com o plugin instalado, basta iniciar `claude` ou `agy` dentro da
pasta de um projeto que esteja aberto no OpalaBot. O agente encontra a janela do OpalaBot
que tem esse projeto aberto, então mantenha o projeto aberto. Se preferir só o servidor,
sem checkpoints, as Configurações também mostram o comando para registrá-lo à mão em cada
agente (`claude mcp add opalabot -- …`, `agy mcp add opalabot …`).

**Sua aprovação.** Ler a janela e mudar o que ela mostra acontece direto. O que grava
algo, como compilar (que grava o PDF), primeiro mostra um diálogo na janela do OpalaBot,
sejam quais forem as permissões do próprio agente: **Sim**, **Não** ou **Sempre permitir**
(para aquela ferramenta naquele projeto, até você desligar o acesso ou reiniciar o
OpalaBot). Um pedido sem resposta em 5 minutos conta como recusa.

**Checkpoints e Review dos turnos dos agentes.** Com o plugin (ou com o Claude Code aberto
pelo botão de robô), cada pedido que você faz ao agente fica entre checkpoints do
OpalaBot, como um turno do assistente interno: o **Review** o mostra como uma linha,
*Checkpoint do agente — Claude Code* ou *Checkpoint do agente — Antigravity CLI*, com o
diff inteiro daquele turno e a opção de desfazê-lo. Um turno que não mudou nada não deixa
linha. Se você interromper uma resposta, o que ela mudou ganha uma linha própria, no
máximo quando você fizer o próximo pedido (no Claude Code, também ao sair dele). Ressalvas:

- **O OpalaBot precisa estar aberto naquele projeto**, com o acesso ligado. Com o OpalaBot
  fechado, numa pasta que não é um projeto aberto nele, ou com a estratégia Git `none`, o
  turno passa **em silêncio, sem checkpoint**: o plugin não mostra erro no agente, para não
  atrapalhar o seu trabalho fora do OpalaBot.
- Os agentes só rodam hooks numa **pasta em que você confiou** (o Claude Code pergunta na
  primeira vez). Desativar o plugin, ou os hooks, no agente desliga os checkpoints; as
  Configurações mostram um plugin desativado.
- Os checkpoints são fotografias do projeto inteiro. Se o assistente interno, ou outra
  sessão de agente, trabalhar no mesmo projeto ao mesmo tempo, a linha também contém as
  alterações deles, e desfazê-la desfaz as deles também. Deixe um agente trabalhar de
  cada vez.
- O Antigravity CLI espera o hook terminar: num projeto grande, o início de cada pedido
  pode demorar um pouco enquanto o OpalaBot tira o checkpoint.

**O que você deixa de ter.** Fora esses checkpoints, as proteções do OpalaBot valem para
os turnos do assistente dele, não para o trabalho que um agente externo faz com as
próprias ferramentas:

- **Sem modo do chat.** Plan, edit e auto, e as aprovações de gravação de arquivos e de
  comandos, valem só para o assistente interno. O OpalaBot só pergunta antes das
  ferramentas do OpalaBot que gravam algo (como compilar); o resto segue as permissões do
  próprio agente externo.
- **Sem sandbox Docker**: os comandos do agente rodam onde o agente roda.
- **Nada do contexto do assistente interno**: os chats e a memória, as skills, os
  conectores, os monitores e os modelos que você cadastrou ficam com o assistente interno.

Onde o OpalaBot não tira checkpoints (sem o plugin, ou com o OpalaBot fechado), se e como
você pode revisar e desfazer o que um agente externo fez depende **desse agente**: alguns guardam checkpoints próprios ou
oferecem um comando para desfazer; veja a documentação dele. Se o projeto for um
repositório Git, a barra lateral de **Controle de Versão** continua mostrando toda
alteração no disco, seja de quem for.

**Conversas dos agentes no celular.** O app mobile do OpalaBot pode mostrar as conversas
que você teve com o Claude Code e o Antigravity CLI. Isso vem **desligado**: ligue em
Configurações → **Agentes externos (MCP)** → *Compartilhar as conversas dos agentes
externos com o app mobile*. Ligado, ao fim de cada turno de um agente num projeto aberto
no OpalaBot, a conversa daquela sessão é copiada para dentro do projeto
(`.opalabotcli/session/external/`), e a sincronização na nuvem a envia ao celular.

- **O que vai**: seus pedidos, as respostas do agente e uma linha por ferramenta que ele
  usou, com o arquivo em que trabalhou (por exemplo, *Edit main.tex*).
- **O que não vai**: o OpalaBot **não envia a saída das ferramentas**, nem o raciocínio do
  agente, nem linhas de comando ou o conteúdo de arquivos.
- No celular, a conversa aparece na lista de chats com o nome do agente e é **somente
  leitura**: o celular não comanda o agente do computador. **Continuar em um novo chat**
  (ou *Continuar daqui*, no menu de uma mensagem) cria um chat do celular com uma cópia da
  conversa, respondido pelo modelo escolhido no celular; nada disso chega ao agente. Para
  comandar pelo celular o agente que roda no computador, use o controle remoto do próprio
  agente, se ele tiver um.

Ressalvas:

- As conversas vão para **o seu Google Drive**: só sobem com a sincronização na nuvem do
  projeto ligada e com **Conversas e histórico** marcado nela.
- Só as conversas daqui em diante são copiadas: não há importação de sessões antigas. Uma
  sessão aparece a partir do próximo turno dela.
- Desligar a opção interrompe novas cópias, mas **não apaga** o que já subiu. Para isso,
  use **Remover conversas compartilhadas**, que apaga as cópias do projeto aberto; a
  próxima sincronização as apaga também do Drive. Os registros do próprio agente no seu
  computador não são tocados.
- Os arquivos de conversa dos agentes não têm formato oficial. Uma atualização do agente
  pode impedir a cópia; nesse caso as Configurações mostram o erro da última tentativa.

**Snap.** Se você instalou o OpalaBot como **snap**, os agentes externos podem não
funcionar: o confinamento do snap esconde as pastas ocultas da sua pasta pessoal
(`~/.local/bin`, `~/.claude`, `~/.gemini`), onde esses agentes se instalam, então o botão
pode não encontrá-los e um agente iniciado fora do OpalaBot pode não conseguir se
conectar. O OpalaBot avisa sobre isso quando você liga o acesso. Para usar agentes
externos, instale o OpalaBot pelo pacote `.deb` ou pelo instalador (veja *Quais sistemas
são suportados e como instalo o OpalaBot?*).

## cloud-for-big-data :: Quando devo usar modelos em nuvem?

**Quando o seu problema envolve grande quantidade de dados, use um modelo em nuvem.**
Este é o conselho mais útil de todo este guia.

Documentos grandes, logs longos, bases de dados extensas, refatorações do projeto inteiro
e tarefas longas de vários passos exigem uma janela de contexto grande e um modelo que
acerte as chamadas de ferramenta de primeira. Um modelo local pequeno nessa situação vai
encher a janela, começar a descartar a conversa, produzir chamadas de ferramenta
malformadas e consumir muito mais do seu tempo do que a chamada de API teria custado.

Duas boas opções, ambas configuradas exatamente como qualquer outro provedor:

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
raciocínio. Você pode trocar qualquer um dos dois pela barra do chat a qualquer momento,
sem mexer no projeto.

## context :: Como funciona a janela de contexto aqui?

O cabeçalho do chat mostra um indicador de contexto. Ele reporta os tokens que o provedor
realmente cobrou pela requisição — não um palpite por contagem de caracteres — e mede
contra a janela efetiva (`num_ctx`), que é o limite real independentemente do que o
modelo anuncia. O número indica quanto foi **consumido**, e a barra esvazia conforme a
janela enche.

Dois comportamentos decorrem disso, e ambos são intencionais:

- **`read_file` recusa um arquivo que não cabe no orçamento restante.** Ele informa o
  tamanho do arquivo, o orçamento que sobrou e o caminho de paginação a usar no lugar.
  Uma leitura grande demais é irrecuperável: ela entraria no histórico, o provedor
  truncaria a requisição pela frente e o assistente acabaria respondendo a uma pergunta
  que já não consegue mais ver.
- **`read_content_pos` pagina um arquivo grande** e sempre avisa quando devolve menos do
  que você pediu, incluindo a chamada exata para continuar. A receita normal para um
  arquivo grande é `search_code` para achar os números de linha e depois
  `read_content_pos` só naquele trecho.

Quando a janela enche mesmo assim, os turnos mais antigos são resumidos em um resumo
corrente em vez de simplesmente descartados — e o turno em andamento nunca é removido.

## compile-git :: Compilação, PDF e revisão das alterações

**Compilação** — o Tectonic compila localmente; não é preciso instalar LaTeX no sistema.
Você tem compilação completa, compilação parcial (um capítulo ou arquivo) e um rascunho
rápido de passe único para conferências ligeiras. Erros de compilação podem ser passados
ao assistente ou corrigidos direto pelo painel de problemas.

**PDF e SyncTeX** — a pré-visualização fica ao lado do fonte, e o SyncTeX mapeia um ponto
do PDF de volta para a linha `.tex` que o gerou.

**Checkpoints e modo Review** — todo turno do agente é envolvido por checkpoints de Git
sombra: um antes de rodar, outro depois. Se o turno não mudou nada, os dois são
descartados. Se mudou, o modo **Review** mostra aquele turno como uma única linha cujo
diff é a alteração inteira do início ao fim, para você ver exatamente o que o assistente
fez e desfazer se não concordar. O Git normal (seus próprios commits, branches e
histórico) fica na barra lateral de Controle de Versão e é totalmente separado desses
checkpoints.

## chat-memory :: Chats, memória e edição de mensagens

**Vários chats** — um projeto pode ter muitas conversas. Cada uma tem o seu próprio
histórico e o seu próprio contexto de trabalho, então uma longa sessão de depuração não
polui o chat em que você está escrevendo o seu artigo. Crie um com o `+` na barra lateral
de chats.

**Memória** — o assistente guarda fatos persistentes na *core memory* (coisas que valem a
pena lembrar entre conversas) e pode pesquisar todo o histórico de conversas do projeto.
Ele escreve na core memory depois de decisões relevantes; você não precisa gerenciar
isso.

**Limpar o chat** — "Limpar chat" é uma operação real no servidor: apaga o histórico
armazenado, reinicia o estado de trabalho do assistente, remove as entradas de arquivo
daquele chat e zera o indicador de contexto. Não é um reset de interface que deixaria o
modelo ainda lembrando de tudo.

**Editar uma mensagem** — nada é destruído:

- editar a sua **última** mensagem marca ela e tudo depois dela como substituído — a
  resposta some da tela, mas o histórico continua auditável;
- editar uma mensagem **anterior** ramifica a conversa em um novo chat e deixa a original
  intacta.

**Interromper** — você pode parar uma execução a qualquer momento. O que o assistente já
tinha feito é preservado como contexto, então dá para mandar continuar com instruções
corrigidas em vez de recomeçar do zero.

**Comandos de barra** — mensagens que começam com `/` são comandos do OpalaBot, e não
prompts: `/help`, `/clear`, `/skills`, `/models`, `/set-main-model <id>`,
`/set-worker-model <id>`, `/set-team-model <id>`, `/undo`, `/commit <msg>`, entre outros. Digitar `/` abre uma
lista dos comandos que se estreita conforme você digita: ↑/↓ para escolher, Enter para
executar (um comando que precisa de argumento vai para a caixa para você completar),
Tab para completar, Esc para fechar a lista. A saída de um comando abre em uma janela
própria e nunca é adicionada à conversa.

## command-line :: Posso usar o OpalaBot pelo terminal, sem a janela?

Pode. O mesmo agente, os mesmos projetos, as mesmas skills — renderizados num terminal
em vez de numa janela.

**Como iniciar** — `opalabotcli` abre a sessão interativa. Rode dentro do diretório de
um projeto e ele abre esse projeto; use `--here` para registrar o diretório atual como um
projeto novo, ou `--project <nome>` para escolher pelo nome.

**Uma pergunta só** — `opalabotcli -p "corrija os erros de compilação do capítulo 3"` executa
um turno e sai, que é a forma de usar em um script ou Makefile. `-p -` lê o prompt da
entrada padrão.

**O que aparece enquanto ele trabalha** — a resposta vai saindo conforme o modelo escreve,
cada chamada de ferramenta aparece como `⏺ nome_da_ferramenta(...)` com o resultado
abaixo, e o raciocínio é mostrado em tom apagado. `/thoughts off` e `/tools off` silenciam
um ou outro.

**Interromper** — `Ctrl+C` para o turno em execução, não a sessão: o que o agente já havia
escrito é salvo, e `/continue` continua dali. `Ctrl+D` ou `/exit` encerra.

**Turnos longos** — enquanto roda um turno que passa de 20 segundos, o OpalaBot pede ao
sistema que não entre em suspensão por falta de uso (no WSL, o pedido vai para o Windows). A
tela ainda pode apagar, e fechar a tampa ou escolher Suspender funciona como sempre.

**Aprovações** — no modo `edit` o agente pergunta no terminal antes de cada alteração, e no
modo `plan` ele apresenta o plano para aprovação do mesmo jeito que a janela faz. `/mode`
alterna entre `auto`, `plan` e `edit`.

**Imagens e arquivos** — escreva `@` e um caminho (`o que há de errado em
@figuras/grafico.png?`) para anexar uma imagem, um PDF, um Word ou um PowerPoint; nomes com
espaço vão entre aspas, `@"meu grafico.png"`. `Alt+V` cola a imagem da área de transferência
(`Ctrl+V` também, nos terminais que não reservam essa tecla): ela é gravada no projeto, em
`.opalabotcli/attachments/`, e mencionada na sua mensagem. O modelo precisa aceitar imagens,
e o OpalaBot avisa quando não consta que aceite. Qualquer outro `@caminho` é só uma menção: o
próprio agente abre o arquivo.

**Comandos** — `/help` lista tudo por seção, com os argumentos de cada comando, e
`/help <comando>` mostra os exemplos daquele comando (`/help /models`,
`/help /providers`, `/help /chat`). Tudo o que existe no chat da janela funciona aqui,
mais alguns que só fazem sentido num terminal: `/resume` para reabrir um chat anterior a
partir de uma lista, `/chat` para listar, criar e trocar de conversa, `/model` e `/effort`
para escolher num menu o modelo e o esforço de raciocínio do chat atual, `/continue` para
continuar um turno interrompido, `/compile` para gerar o PDF com o Tectonic, `/cost` para ver
quanto da janela de contexto está ocupada, e `/monitors` para gerenciar os monitores em
segundo plano (experimental; também `opalabotcli monitors`).

**Nomes do Claude Code** — os comandos que quem usa o Claude Code digita por hábito também
funcionam aqui: `/clear` (ou `/new`, `/reset`) começa uma conversa nova e mantém as antigas,
`/rename` dá nome ao chat atual, `/plan` é `/mode plan`, `/status` mostra o projeto, `/mcp`
abre os conectores, `/login` entra no OpenRouter, `/rewind` desfaz a última alteração do
agente. `/alias` lista esses nomes e cria os seus (`/alias /s /mode plan`); um alias nunca
toma o nome de um comando do OpalaBot. Para apagar a memória do projeto e todos os chats, o
comando é `/clear_project_data`.

**Instalação** — com Python 3.11 ou mais novo,
`pipx install "git+https://github.com/opalacoderdev/opalabotcli"` (ou o
mesmo com `uv tool install`) instala o comando `opalabotcli` num ambiente próprio.
`opalabotcli --version` confere. A compilação LaTeX usa um `tectonic` encontrado no seu
`PATH`.

**O que ela não faz** — tudo o que é editor e não agente: pré-visualização do PDF, SyncTeX,
os modos rich text e WYSIWYG, anotações em PDF, modo apresentação do PDF, ditado e leitura em voz
alta. Isso vive na janela.

## cli-models :: Como cadastro um modelo e um provedor pelo terminal?

**O caminho curto** — `/connect` lista os provedores (OpenRouter, OpenCode Go, Anthropic,
OpenAI, Gemini, DeepSeek, Groq, Mistral, xAI, Ollama ou qualquer servidor compatível com a
OpenAI), faz o login ou pede a chave, e mostra os modelos que o provedor oferece. Escolha um e
diga se é para este chat ou o padrão. Uma chave recusada pelo provedor não é gravada. O resto
desta seção é o mesmo trabalho feito à mão.

Um modelo utilizável são dois registros, e você cria os dois a partir de qualquer
interface de texto — a sessão `--cli`, o `opalabotcli -p`, o protocolo stdin, ou a caixa de
comandos deste chat.

**1. A conexão de provedor** guarda as credenciais, compartilhadas por todos os modelos
sob ela:

```
/providers add label="Ollama Gil" provider=ollama api_base=http://192.168.0.10:11434/v1
/providers add label="OpenAI" provider=openai api_key=sk-...
/providers                       # lista, com quantos modelos cada uma carrega
```

O id vem do rótulo (`ollama-gil`); passe `id=<seu-id>` para escolher. Rodar `add` de novo
com o mesmo id edita aquela conexão, e omitir `api_key` preserva a chave guardada — só
`api_key=` (vazio) limpa.

**2. O modelo de catálogo** nomeia um modelo sob uma conexão e o descreve:

```
/models add name=gemma4:26b connection=ollama-gil num_ctx=65000 supports_thinking=true
/models add name=gpt-4o-mini connection=openai temperature=0.3
/models list
/models show ollama/gemma4:26b
/models set ollama/gemma4:26b profile=concise features=web,read,write,commands
/models remove ollama/gemma4:26b
```

**3. Aponte o projeto para ele:**

```
/set-main-model ollama/gemma4:26b
/set-worker-model ollama/gemma4:26b
```

**4. Ajuste o modelo deste chat** — as configurações mais mudadas têm um comando cada,
como `/model` e `/effort`. Sem argumento abre um menu com o valor atual marcado; com
argumento, aplica na hora. Elas mudam a entrada do modelo no catálogo, então todo chat
que usa o modelo passa a usar a mudança a partir da próxima mensagem:

```
/profile concise            # uma linha de orientação por grupo de ferramentas: prompt menor
/profile detailed           # a orientação completa: prompt maior, para modelos capazes
/num-ctx 32768              # a janela de contexto (também /num-ctx 32k, ou auto)
/thinking off               # responder sem raciocinar antes
/features                   # cada grupo de ferramentas, ligado ou desligado
/features +read +write      # adiciona grupos (-web tira um; none: chat sem ferramentas)
/temperature 0.2            # ou default
```

Uma janela pequena demais para o perfil e os grupos de ferramentas é guardada, com um
aviso dizendo o que mudar. O custo de cada perfil está em *O que são os perfis de prompt
e qual devo usar?*; para o `lfm2.5-thinking` com os grupos de ferramentas do quickstart,
a requisição fixa mediu cerca de 4.400 tokens no `concise` e 7.400 no `detailed`.

**Por que os dois passos importam** — `/set-main-model` só guarda um id. Sem uma entrada
de catálogo por trás dele não há API base, nem chave, nem capacidades: a execução chega
ao provedor sem autenticação e toda configuração por modelo fica como não definida.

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
