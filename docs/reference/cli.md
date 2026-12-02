# Reference: CLI `core/src/guia.py` / `core/bin/guia.ps1`

Wrapper PowerShell `core/bin/guia.ps1` localiza o Python adequado e invoca `core/src/guia.py`. Tudo aqui vale para ambos.

## Subcomandos

### `init`

```powershell
.\core\bin\guia.ps1 init [--project-name "nome-do-projeto"] [--locks adicoes|testes|nenhum] [--no-locks] [--force]
```

Inicializa o Guia Fluxo no projeto atual. Sempre semeia `.guia/` (JSONs vazios, `process.json` com o nome do projeto, `demand-title.txt` zerado). Por padrao tambem deploya, a partir do `templates/` do plugin (`${CLAUDE_PLUGIN_ROOT}/templates/`), a config de lock por-projeto e o hook:

- `.guia/locks/registry.yaml`, `.guia/locks/lock-ignore.txt`
- `.githooks/commit-msg` + `git config core.hooksPath .githooks` (so se ainda nao definido)

Idempotente e **nunca clobbera** arquivos existentes (imprime `+` para escritos e `=` para preservados). `--locks <perfil>` escolhe o registry de travas (D-158): `adicoes` (default) = todo arquivo novo exige `[unlock:adicoes-exigem-autorizacao]`; `testes` = testes existentes travados para modify/delete/rename (`testes-sao-contrato`), arquivo novo e producao livres; `nenhum` = registry vazio com o hook instalado. Se o registry ja existe, o perfil nao e aplicado (aviso) sem `--force`. `--no-locks` faz so o seed de `.guia/`; `--force` sobrescreve. No Claude Code o auto-init ja cria `.guia/` no primeiro comando — rode `init` para optar pelos locks.

### `upgrade`

```powershell
.\core\bin\guia.ps1 upgrade [--dry-run]
```

Migra um projeto **existente** do layout antigo (pre-D-055/D-056) para o atual: `FEATURES.md` (raiz) → `.guia/DEMANDAS.md`, `features/registry.yaml` → `.guia/locks/registry.yaml`, `features/lock-ignore.txt` → `.guia/locks/lock-ignore.txt`, e remove `features/` se ficou vazio. Usa `git mv` quando o arquivo esta rastreado (preserva historico de rename). Idempotente: NOOP quando nada ha pra mover. `--dry-run` lista o plano sem mutar. Recusa (exit 1) se algum destino ja existe — resolva a mao e re-rode. Distinto de `init` (setup virgem), `/plugin update` (atualiza o plugin) e `backlog migrate` (`B-NNN` legacy).

### `doctor`

```powershell
.\core\bin\guia.ps1 doctor
```

Sanity check: confirma layout, dependencias e que os arquivos esperados existem. `.guia/process.json` (configuracao) e obrigatorio; `tasks.json`, `backlog.json` e `current-task.json` (estado) ausentes geram so aviso, porque o estado pode estar fora do git (checkout limpo do CI) ou o projeto ainda nao ter demandas (D-106). `--strict` promove avisos a erro.

**Fatos de entrega (`--delivery`, D-117).** `doctor --delivery [--json]` lista, cada um com a fonte: remoto GitHub, `gh` autenticado, protecao da base (checks exigidos, `strict`, `enforce_admins`, historico linear), metodos de merge e auto-merge, workflow de auditoria (`issue_comment` que grava status, e o contexto), agregador de CI (job com `if: always()` e `needs`), CHANGELOG (Keep a Changelog, `[Unreleased]`, pasta de fragmentos), release (`bin/release.*`, workflow de tag, `VERSION`) e hooks. So leitura, pelo `gh` (nada de token proprio); fato que nao pode ser lido vem vazio com uma nota. Nos testes, `GUIA_GH_FIXTURE` aponta um JSON com as respostas do `gh api`.

**Deriva (`--delivery`, D-118).** No modo `pr`, os fatos sao comparados com o que o processo precisa, e cada diferenca vira aviso `deriva: ...` (e `drift` no JSON): sem protecao na base; status da auditoria fora dos checks exigidos (o merge passa sem auditoria); `delivery.audit.statusContext` diferente do que o workflow grava (todo PR trava); agregador de CI nao exigido; `strict` ou `enforce_admins` desligados; squash desligado; auto-merge ligado. `--strict` reprova. No modo `direct`, nada a comparar.

**Hook `commit-msg` (D-115).** Num repositorio git, o `doctor` confere se o hook das travas vai rodar no worktree onde o comando roda: avisa quando `core.hooksPath` aponta para `NUL`/`/dev/null` (hooks desligados), quando a pasta configurada nao tem `commit-msg`, quando o `config.worktree` diverge da config comum (com `extensions.worktreeConfig`), e quando um projeto com travas nao tem hook configurado nem `commit-msg` em `.git/hooks`. Sao avisos; `--strict` reprova.

### `feature`

```powershell
.\core\bin\guia.ps1 feature "Titulo curto" --context "Motivo e escopo" `
    [--status backlog|planned|in-development]
```

Cria `D-NNN` com `kind=feature` (emoji ✨), atualiza `.guia/tasks.json`, `.guia/current-task.json` e `.guia/DEMANDAS.md`. Imprime `NOME DA DEMANDA: D-NNN ✨ - #DEV - ...`.

`--status` (ADR-0011 Fase 3) controla o estado inicial: `backlog` parqueia sem catalogar; `planned` triada mas nao iniciada; `in-development` (default) ja em curso.

### `bug`

```powershell
.\core\bin\guia.ps1 bug "Sintoma curto" --context "Impacto e reproducao" `
    [--status backlog|planned|in-development]
```

Cria `D-NNN` com `kind=bug` (emoji 🐛). Substitui o antigo `issue`, removido na Fase 4 do ADR-0011 — o nome `issue` colidia com o sentido guarda-chuva da industria.

### `chore`

```powershell
.\core\bin\guia.ps1 chore "Titulo curto" --context "O que e por que" `
    [--status backlog|planned|in-development]
```

Cria `D-NNN` com `kind=chore` (emoji 🧹). Use para manutencao que merece rastro mas nao e feature nem bug: refactor pequeno, atualizar dependencia, ajustar build/lint, organizar pasta.

### `epic` (D-049)

```powershell
.\core\bin\guia.ps1 epic "Titulo do epico" --context "Por que isso virou epic"
.\core\bin\guia.ps1 feature "Sub-tarefa" --under E-001    # cria D-NNN filho de E-001
.\core\bin\guia.ps1 status E-001                          # arvore agregada
.\core\bin\guia.ps1 finish E-001                          # SO fecha quando todos os filhos forem terminais
```

Cria um Epic `E-NNN` (emoji 🎯) — orquestrador de stories. Numeracao independente de `D-NNN`. `--under E-NNN` em feature/bug/chore cria a story como filho. `status E-NNN` imprime arvore agregada (`Progresso: closed/total`). `finish E-NNN` e **recusado** enquanto qualquer filho estiver em status nao-terminal (Validada / Finalizada / Resolvida / Cancelada contam como terminais — mesmo set do D-067). **Hierarquia de 2 niveis** (sem epics aninhados); `parentId` e imutavel apos criacao. `cancel E-NNN` **nao** cascateia: filhos seguem como estao.

### `backlog`

```powershell
.\core\bin\guia.ps1 backlog add "Ideia futura" --context "Quando pode ser util"
.\core\bin\guia.ps1 backlog list
.\core\bin\guia.ps1 backlog migrate [--dry-run] [--force]
.\core\bin\guia.ps1 backlog resolve D-NNN [--reason "Por que saiu do backlog"]
```

`add` cria `D-NNN` com `kind=feature` (default) e `status=Backlog` em `.guia/tasks.json` (ADR-0011 Fase 2: backlog.json deixou de ser source-of-truth para novas entradas). Nao entra em `.guia/DEMANDAS.md` ate ser promovido.

`list` une fontes: `tasks.json` com `status=Backlog` primeiro, depois itens legacy de `backlog.json` (`B-NNN`). Itens resolvidos (`resolve`) nao aparecem.

`migrate` (Fase 2): copia itens `B-NNN` legacy de `backlog.json` para `tasks.json` preservando o ID. `--dry-run` (default) so lista o plano; `--force` aplica e esvazia `backlog.json`. Idempotente: pula itens cujo ID ja existe em `tasks.json`.

`resolve` retira do backlog ativo um item ja entregue por outra demanda (ou obsoleto), sem promover: marca `status=Resolvida` + `resolvedAt` (+ `resolution` se `--reason`) e o item some de `list`, preservado no arquivo para historico. Funciona nas duas fontes (`D-NNN` em `tasks.json` e `B-NNN` legacy). Idempotente. Diferente de `cancel` (que e para task em andamento) e de `promote` (que inicia o trabalho).

### `promote`

```powershell
.\core\bin\guia.ps1 promote <id> --kind {feature|bug|chore} `
    --assessment "Avaliacao curta" `
    --plan "Plano de execucao" `
    [--worktree]
```

Promove um item de backlog para `Em desenvolvimento`. Aceita `<id>` em dois formatos: `D-NNN` (task em `tasks.json` com `status=Backlog`) ou `B-NNN` legacy (em `backlog.json`).

- **D-NNN**: promote in-place. ID preservado; `status` muda para `Em desenvolvimento`; `kind` atualizado via `--kind`.
- **B-NNN legacy**: cria task nova `D-NNN` com `backlogId=B-NNN` apontando para o legacy; o B-NNN e removido de `backlog.json`.

Quando `--worktree` e passado, `finish` removera a worktree associada.

**Importante:** o agente nao deve invocar `promote` sem antes seguir o fluxo de avaliacao. Ver [how-to/promover-backlog.md](../how-to/promover-backlog.md).

### `plan`

```powershell
.\core\bin\guia.ps1 plan <id> [--note "Por que esta planejando"] [--step "passo"]... [--brief-file <arquivo> | --brief "texto"]
```

Move task para `Planejada` (triada mas nao iniciada — ADR-0011 Fase 3 / B-017). Aceita transicao de `Backlog` ou `Em desenvolvimento`. Falha em estados terminais ou se ja `Planejada`.

**Plano de execucao (`--step`, D-192).** Cada `--step` acrescenta um passo ao plano da demanda (`executionPlan`, o mesmo campo do `promote --plan`). Numa demanda ja `Planejada` ou `Em desenvolvimento`, `plan <id> --step ...` so grava o plano, sem mudar a etapa. `status` e o painel avisam quando uma demanda `Planejada`/`Em desenvolvimento` nao tem plano.

**Explicacao ao dono (`--brief`/`--brief-file`, D-205).** O plano contado ao dono em linguagem acessivel (skill `explica-como-professor`), antes do codigo; o arquivo e Markdown UTF-8. Grava (ou reescreve) `briefing` da demanda com a mesma regra do `--step`: numa demanda ja `Planejada`/`Em desenvolvimento` so grava. Com `briefing.required: true` no `process.json`, o `next` responde `brief` e o `ready` recusa enquanto ela falta.

### `start`

```powershell
.\core\bin\guia.ps1 start <id> [--note "Comecando agora porque..."] [--step "passo"]... [--brief-file <arquivo> | --brief "texto"]
```

`--step` (repetivel, D-192) grava o plano junto com o inicio; sem plano, o `start` avisa como grava-lo. `--brief`/`--brief-file` (D-205) grava a explicacao ao dono; quando exigida e ausente, o `start` tambem avisa.

Move task para `Em desenvolvimento`. Aceita transicao de `Backlog` (atalho que pula `Planejada`) ou `Planejada`. Pressupoe que a triagem (kind) ja foi feita — para triar avaliando feature/bug/chore, use `promote`.

### `status`

```powershell
.\core\bin\guia.ps1 status
.\core\bin\guia.ps1 status D-NNN [--json]
.\core\bin\guia.ps1 status --all
```

Mostra a tarefa atual e o titulo da demanda corrente (`NOME DA DEMANDA: ...`). **Legivel por padrao (D-192):** etapa, tipo, modelo, branch, PR e chat no cabecalho; depois contexto, plano, arquivos, resumo, validacoes, pendencias, Pedido -> Teste e as etapas pelas quais a demanda passou (reconstruidas dos carimbos `createdAt`, `startedAt`, `readyAt`, PR, auditoria, bloqueios e fechamento). Sem plano numa demanda `Planejada`/`Em desenvolvimento`, avisa. A explicacao ao dono (D-205) aparece em "Explicacao ao dono"; quando o projeto a exige e ela falta, avisa tambem. `--json` imprime a task crua, como antes da D-192, seguida da linha `NOME DA DEMANDA` - e o formato para scripts. Epico continua com a arvore agregada.
Demanda `Integrada` ha mais de `autonomy.autoFinish.remindAfterDays` dias (padrao 3) aparece com a pergunta "fechar?" (D-135, R7).

`--all` (B-014) imprime o quadro de todas as tasks `Em desenvolvimento`, marcando a `current`. Se houver mais de uma ativa ao mesmo tempo, avisa sobre a ambiguidade do `current-task.json` global (B-018) — comandos sem id explicito podem pegar a task errada.

### `ready`

```powershell
.\core\bin\guia.ps1 ready D-NNN `
    --file <caminho> [--file <outro>] `
    --summary "Resumo do que foi feito" `
    --validation "Comando ou check feito"
```

Move a task para `Aguardando validacao`. Gera relatorio em `.guia/reports/`. Imprime `NOME DA DEMANDA: D-NNN - #VALIDACAO - ...`.

### `finish`

```powershell
.\core\bin\guia.ps1 finish D-NNN `
    --file <caminho> [--file <outro>] `
    [--no-commit] `
    [--lock --lock-id <slug>] `
    [--docs-touched <path> ...] `
    [--docs-skip "<motivo>"] `
    [--quality-checked] [--quality-skill <nome> ...] [--quality-finding "<acao>" ...] `
    [--quality-skip "<motivo>"]
```

Marca como `Validada`, sugere `#FINALIZADO` e commita por padrao. Com `--lock`, registra os arquivos da task em `.guia/locks/registry.yaml` sob o slug informado.

**Commit escopado aos arquivos da demanda (D-105).** Com varios chats/agentes na mesma copia de trabalho, o `finish` engolia codigo de outras demandas no commit de encerramento (`git add -A` da arvore + `git commit` sem pathspec selavam o index inteiro); o paliativo era `--no-commit` + staging manual. Agora: (1) o conjunto de arquivos vem **so de `--file`** (ou do que um `ready` anterior acumulou), nunca inferido de `git diff HEAD`; e (2) o commit e **escopado ao pathspec** (`git commit -- <files>`), entao arquivo de outra demanda ja `git add`-ado fica intacto, de fora do commit. Um `finish` que **commita** sem nenhum arquivo de produto declarado e **recusado** com pedido de `--file` (evita commitar so o bookkeeping e deixar o codigo de fora); epicos ficam de fora do gate, e `--no-commit` (dry close) nao exige `--file`. O `--no-commit` deixa de ser necessario como isolamento — sobrevive so como fechamento sem commit.

**Id explicito obrigatorio + guard de status (D-103).** Diferente dos outros verbos, `finish` **nao** cai no `current-task.json` global quando o id e omitido. Esse ponteiro e unico por copia de trabalho: outra sessao/chat na mesma pasta pode te-lo driftado para uma demanda que este chat nunca tocou — e um `finish` sem id ja finalizou a task errada por causa disso (o ponteiro apontava para uma D-NNN em `Backlog` de outro chat). Como o motor nao tem conceito de "chat", quem sabe qual demanda este chat conduz e o agente, que **deve passar o id explicito** (`finish D-NNN`, deduzido da conversa, nao do ponteiro). Sem id, o comando **recusa** e lista as candidatas em `Aguardando validacao`. Alem disso, `finish` so aceita demanda em estado **finalizavel** — `Aguardando validacao` ou `Em desenvolvimento`; `Backlog`/`Planejada` precisam de `start`/`ready` antes, e estados terminais ja foram fechados. O aviso do `status --all` (B-018) continua, mas o gate real do fechamento vive aqui.

**Modo `pr` nao commita; o finish e uma transacao (D-111).** Com `delivery.mode: "pr"`, o `finish` so fecha o estado: o codigo chega a `main` pelo squash do PR. `commitByDefault` e ignorado e `--commit` e recusado. Em qualquer modo, arquivo ignorado pelo `.gitignore` (o `.guia/DEMANDAS.md` local, por exemplo) sai do pathspec do commit em vez de aborta-lo (D-579), e se o commit falhar a demanda volta **inteira** ao estado anterior - status, registro de docs e de qualidade, resumo, arquivos - e a trava criada por `--lock` e desfeita.

**Demanda pela branch no modo `pr` (D-110).** Com `delivery.mode: "pr"`, dentro de uma branch de demanda (`d-NNN-slug`, `e-NNN-slug`) os verbos sem id (`status`, `ready`, `finish` e os demais que usam a demanda atual) resolvem para a `D-NNN` da branch, **antes** do `current-task.json`: a branch e do worktree desta sessao, nao um ponteiro compartilhado. O motor avisa no stderr (`demanda D-NNN resolvida pela branch ...`). Branch sem o padrao, id inexistente, modo `direct` ou arvore principal: tudo como antes. `cancel` continua exigindo id.

**`finish` e acao do usuario (regra de comportamento, D-098).** Fechar e commitar e sempre decisao do desenvolvedor: o agente so roda `finish` quando o usuario solicita `/guia:finish` ou autoriza explicitamente, e **nunca** dispara por conta propria - o fluxo padrao da IA termina no `ready`. Isso e uma **regra de comportamento** (documentada na skill, no AGENTS.md e no CLAUDE.md), nao um parametro: `finish` nao exige env nem flag. (A D-098 removeu o gate por env `GUIA_HUMAN_FINISH` que a D-080 havia introduzido - mandar variavel era ruim e o motor nao consegue distinguir um agente de um humano sem um sinal artificial, entao o controle vive na instrucao do agente, nao no CLI.)

**Hook de docs (F-010).** Antes do fechamento, `finish` consulta `.guia/docs-map.yaml` (se existir) e computa candidatos de doc a atualizar. Quando ha candidatos, voce precisa registrar um dos flags abaixo, senao o comando aborta:

- `--docs-touched <path>` (repetivel): docs que voce atualizou nesta task.
- `--docs-skip "<motivo>"`: avaliou os candidatos e nada precisou mudar - escreva o motivo curto.
- `--docs-checked`: confirmacao explicita de que revisou (use em ultimo caso, ou junto com `--docs-touched`/`--docs-skip`).

O resultado fica em `task.docsReview` no `.guia/tasks.json`. Quando `.guia/docs-map.yaml` nao existe, o hook vira no-op com aviso no stderr. Detalhes em [`docs-map.md`](docs-map.md) e [`docs/how-to/manter-docs-atualizados.md`](../how-to/manter-docs-atualizados.md).

**Gate de qualidade (D-095).** Antes de fechar, `finish` forca uma validacao consultiva de qualidade do que foi feito (alem dos `validationCommands`). Quando arquivos de *produto* mudaram (qualquer coisa fora de `.guia/`), o comando recusa o fechamento ate o agente confirmar que rodou as skills de qualidade sobre `modifiedFiles`. Skills sao acionadas pelo **agente**, nao pelo Python: o core sinaliza+exige (imprime os arquivos, as dimensoes (a)–(e) e as skills candidatas — `clean-code-review`, `clean-architecture-guardian`, `tdd-dotnet`, `valida-pasta`/D-085) e a skill `guia:finish` instrui o agente a rodar e refatorar se preciso. Flags:

- `--quality-checked`: confirma que a validacao consultiva rodou sobre o que mudou.
- `--quality-skill <nome>` (repetivel): skill de qualidade acionada (ex.: `clean-code-review`).
- `--quality-finding "<acao>"` (repetivel): achado/refatoracao aplicada.
- `--quality-skip "<motivo>"`: nada a avaliar (ex.: alteracao trivial) — pula o gate com justificativa.

O resultado (skills, achados, dimensoes, ou skip) fica em `task.qualityReview` no `.guia/tasks.json`. O gate e no-op quando so `.guia/**` mudou ou quando `finish.qualityGateByDefault` e `false` no `.guia/process.json` (default `true`). Distinto de **D-088** (avalia DDD/SOLID ao criar LOCK) e reusa **D-085** (`valida-pasta`).

### Skills por etapa (`--skill-ran`, `--skill-missing`)

`ready`, `finish` (etapa `quality`) e `commit-message` (etapa `commit`) anunciam no stderr a skill da etapa, lida de `skills.<etapa>` no `process.json` (D-114, R12). O agente confere se ela existe na sessao e registra: `--skill-ran <nome>` / `--skill-missing <nome>` (repetiveis) em `ready` e `finish`; no `finish`, `--quality-skill` tambem conta como `ran`. Etapa com `null` registra `disabled`. O portao de qualidade do D-095 continua exigindo `--quality-checked` ou `--quality-skip`; so a lista de candidatas vem da configuracao.

### `ship`

```powershell
.\core\bin\guia.ps1 ship [D-NNN] --body "o porque" [--subject "..."] [--unlock-reason "..."] [--no-changelog "motivo"]
```

Modo `pr` (D-122): leva a demanda do worktree ao PR. Confere, **antes de qualquer efeito**: modo `pr`, branch de demanda, arvore limpa, tabela Pedido -> Teste (`ready --request-test "pedido :: teste"`, obrigatoria salvo `delivery.pr.requestToTest = false`), fragmento de CHANGELOG quando `delivery.changelog.style = fragments` (ou `--no-changelog "motivo"`, que vai para o PR) e o portao `delivery.gate.full` (sem portao, avisa; tree que ja passou nele - `gate` ou ship anterior - nao roda de novo, `--rerun-gate` forca, D-182). **Re-ship enxuto (D-215):** o portao recebe o contexto pelo ambiente - `GUIA_GATE_MODE` (`delta` ou `full`), `GUIA_GATE_BASE` (o ultimo head desta demanda que passou o portao **completo**, de `.guia/gate-passed.json`; vazio quando nao ha) e `GUIA_GATE_REASON` (por que e completo, so para o log). **Regras do lado do projeto:** decida **so** por `GUIA_GATE_MODE == "delta"` - a base vem preenchida tambem no modo `full` quando ha passagem anterior - e trate modo ausente ou desconhecido como `full` (o CI e o terminal rodam o portao sem o Guia). O modo e `delta` so quando tudo vale: a demanda ja foi enviada (o **primeiro ship e sempre completo**), ha passagem completa dela ancestral do HEAD, a base do PR (merge-base com a `baseBranch`) nao mudou desde essa passagem, e o delta e pequeno pela **mesma regua da reauditoria** (D-207/D-211): caminho sensivel, binario, `[unlock:]` novo, mais de `delivery.audit.deltaMaxLines` linhas ou mais da metade do PR forcam `full`. Rebase ou amend que tira o head da passagem do historico tambem. No delta roda `delivery.gate.delta` quando o projeto tem um; senao o proprio `gate.full`, que le o modo pelo env. `--full-gate` forca o completo. O ship imprime o modo e o motivo; falha recusa com `[modo delta|full]`. **O CI do PR continua o juiz completo do merge** - o delta so encurta o portao local. Depois: empurra a branch, abre ou atualiza o PR (titulo = assunto do commit; corpo = o porque, a tabela, a demanda e `delivery.pr.footer`), grava a mensagem de squash em `.guia/queue/<ID>.msg` (com as marcas `[unlock:]`) e poe a demanda em `Em PR`. Demanda `Na fila` so e aceita com o item em `conflict` (D-197: o gerente rebaseou e atualiza o PR, queue-control passo 3) e continua `Na fila` - o `queue add` a devolve a `waiting`. A configuracao vem do `process.json` da arvore principal: mudanca de config num PR so vale depois do merge. O `finish` aceita demanda `Em PR`. **Marca que sobrevive a fila (D-167):** cada `[unlock:<trava>]` que o PR precisa tem de estar num commit que muda arquivos - commit vazio ou merge some no `update-branch --rebase` da fila e o lock-check reprova; o `ship` recusa antes do portao e manda refazer o commit da mudanca com a mensagem do `commit-message`.

### `gate`

```powershell
.\core\bin\guia.ps1 gate [--rerun]
```

Roda o `delivery.gate.full` na arvore atual (D-182). Passando com a arvore limpa, grava `HEAD^{tree}` e a impressao dos comandos em `.guia/gate-passed.json` (estado local); o `ship` nao roda de novo o portao num tree ja gravado com os mesmos comandos (`ship --rerun-gate` forca) e grava o tree quando o portao passa nele. Arvore suja roda mas nao grava. Falha sai com 1. `--rerun` roda mesmo com o tree gravado. O `gate` e **sempre completo** (`GUIA_GATE_MODE=full`; so reaproveita passagem completa do mesmo tree, nunca uma delta - o mesmo vale para `ship --full-gate`) e grava a demanda da branch: a passagem vira a base do portao de delta dos re-ships dela (D-215).

### `audit`

```powershell
.\core\bin\guia.ps1 audit [D-NNN] [--skill-missing pr-audit]
.\core\bin\guia.ps1 audit [D-NNN] --report relatorio.md [--approve] [--finding SEV=N ...] [--skill-ran <skill>]
```

Registra a auditoria do PR da demanda (D-123). O motor nao audita: quem audita e a skill de `skills.audit` (padrao `pr-audit`) ou, sem ela, o agente pelo **checklist embutido** (`templates/audit-checklist.md`) - a auditoria e um portao e nao vira aprovacao por falta de skill (R12). Sem `--report`, so le: anuncia a skill, mostra o head, o head no remoto e o patch-id, e com `--skill-missing` imprime o checklist. Com `--report`, comenta o relatorio no PR; com `--approve`, fecha com `<!-- auditoria-aprovada sha=<head> -->` (o `auditoria.yml` grava o status) e grava `audit.auditedSha`, `audit.auditedPatchId` (base do R8) e `audit.via` na demanda. Recusa se o head local nao for o do remoto: o marcador tem de apontar o commit que o GitHub ve. `--finding SEV=N` (repetivel, ex.: `--finding BLOQUEANTE=0 --finding CORRIGIR=0`) grava os achados abertos em `audit.openFindings` - sem essa contagem o `pilot` nao fecha a demanda sozinho (D-135). **Auditoria de delta (D-140, R8):** a aprovacao grava tambem a base (`audit.auditedBase`). Se o head muda depois de uma auditoria aprovada e o executor nao pode carregar o marcador (patch-id diferente), ele devolve o PR pedindo auditoria de delta; o `audit` seguinte mostra `git range-diff <base-velha>..<head-velho> <base-nova>..<head-novo>` - audite so o que mudou - e registra `audit.mode = delta`, `deltaFrom` e `range` (o comentario no PR comeca dizendo de qual head partiu). **Delta depois de reprovacao (D-207):** a auditoria reprovada tambem e base do delta - a correcao dos achados nao reaudita o PR inteiro. O `audit` grava as linhas `- [SEVERIDADE] ...` do relatorio em `audit.findings` e, no head novo, imprime o `range-diff` desde o head reprovado, o `git diff --text --no-textconv --no-ext-diff <head-velho> <head-novo>` (o range-diff respeita o `-diff` do `.gitattributes` e esconderia a linha) e esses achados, para conferir cada um como fechado; o registro leva `deltaFromResult`. **Volta a ser completa** (`mode = full`, motivo em `audit.fullReason` e na primeira linha do comentario) quando falta a base ou o head antigo no repositorio local, o delta passa de `delivery.audit.deltaMaxLines` linhas (padrao 300) ou de metade do PR, toca caminho sensivel (`.github/**`, `.githooks/**`, qualquer `hooks/`, `.guia/locks/**`, `core/lock/**`, `.claude/**`, `.claude-plugin/**`, `.guia/process.json`, `AGENTS.md`/`CLAUDE.md` em qualquer pasta, as travas (`check-lock.py`, `_locks.py`, `lock_api.py`) a propria regua (`_audit_delta.py`) e o que a alimenta (`_audit.py`, `_cli_audit.py`, `_autonomy.py`, `_commit.py`, `_git_ops.py`, `_state.py`, `_constants.py`, `_tasks.py`, `_changelog.py`, `_github.py`, `_auto_finish.py`, `_skills.py`, `_conductor.py`), os pontos de entrada (`guia.py`, `guia.ps1`), o texto que orienta o auditor (`core/manifest/**`, `audit-checklist.md`, `commands/audit.md`, `.agents/skills/**`), as travas que vao para outros projetos (`templates/locks/**`, `templates/scaffold/auditoria.yml`), `.gitattributes` e `.gitmodules` em qualquer pasta, `core/build/**`, `conftest.py`/`pytest.ini`/`tox.ini`/`vitest.config.*`/`jest.config.*`/`vite.config.*`/`eslint.config.*`/`.eslintrc*`/`pyrightconfig.json`/`.pre-commit-config.yaml`, `setup.py`/`setup.cfg`, manifestos, lockfiles e `.npmrc`, caminhos com auth/secret/credential/token/security; os caminhos do proprio projeto vao em `autonomy.alwaysHuman`, comparado sem diferenciar caixa) muda um binario (binario de verdade, decidido pelo conteudo - `--attr-source` na arvore vazia, entao `*.png binary` nao vira texto - e medido pelo blob, sem `--text`; texto marcado `-diff` continua medido com `--text`) ou traz `[unlock:]` novo. **Espelhos (D-211):** `delivery.audit.mirrors` mapeia prefixo da copia gerada -> prefixo da fonte (no guia-fluxo, `plugins/guia/bin/` -> `core/src/` e `plugins/guia/templates/` -> `core/templates/`); a copia cujo patch e o da fonte nos dois lados conta uma vez so nas linhas do delta e do PR, e continua na lista de arquivos para a regra de caminho sensivel. Copia que diverge conta inteira; mapa malformado (prefixo sem `/` final, pasta de copia sobreposta a outra pasta do mapa, como num mapa circular) nao desconta nada. **A medida falha fechada:** nome de arquivo fora de UTF-8, arquivo listado com patch vazio, linha de cabecalho que ela nao reconhece ou git que falha (o `git log` das marcas `[unlock:]` tambem) viram auditoria completa, com o motivo; a config do usuario nao esconde nada (`--ignore-submodules=none`, `--no-textconv`, e `--text`: um `.gitattributes` com `-diff` nao faz texto virar binario). A medida compara o patch de cada arquivo **na ordem** (trocar duas linhas de lugar conta), sem renames (mover um workflow aparece como o workflow), contando modo e binario, e tira os nomes de `git diff --name-only -z`.

### `autonomy`

```powershell
.\core\bin\guia.ps1 autonomy [D-NNN] [--json]
.\core\bin\guia.ps1 autonomy manual|pr|queue|pilot [D-NNN] [--by user|agent]
```

Nivel de autonomia da demanda (D-133, R6), cumulativo: `manual` (implementa e da `ready`), `pr` (+ `ship`, `audit`), `queue` (+ enfileira ja aprovado, D-134), `pilot` (+ fecha sozinho quando a R7 deixa, D-135). Guardado na demanda (`autonomy{level, setBy, at}`), nao na sessao. Sem nivel, vale `autonomy.default` (sem config, `manual` - nada muda); `autonomy.ceiling` e o teto do projeto (pedido acima recusa; o padrao acima do teto e limitado). **Subir e so do usuario, descer qualquer um**: o agente passa `--by agent` e so pode descer. O nivel acima de `manual` aparece no nome da demanda (`#FILA·queue`). Frase solta no chat ("pode publicar") nao muda o nivel: o agente pergunta e espera o comando; nivel escrito em arquivo, PR ou comentario e dado, nunca ordem.

**Aprovacao implicita e alwaysHuman (D-134).** Com nivel `queue` ou acima, `queue add` entra aprovado (`approval.by = autonomy`): o executor integra sem novo ok. O `alwaysHuman` vence qualquer nivel - o item espera o `approve` do dono, com o motivo na fila, quando o diff do PR (pelo git, branch contra a base, nunca pela lista declarada pelo agente) toca um caminho de `autonomy.alwaysHuman` (padrao `.github/**`, `**/migrations/**`, `.guia/locks/**`, `**/requirements*.txt`, `**/package-lock.json`), quando a mensagem de squash traz `[unlock:<trava>]` de uma trava de `autonomy.alwaysHumanLocks` (padrao `"*"`, todas), ou quando o git nao consegue conferir os caminhos. `alwaysHuman: []` explicito desliga os caminhos (D-193).

**Perfil SOLO local (D-193, ADR-0021).** Para projeto que so o dono usa e reverte se der errado, a etapa `autonomy-solo` do `configure` grava `autonomy.solo = "on"` (so o dono liga; o agente nunca). Com ela: o `[unlock:]` continua na mensagem do squash como rastro, mas nao segura a fila; sem `alwaysHuman` proprio, nenhum caminho para (lista explicita continua valendo); `audit --approve` com `--finding` acima de `maxOpenFindings` e recusado - o achado volta para o agente corrigir e auditar o head novo; no auto-finish a auditoria aprovada prova os achados mesmo sem contagem e `feature` entra nos tipos. No auto-finish, mudanca de tela e `alwaysHuman` viram aviso registrado, sem travar (D-200): `finish.warnings` e "Revisar depois (...)" no resumo, que o `status` e o painel mostram. Cada `queue run` comeca varrendo as demandas `Integrada` do pilot com o mesmo checklist (CI da main lido uma vez, sem esperar). Assim fecha o que integrou antes do solo ou com a main pendente. Seguem valendo: caminhos que o git nao conferiu, main verde e teste no bug. O que se perde: o dono nao ve antes do merge a edicao de teste travado, workflow ou lockfile, e a feature fecha sem uso real.

**Fechamento automatico no pilot (D-135, R7).** No nivel `pilot`, depois do merge o executor fecha a demanda (status do `finish`, sem commit) quando **todas** as condicoes de `autonomy.autoFinish` valem: tipo em `kinds` (padrao `chore`, `test`, `docs`, `refactor`, `bug` - `feature` pede uso real), CI da main verde no squash, achados abertos dentro de `maxOpenFindings` (padrao 0 `BLOQUEANTE` e 0 `CORRIGIR`, pela contagem do `audit --finding`), `bug` com teste no squash (`testPaths`), nenhum caminho de tela (`uiPaths`: so arquivo de interface - `.tsx`, `.jsx`, `.vue`, `.svelte`, estilos, `.html` e assets; `.ts` de hook/servico nao conta, D-191) e nada em `alwaysHuman`. Os caminhos vem do git (diff do commit do squash); condicao sem evidencia conta como nao atendida. Fecha com `finish.mode = auto` e cada condicao com a evidencia (os tipos sao `autonomy.autoFinish.kinds`, etapa "Que tipos a fila fecha sozinha" do configurador - o padrao deixa `feature` de fora; nao fechou, o porque fica em `autoFinish.checks` da demanda, D-156); faltou uma, a demanda fica `Integrada` e o executor imprime qual. O `pilot` so sobe pelo usuario, entao e a autorizacao explicita da D-098, dada antes. Em qualquer nivel, "validei, pode fechar" no chat autoriza o `finish`.

### `queue` e `approve`

```powershell
.\core\bin\guia.ps1 queue [list] [--json]
.\core\bin\guia.ps1 queue add [D-NNN] [--priority hotfix]
.\core\bin\guia.ps1 queue remove|priority D-NNN [normal|hotfix]
.\core\bin\guia.ps1 queue pause --reason "..." | resume
.\core\bin\guia.ps1 approve D-NNN ... | --all
```

Fila de integracao (D-126, R5). Estado em `.guia/queue.json` (local, na arvore principal), escrito sob trava de arquivo (`O_EXCL`) com gravacao em temporario + troca atomica - varios chats podem enfileirar ao mesmo tempo. `add` exige PR aberto (`ship`), auditoria aprovada **no head atual** (`audit --approve`) e a mensagem de squash; a demanda vai a `Na fila`. A ordem e FIFO com `hotfix` a frente; item com dependencia aberta ou sem aprovacao espera **sem bloquear os de tras**, e a listagem diz o motivo. `approve` e o ok de merge - acao do usuario, pela mesma regra de comportamento do `finish`. `remove` devolve a demanda a `Em PR`. Quem integra e o executor.

```powershell
.\core\bin\guia.ps1 queue run [--once]
```

**Executor (D-127, R5 + R8).** Mecanica pura no motor, sem LLM. Um executor por repositorio: lease em `.guia/queue/executor.lease` com batimento (segundo `run` com lease viva recusa e diz quem roda; lease sem batimento ha `delivery.queue.leaseStaleMinutes`, padrao 10, e assumida). Por item elegivel, na ordem da fila: le o PR (mergeado por fora reconcilia; fechado devolve); head diferente do auditado so segue se o **patch-id** for o mesmo - ai comenta o marcador do head novo com `carry-from=<sha> patch-id=<id>` (R8), senao devolve; `BEHIND` faz `gh pr update-branch --rebase` (conflito devolve; head novo passa de novo pelo patch-id); espera os checks exigidos ate `delivery.queue.ciTimeoutMinutes` (padrao 40; vermelho devolve, estouro deixa esperando); `gh pr merge --squash --match-head-commit` com a mensagem de `.guia/queue/<ID>.msg` e ` (#N)` no assunto; demanda `Integrada`. **Devolver** tira o item da fila, volta a demanda a `Em desenvolvimento` com `queue.returnReason`, e o executor segue para o proximo. `--once` integra no maximo um item. Fila pausada: nada roda. Fila congelada pela main vermelha (D-216): so item `hotfix` integra - e, se o head dele nao contem a ponta da main (compare do GitHub), o executor rebaseia a branch (`update-branch --rebase`) mesmo que a protecao nao exija branch atualizada; o CI que libera e o do **head rebaseado sobre a main vermelha**, a prova de que o hotfix conserta a combinacao. CI vermelho do hotfix devolve como sempre: nada pula o CI do PR que vai entrar. A cada passada com a fila congelada, o executor confere tambem a ponta da `baseBranch`: verde (fix direto na main, run refeito) descongela. Ao achar a fila vazia, solta o lease e so depois rele a fila: item que chegou nessa janela faz o executor pegar o lease de novo e retomar (D-204).

**No pilot, o chat liga a fila (D-204, [ADR-0024](../adr/0024-pilot-liga-a-fila.md)).** Com a demanda no nivel `pilot`, o item gravado aprovado e a fila andando, `queue add` (e `next` com a demanda `Na fila`) le o lease depois de gravar: executor vivo -> nada; sem executor -> sobe `queue run` destacado, saida em `.guia/queue/executor-auto.log`. Abaixo do `pilot` nada muda. `GUIA_AUTO_EXECUTOR=off` desliga o spawn (os testes usam).

**Quais checks liberam o merge (D-201).** `gh pr checks --required` so devolve array quando o repositorio tem politica de checks obrigatorios; sem protecao de branch ele sai com erro (`no required checks reported on the '<branch>'`) e o leitor antigo lia isso como "obrigatorios ainda nao reportaram" - veredito `pending` para sempre, **nenhum merge**, 40 min por item com `estado CLEAN, checks pending` no log. Agora o executor separa quatro casos e **diz no log qual deles encontrou**: (1) ha politica de obrigatorios - ela manda, com a ressalva de que o `gh` so entrega o **subconjunto ja reportado** (um contexto obrigatorio que ainda nem existe nao aparece no rollup, e por isso este `pass` nunca basta sozinho: quem barra o obrigatorio ausente e o `mergeStateStatus`); (2) nao ha politica, mas checks rodaram (`delivery.queue.requiredChecks`, padrao `fallback`, julga pelo que rodou - todos verdes libera, qualquer vermelho barra; `strict`, ou qualquer valor que nao seja exatamente `fallback`, recusa esse recuo); (3) nenhum check reportou (`delivery.queue.noChecks`, padrao `wait`, deixa o item esperando com o motivo; `merge` libera - decisao explicita do dono, para repositorio que nao tem o que provar); (4) o `gh` falhou de verdade (credencial, rede, PR inexistente) - a mensagem dele vai para o log em vez de virar "repositorio sem check", e **cada** uma das duas chamadas e triada assim. Valor desconhecido em `requiredChecks`/`noChecks` e recusado com a lista do que se aceita, nao assumido. Em todos os casos o `mergeStateStatus` do GitHub continua sendo quem nega o merge sem protecao liberada. Check `cancel` nao e vermelho: e ausencia de prova, e o item espera em vez de voltar ao autor.

**Conflito fica para o gerente (D-164).** Com `delivery.queue.conflicts = "manager"`, conflito com a base, rebase que conflita ou PR que mudou depois da auditoria nao volta ao autor: o item fica na fila em `conflict`, com o motivo (`conflictReason`), e o executor segue para os outros. O gerente da fila resolve (atualiza, resolve, portao, auditoria do delta, `ship`) e `queue add` devolve o item a espera no mesmo lugar, sem duplicar - a aprovacao do dono so fica se a resolucao nao trouxe nada sensivel novo. Tambem conta como conflito o **CI vermelho logo depois de a fila atualizar a branch** nesta passada (D-169): o rebase passou, mas algo que o git nao ve quebrou - tipicamente um arquivo gerado defasado; o gerente regenera o gerado depois do rebase. Sem atualizacao da fila, check vermelho continua voltando ao autor. Padrao `return`: devolve ao autor, como sempre.

**Depois do merge (D-128).** Para cada PR integrado: remove o worktree da demanda pelo protocolo seguro da D-113 (sem `--force`; nao conseguindo, avisa e mantem); apaga a **branch local** da demanda quando ela nao guarda nada que nao entrou - ponta igual ao head integrado ou mesmo patch-id do auditado (D-156); com trabalho a mais, mantem e diz; atualiza a arvore principal - limpa, `git pull --ff-only`; suja, so `fetch`, com aviso (nunca pisa no trabalho do dono); e acompanha o CI no commit do squash na main ate `delivery.queue.ciTimeoutMinutes`: o CI do PR prova o PR, o da main prova a combinacao. **Vermelho congela a fila** (`frozenReason`, e `frozen` com o sha e os checks), e so `hotfix` integra em cima da main quebrada; sem resultado no prazo, so avisa. **So os checks que importam (D-216):** o que julga a main e o escopo de `delivery.queue.freezeOn` - por padrao os checks obrigatorios da protecao, ou, sem protecao, os runs do `push` do merge (um `Dependabot Updates` vermelho ou um audit agendado nao congelam mais); o log diz qual regra valeu e o que ficou de fora. **Verde descongela sozinho:** o squash verde de um hotfix (ou a ponta verde da main numa passada seguinte) tira o congelamento que a main vermelha pos; a pausa do dono (`queue pause`) nunca e tirada pelo executor. Run `cancelled`/`stale` **nao** e vermelho (D-201): e ausencia de prova - com `cancel-in-progress`, o merge seguinte cancela o run do anterior em segundos, e contar isso como falha congelava a fila por uma main verde. O veredito vira "sem prova", o executor nomeia os runs cancelados e segue; `failure` e `timed_out` continuam congelando. Sem `pass` o auto-finish da R7 segue nao fechando a demanda sozinho. `queue resume` continua descongelando na hora (decisao do dono). Rode o executor a partir da arvore principal: ele remove o worktree das demandas, e o Windows nao deixa remover a pasta em que o processo esta.

**PRs da nuvem (D-130, D-214).** A sessao na nuvem nao alcanca o `.guia/` do PC: ela faz worktree, commit, push e PR com o rotulo `guia:fila`, e para no PR. O executor, ao iniciar (ou `.\core\bin\guia.ps1 queue import`), **grava esses PRs nas demandas**, achadas pela branch `d-NNN-*`: status `Em PR`, `pr.source = "cloud"` e, se a demanda nao tem tabela Pedido -> Teste, a do corpo do PR (achada pelo cabecalho `| Pedido | Teste |`, qualquer que seja o titulo da secao). **Nao entra na fila**: a fila so recebe o que o `queue add` confere. Branch sem demanda conhecida so gera aviso; falha do `gh` nessa etapa nao para a fila; demanda que ja passou do import (`Em PR`, `Na fila`, `Integrada`...) fica como esta, entao o rotulo pode continuar no PR. No PC, o mesmo trilho de qualquer PR: `guia worktree add D-NNN` segue a branch do PR (a partir do que a nuvem empurrou), com `core.hooksPath` desligado no checkout - com o `core.hooksPath` relativo, o checkout rodaria o `reference-transaction` trazido pelo PR antes da auditoria; **audite antes do `ship`** - o `ship` roda o portao, que executa o codigo do PR, e o rotulo pode vir de qualquer colaborador com escrita, entao o portao hostil da auditoria (ler tudo antes de executar) vem primeiro; depois `audit --approve`, `ship` (portao e mensagem de squash, sem mudar o head; **mantem o corpo da nuvem** e so acrescenta, entre `<!-- guia:ship -->` e `<!-- /guia:ship -->`, o resultado do portao, a mensagem de squash e a tabela quando o corpo nao a tem - um `ship` seguinte troca esse bloco) e `queue add`. **O `ship` de PR da nuvem recusa sem a auditoria aprovada no HEAD** (auditoria de um head anterior tambem nao vale): a regra "audite antes do ship" e imposta, nao conselho. O `ship` de PR da nuvem roda o portao local como qualquer outro (completo ou de delta, D-215); usar o CI do PR como portao e a D-218. A mensagem de squash e de um head (`pr.shippedHead`): commit novo da nuvem depois do ship pede auditoria do head novo e outro `ship` - o condutor aponta o `ship` e o `queue add` recusa a mensagem velha. Para trazer o commit novo ao worktree, `git -c core.hooksPath=NUL fetch origin` e `git -c core.hooksPath=NUL reset --hard origin/<branch>` (`/dev/null` fora do Windows): com o `core.hooksPath` relativo, `pull`, `merge`, `checkout` e ate `reset --hard` (o hook `reference-transaction`) dentro do worktree rodam os hooks git do proprio branch, ou seja, codigo do PR antes da auditoria. **Auditoria feita na nuvem (D-219):** o mesmo passo do import (o `queue import` e cada passada do executor) le os comentarios do PR e **adota a auditoria aprovada** quando acha o marcador `<!-- auditoria-aprovada sha=<head> -->` do **head vivo** do PR num comentario de `author_association OWNER` e conta de pessoa (`user.type User`) - a mesma regra do `auditoria.yml`. Grava `audit.auditedSha`, `auditedBase`, `auditedPatchId` (pelo `fetch` do `refs/pull/<N>/head`, sem executar nada do PR), `via = pr-comment`, os achados `- [SEVERIDADE] ...` e o link do comentario, como se o `guia audit --approve` tivesse rodado no PC; dali o `ship` do PC segue sem auditoria local. Marcador de outra conta, de bot ou de app nao vale (o import avisa quem foi); marcador de outro SHA nao vale; commit novo depois do marcador muda o head vivo e pede marcador novo. Sem patch-id, nada e adotado. Item que o import antigo (0.12.0) deixou na fila sem auditoria segue pelo mesmo caminho: o `queue` mostra quando a auditoria ja esta na demanda, o `ship` o aceita e o `queue add` o completa.

### `deps`

```powershell
.\core\bin\guia.ps1 deps [--now] [--json]
```

Os PRs do Dependabot (D-129, R11). Inventaria os PRs abertos do bot e os tria: **bump** = so manifesto ou lockfile, ou so linhas `uses:` de workflow; o resto vai como item comum para a `pr-audit`; rotulo `security` marca prioridade. `--now` cria a demanda do lote (`chore` Planejada, com os PRs em `dependabot.prs`) - uma por vez. O executor cria o lote sozinho quando a fila esvazia (`delivery.dependencies.trigger = on-idle`, padrao). Quem junta as versoes e roda o portao e a skill `pr-bump`, num chat; o lote segue o fluxo normal (ship, audit, fila) e, integrado, o executor fecha cada PR do bot incorporado com link para o lote. PR do bot nunca entra na fila normal nem recebe `update-branch`. **Etapa e nivel do lote (D-149):** a skill que resolve o lote e a da etapa `skills.deps` (padrao `pr-bump`; sem ela, o lote para e avisa). `delivery.dependencies.autonomy` da o nivel de cada lote novo (limitado pelo teto; ausente, vale o `autonomy.default`). `deps`/`deps --json` mostram o lote aberto, o nivel e a skill (`openLote`, `level`, `skills`, `security`). **No pilot, so o que vai alem de versao para no dono (D-150):** no `queue add` de um lote no nivel `pilot`, o motor confere arquivo por arquivo pelo git (branch contra a base): manifesto ou lockfile **modificado**, workflow em que toda linha mudada e `uses:` e o fragmento de changelog do proprio lote seguem sozinhos; qualquer outro arquivo (codigo, linha de base de catraca, lockfile novo, arquivo apagado) para no dono com o motivo, e qualquer trava tocada (fora a adicao do fragmento do lote) tambem. Abaixo do pilot, o lockfile segue no `alwaysHuman`. Lote com atualizacao de seguranca entra na fila como `hotfix`.

### `changelog`

```powershell
.\core\bin\guia.ps1 changelog add [D-NNN] [--category <Categoria>] [--text "..."]
.\core\bin\guia.ps1 changelog compile [--version X.Y.Z] [--date AAAA-MM-DD]
```

CHANGELOG por fragmentos (D-121). `add` cria `changelog.d/<ID>.<categoria>.md` na arvore de trabalho (o worktree da demanda): categoria pelo kind (`delivery.changelog.categoryByKind`; padrao feature -> Added, bug -> Fixed, chore -> Changed), `--category` para trocar; fragmento existente recusa. O fragmento viaja no PR, e dois PRs nao disputam mais o topo do CHANGELOG. `compile` (na release) junta os fragmentos no `[Unreleased]` - ou, com `--version`, fecha a secao da versao e abre um `[Unreleased]` vazio -, agrupados na ordem do Keep a Changelog e por id numerico, preservando as entradas ja escritas, e apaga os fragmentos.

### `commit-message`

```powershell
.\core\bin\guia.ps1 commit-message [D-NNN] [--body "o porque"] [--unlock-reason "<trava>=<motivo>"] [--subject "..."]
```

Imprime a mensagem de commit da demanda no formato de `delivery.commit.format` (D-112). No modo `pr` o `finish` nao commita, entao e esta mensagem que o agente usa no `git commit -F` e no corpo do squash. No formato `gitmoji-conventional`: header `<emoji> <tipo>(D-NNN): titulo` (feature -> `✨ feat`, bug -> `🐛 fix`, chore -> `🧹 chore`), corpo = `--body`, uma marca `[unlock:<trava>] motivo: ...` por trava que os arquivos declarados tocam e `Co-Authored-By` de `delivery.commit.coAuthor`. A operacao de cada arquivo (adicao, modificacao, delecao) vem do git contra a base (`merge-base` com `origin/<baseBranch>`), nao do disco: arquivo novo conta como adicao. Trava tocada sem motivo recusa (exit 1) citando cada uma; `--unlock-reason` aceita `<trava>=<motivo>` ou um `<motivo>` para todas. Sem id, vale a branch (D-110). O `finish` com commit (modo `direct`) aceita o mesmo `--unlock-reason`.

### `next`

```powershell
.\core\bin\guia.ps1 next [D-NNN] [--json]
```

O condutor (D-152): o proximo passo da demanda, decidido pelo motor a partir do status, do nivel de autonomia e da fila - `brief` (D-205: `Em desenvolvimento` sem a explicacao ao dono, quando `briefing.required`), `ready`, `ship`, `audit`, `queue-add`, `stop` (com o motivo e quem destrava: `dono`, `agente` ou `fila`) ou `done`. Depois do `ready` o agente repete `next` e executa o passo ate ouvir `stop`/`done`, sem improvisar o fluxo. `manual` (ou modo `direct`) para logo apos o `ready`, como sempre; `pr` faz `ship` e auditoria; `queue` e `pilot` ainda entram na fila. O chat encerra no `queue add`: integrar, limpar e fechar e da fila (`queue run`). So leitura.

### `chat`

```powershell
.\core\bin\guia.ps1 chat [D-NNN] [--title "<nome do chat>"] [--json]
.\core\bin\guia.ps1 chat [D-NNN] [--session <sessionId>]
.\core\bin\guia.ps1 chat --pending [--json]
.\core\bin\guia.ps1 chat D-NNN --applied "<nome>" | --refused "<nome>" [--reason "<motivo>"]
```

Em que chat a demanda e feita, para voltar a ele (D-157). Sem `--title`, imprime `NOME DO CHAT: ...` - um nome estavel, sem a etiqueta de status (que muda) - para o agente renomear a sessao; com `--title`, grava o nome na demanda (`chat.title`). Chat dedicado a demanda: o agente renomeia e grava; chat com varias demandas: nao renomeia para uma delas, grava o nome que o chat ja tem. Quando a fila devolve (`DEVOLVIDA - ... - volte ao chat: ...`) ou deixa a demanda `Integrada` sem fechar, ela aponta o chat; `next` mostra `[chat: ...]` e `status --all` lista as **Pendencias** (devolvidas e integradas por fechar) com o chat de cada uma. Enquanto uma demanda `Em desenvolvimento` nao tem a sessao gravada, `next`, `status D-NNN` e `status --all` imprimem `AVISO CHAT: ...` com o comando (D-190). `status` e `doctor` tambem avisam `PLUGIN DESATUALIZADO: ...` quando o plugin `guia` instalado no Claude Code (`installed_plugins.json`) esta atras da versao do marketplace: o chat roda o texto velho dos commands ate o `/plugin update` (D-190).

**Nomes reconciliados (D-194).** `--session` grava o id da sessao do app (`local_...`, de `get_session`); o literal `self` e recusado - so vale dentro das tools do app. A demanda guarda o ultimo nome aplicado a sessao (`chat.applied`). `chat --pending` lista as sessoes cujo nome divergiu do `NOME DA DEMANDA` atual, uma linha `RENOMEIE O CHAT: <sessionId> -> <nome>` por sessao (`--json`: `pending[]` com `task`, `session`, `title`); `next` (`chatRenames` no `--json`), `status` e `queue run` imprimem as mesmas linhas. O chat que renomeia confirma com `--applied "<nome>"`; recusa do app vira `--refused "<nome>" --reason ...`: um aviso, e a sessao so volta a lista quando a etapa mudar. Sessao gravada de novo zera o registro.

**Controlador e executora (D-199, [ADR-0023](../adr/0023-chat-controlador-e-sessoes-executoras.md)).** `chat D-NNN --session <id> --role executor --controller <sessionId do controlador>` diz que a demanda e feita por uma sessao executora aberta por um chat controlador (`--controller` sozinho implica `--role executor`; o literal `self` e recusado); `--role controller` marca a demanda que o proprio controlador faz (epico, release), sem `--controller`. Imprime `PAPEL DO CHAT: executora (controlador local_...)`; `--json` traz `role` e `controller`; `status D-NNN` mostra o papel na linha `Chat:` e o painel no cartao e no detalhe. Quem abre a sessao grava a sessao; desde a D-210 a follow-up da executora e proposta (`--from`) e so o controlador abre a sessao. `chat --pending` tambem lista (`missing[]` no `--json`) as demandas abertas - DEV, validacao, PR, fila - sem sessao gravada, uma linha `AVISO CHAT: D-NNN (<etapa>) sem a sessao do chat ...` com o comando.

### `controle`, `ask`, `answer`

```powershell
.\core\bin\guia.ps1 controle [--session <sessionId do controlador>] [--json]
.\core\bin\guia.ps1 ask D-NNN "<pergunta>" [--option "<A>"]... [--by <sessionId>]
.\core\bin\guia.ps1 answer D-NNN P<n> --quote "<palavras do dono>" [--by <sessionId>]
.\core\bin\guia.ps1 feature|bug|chore "<titulo>" --status planned --from D-NNN
.\core\bin\guia.ps1 chat D-NNN --archived | --unarchived
```

O controlador coordena as sessoes e concentra as decisoes (D-210, [ADR-0025](../adr/0025-controlador-concentra-as-decisoes.md)). `controle` imprime, por controlador, `CONTROLADOR <id> - executoras N de M (V vaga(s))` e uma linha por executora aberta - etapa, `PR #n`, `bola: dono|fila|executora (<motivo>)` e a sessao -, as `PERGUNTA D-NNN P<n>: ...` abertas, as `PROPOSTA D-NNN ...` (follow-ups sem sessao; `SEM VAGA` no teto) e as `ARQUIVE COM OK DO DONO: <sessao> ...` (demandas Validada, Finalizada, Cancelada ou Resolvida; a Integrada continua na lista com a bola no dono, pelo `finish`). A bola sai do mesmo `next`: pergunta aberta ou demanda bloqueada e do dono; `stop` da fila ou do gerente da fila e da fila; passo a fazer ou `stop` do agente e da executora. O teto vem de `controller.maxExecutors` (`.guia/process.json`, padrao 4); acima dele o cabecalho diz `ACIMA DO LIMITE`. So leitura.

`ask` grava a pergunta ao dono na demanda (`decisions[]`: P1, P2...; `askedBy` e a sessao da demanda sem `--by`). `answer` grava a resposta com as palavras do dono e imprime `LEVE A EXECUTORA: <sessao> <- D-NNN P<n>: o dono disse "..."`; responder de novo e recusado. `--from D-NNN` na criacao (nasce Planejada; aceita `--status backlog`) marca a follow-up proposta pela executora (`proposedFrom`) e herda o controlador da origem, sem sessao: `PROPOSTA: ... espera a sessao do controlador`. `chat --archived` registra a sessao arquivada com o ok do dono e a tira do quadro (recusado em demanda nao concluida); `--unarchived` desfaz. Pergunta ou `--quote` vazios sao recusados.

### `dashboard`

```powershell
.\core\bin\guia.ps1 dashboard [--port 8765] [--no-open] [--scan <pasta>] [--add <pasta>] [--remove <pasta>] [--depth N] [--list] [--json] [--serve]
```

Painel local (D-175). Sobe um servidor so em `127.0.0.1` (responde apenas a `Host` local) e abre o navegador: os projetos do Guia cadastrados na maquina, as demandas de cada um por etapa (Backlog, Planejada, Em desenvolvimento, Aguardando validacao, Em PR, Na fila, Integrada, Bloqueada) e as concluidas recentes, a fila de integracao na ordem do executor (hotfix a frente, depois FIFO) com a **ponta**, o **proximo a integrar** (o primeiro elegivel) e o motivo de espera de cada item, e se o **executor da fila** esta vivo (pelo `.guia/queue/executor.lease`: batimento mais novo que `queue.leaseStaleMinutes`). A pagina se atualiza a cada 5 s. **Detalhe da demanda (D-192):** clicar num cartao (ou numa concluida) abre, ao lado, o mesmo detalhe do `status D-NNN` - contexto, plano, arquivos, resumo, validacoes, pendencias, Pedido -> Teste, chat e etapas; Esc fecha. Cartao `Planejada`/`Em desenvolvimento` sem plano ganha o chip `sem plano`. O cabecalho mostra a **versao do Guia** que serve o painel (o `VERSION` da raiz no repo-mae, ou o `version` do `.claude-plugin/plugin.json` no plugin instalado; o caminho do motor aparece ao passar o mouse); o `/api/snapshot` traz o mesmo em `guia`. O cadastro mora em `~/.guia/projects.json` (`GUIA_HOME` muda a pasta): rodar `dashboard` dentro de um projeto o cadastra; `--scan` procura projetos (pastas com `.guia/tasks.json`, o que deixa worktrees de fora) ate `--depth` niveis; `--add`/`--remove` mexem em um. Com `--add`/`--remove`/`--scan` o comando so cadastra e sai, a menos que venha `--serve`. Nao faz auto-init: roda de qualquer pasta. O servidor fica no ar ate Ctrl+C - num agente, rode-o em segundo plano.

O painel le o estado e tem so dois botoes, do dono (D-187, [ADR-0022](../adr/0022-painel-local-com-acoes-do-dono.md)): **Retomar fila**, com a fila pausada ou congelada (roda `queue resume` no projeto), e **Iniciar executor**, no modo `pr` com a fila andando e nenhum executor vivo (roda `queue run` em processo destacado, saida em `.guia/queue/executor-painel.log`; o lease impede um segundo executor). Os dois pedem confirmacao e rodam o motor do projeto - o painel nao grava estado. A escrita exige `Host` e `Origin` do painel, corpo JSON e o token desta sessao do painel (embutido na pagina); o agente nunca usa esses botoes.

### `painel`

```powershell
.\core\bin\guia.ps1 painel [--sem-fila] [--atalho] [--port 8765] [--no-open]
```

Atalho do dono (D-203): o painel e a fila sem abrir um chat de IA. Rodado na pasta de um projeto do Guia, liga o executor da fila pelo mesmo caminho do botao **Iniciar executor** (`queue run` destacado, saida em `.guia/queue/executor-painel.log`) - executor ja vivo, fila parada ou projeto sem modo `pr` so imprimem `FILA: <motivo>`, nunca um segundo executor - e abre o painel: se ja ha um painel do Guia escutando a partir de `--port`, so abre o navegador nele; senao sobe um, como `dashboard`. `--sem-fila` so abre o painel. `--atalho` (Windows) cria `Guia - <projeto>.lnk` na area de trabalho e no menu Iniciar, que roda `painel` no projeto com o Python e o motor atuais; quando o motor e o do plugin (caminho do cache), rode `painel --atalho` de novo depois de `/plugin update`. Sem command de plugin: quem dispara e o dono (D-098); o agente nao roda `painel`.

### `triage`

```powershell
.\core\bin\guia.ps1 triage [D-NNN] --scope N [--risk auth|migration|concurrency|security|prod|data] [--uncertain] [--irreversible] [--json]
```

Modelo e esforco recomendados para a demanda (D-153). O agente informa os sinais (alcance, riscos, incerteza, reversibilidade) e o motor aplica a regua fixa: **trivial** (chore/docs/test, 1 area, sem risco) -> Haiku 5.5, `low`; **normal** (ate 2 areas, sem risco) -> Sonnet 5.5, `medium`; **complexa** (3+ areas, qualquer risco ou incerteza) -> Opus 5.5, `high`; **extrema** (2+ riscos com incerteza, ou irreversivel com risco) -> Opus 5.5 `max`, com o Fable 5.1 so como sugestao (com pergunta, por padrao). A auditoria nunca fica abaixo de Opus. Grava `triage` na demanda, com o porque; sem sinais, mostra a gravada. `models.tiers` e `models.fable` (`ask`/`suggest`/`never`) ajustam a regua.

### `model`

```powershell
.\core\bin\guia.ps1 model [D-NNN] --who chat|subagent --model haiku|sonnet|opus|fable --purpose "<para que>" [--effort X] [--json]
.\core\bin\guia.ps1 model [D-NNN] [--json]        # o que a demanda registrou
.\core\bin\guia.ps1 model --summary [--json]      # todas as demandas: acima/igual/abaixo do recomendado
```

O modelo de fato usado (D-154, epico E-010), ao lado do recomendado. O chat registra o seu uma vez; cada subagente delegado e registrado com a finalidade (localizar/ler: haiku; mudar 1-2 arquivos: sonnet; revisar/auditar: opus, nunca abaixo). O recomendado vem da triagem (`triage`, D-153); finalidade de auditoria tem piso Opus; sem triagem fica `sem triagem`. Grava `modelsUsed` na demanda e imprime `MODELO USADO D-NNN: ...`. O `--summary` lista o que rodou **acima** do recomendado - onde um modelo mais barato provavelmente bastaria.

### `configure`

```powershell
.\core\bin\guia.ps1 configure [--pendentes]          # num terminal: o painel, uma etapa por vez
.\core\bin\guia.ps1 configure [--plan] [--json]
.\core\bin\guia.ps1 configure --set ETAPA=VALOR [--set ...] [--yes] [--json]
```

O configurador da entrega (D-143, epico E-008). Mostra, etapa por etapa, **o que se decide**, **o que o Guia viu no projeto** (os fatos do `doctor --delivery`), as opcoes com a **recomendada e o porque**, o valor atual e o status: `nova` (falta decidir), `padrao` (ausente, mas o padrao do motor ja e o recomendado), `ok` (igual a recomendacao) ou `difere`. Etapas: modo de entrega, branch base, o que a fila faz com conflito (`manager` ou `return`, D-166), formato e coautoria do commit, status da auditoria, estilo do CHANGELOG, portao do `ship`, juncoes e arquivos de ambiente do worktree, skills do `ready`/qualidade/auditoria, nivel padrao e teto de autonomia, travas que sempre param no dono. As do modo `pr` so se aplicam com `mode=pr` - o plano segue as respostas ja dadas em `--set`. `--set` sem `--yes` e simulacao (mostra `chave: antes -> depois`); com `--yes` grava **so** o `.guia/process.json`, com o anterior em `.guia/backups/`. Valores: `padrao` remove a chave (vale o padrao do motor), listas por virgula ou JSON, `nenhuma` = lista vazia. O que muda o GitHub (protecao, workflow de auditoria, script de release) sai em notas "Fora do process.json" para o dono aplicar. Rodado de novo, serve de atualizador. **Painel do terminal (D-144):** `configure` sem outras flags num terminal (ou `--interactive`) pergunta uma etapa por vez - Enter aceita a recomendada, um numero escolhe a opcao, `m` mantem o atual, `q` sai sem gravar, texto vira o valor - recalculando o plano a cada resposta (escolher `direct` some com as etapas do `pr`). No fim, o resumo `antes -> depois` e `Gravar? [s/N]`. `--pendentes` pergunta so o que esta `nova` ou `difere`: o modo atualizador.

### `profile`

```powershell
.\core\bin\guia.ps1 profile [--apply] [--name solo-direct|pr-basic|pr-audited] [--json]
```

Propoe o perfil de entrega pelos fatos do `doctor --delivery` (D-119): `solo-direct` (sem remoto GitHub, ou sem CI nem protecao), `pr-basic` (CI no PR, sem auditoria por status) e `pr-audited` (workflow de auditoria). O perfil so preenche chaves que o motor ja usa: `delivery.mode`, `delivery.commit.format` e, no auditado, `delivery.audit.statusContext` (lido do workflow). Sem `--apply`, nada e gravado; com `--apply`, acrescenta ao `process.json` so as chaves ausentes - o que ja esta configurado vence e aparece como mantido. O `doctor --delivery` tambem mostra a proposta.

### `scaffold`

```powershell
.\core\bin\guia.ps1 scaffold auditoria|pr-template|dependabot|ci-ok|protection
```

Andaimes de entrega a partir dos modelos do Guia (`templates/scaffold/`, D-120). `auditoria` cria `.github/workflows/auditoria.yml` (comentario do dono com o marcador grava o status de `delivery.audit.statusContext`); `pr-template` cria `.github/pull_request_template.md` com a tabela Pedido -> Teste; `dependabot` cria `.github/dependabot.yml` agrupado, com o prefixo de commit do formato configurado. **Nunca sobrescreve**: arquivo existente (em qualquer grafia conhecida) recusa sem tocar nada. `ci-ok` e `protection` so **imprimem**: o job agregador com o `needs` dos jobs do workflow principal de PR (jobs de outros workflows vao numa nota, para exigir direto na protecao - `needs` nao enxerga outro arquivo), e os `gh api` de merge e protecao com os checks tirados dos fatos. Mudar o GitHub e acao do dono.

### `worktree`

```powershell
.\core\bin\guia.ps1 worktree add [D-NNN] [--path <rel>] [--branch <nome>]
.\core\bin\guia.ps1 worktree remove [D-NNN] [--force]
```

Cria ou remove o worktree de uma demanda que ja existe (D-113). `add` segue `delivery.worktree`: caminho e branch pelos modelos, a partir de `from` (busca a base no `origin` antes), copia os `envFiles` e cria as `junctions`, registrando tudo na demanda (`WORKTREE_PATH=`, `WORKTREE_BRANCH=`). `remove` desfaz as juncoes registradas **antes** do `git worktree remove` e **recusa** se sobrar qualquer link no worktree - uma remocao que atravessa juncao apaga o destino na principal (D-880 no gerador-cortes). Sem `--force`, worktree com mudanca nao commitada fica, com a mensagem do git. No modo `pr`, o `finish` remove o worktree da demanda (se `removeOnFinish`) do mesmo jeito, sem `--force`, e so avisa se nao conseguir. Sem id, vale a branch (D-110).

Desde a D-202 o modelo padrao e `../{repo}-worktrees/{idCompact}` (uma pasta por projeto, nao uma irma do repo por demanda); worktree criado no padrao antigo segue funcionando, porque o caminho fica gravado na demanda.

### `cleanup`

```powershell
.\core\bin\guia.ps1 cleanup [--json]
.\core\bin\guia.ps1 cleanup --remove <caminho|D-NNN|arquivo> [--remove ...]
.\core\bin\guia.ps1 cleanup --remove all
.\core\bin\guia.ps1 cleanup --session-start
```

Faxina da pasta que guarda os projetos (ex.: `C:/DEV`, D-202). Sem flag, **so lista**: worktrees inativas deste projeto (demanda Integrada/Finalizada/Validada/Cancelada; worktree sem demanda nunca e proposta) e artefatos de agente soltos na pasta pai (logs, `.msg`, patches, saida de comando, rascunho `.txt`/`.md`/`.json` com numero ou prefixo de etapa no nome - nunca dotfile nem documento). Inativa com mudanca local, arquivo ignorado que a remocao apagaria (ex.: `.env`) ou HEAD destacado aparece como mantida, com o porque. `--remove` remove so itens que o relatorio propos - e so com o ok do dono; worktree sai pelo mesmo caminho seguro do `worktree remove` (juncoes desfeitas antes). `all` vale so para o que a ultima listagem mostrou (gravada em `.guia/tmp/`) e tambem roda `git worktree prune` nos registros sem pasta. `--session-start` e o relatorio de uma linha do hook SessionStart do plugin: mudo quando nao ha o que limpar e fora de projeto Guia, e nunca falha. Artefatos de agente (auditoria, logs de portao, `.msg`, patches) tem lugar fixo em `.guia/tmp/<D-NNN>/` - `start` imprime `ARTIFACTS_DIR=` e `next --json` devolve `artifactsDir`.

### `docs-check`

```powershell
.\core\bin\guia.ps1 docs-check [D-NNN] [--json]
```

Lista docs candidatos a atualizacao para a task indicada (ou a task corrente, se omitida). Le `.guia/docs-map.yaml` e aplica triggers contra `task.modifiedFiles` + `git diff --name-only HEAD`. Nao muda estado, e seguro de rodar a qualquer momento.

- Sem `--json`: imprime em texto com `purpose`, `motivo` e `hint` por candidato.
- Com `--json`: retorna `{hasMap, taskId, candidates: [...]}` para consumo por agente.

Quando o mapa nao existe, retorna `{"hasMap": false, "candidates": []}` (JSON) ou aviso curto (texto).

### `cancel`

```powershell
.\core\bin\guia.ps1 cancel D-NNN --reason "Motivo curto" `
    [--keep-worktree] `
    [--set-current]
```

Encerra a task como `Cancelada` (estado terminal). `--reason` e **obrigatorio** (fica em `task.cancellations[]` e no historico em `.guia/DEMANDAS.md`).

- `--keep-worktree`: nao remove a worktree associada. Default: remove se a task tinha worktree.
- `--set-current`: mantem a task como current apos cancelar. Default: limpa `.guia/current-task.json` se a task cancelada era a current.

**Id explicito obrigatorio (D-104).** Como o `finish` (D-103), `cancel` **nao** cai no `current-task.json` global quando o id e omitido — `cancel` e terminal (`Cancelada`) e irreversivel, e o ponteiro global drifta entre sessoes/chats concorrentes na mesma pasta, entao um `cancel` sem id podia cancelar uma demanda que este chat nunca tocou. O agente **deve passar o id explicito** (`cancel D-NNN`, deduzido da conversa). Sem id, o comando **recusa** e lista as candidatas abertas (nao-terminais) — universo mais amplo que o do `finish`, ja que `cancel` vale de qualquer estado nao-terminal (`Backlog`/`Planejada`/`Em desenvolvimento`/`Aguardando validacao`/`Bloqueada`). A resolucao compartilhada vive em `_resolve_terminal_target` (reusada por `finish` e `cancel`).

Bloqueia se a task ja esta em estado terminal (`Validada`, `Finalizada`, `Cancelada`). Imprime `NOME DA DEMANDA: D-NNN - #CANCELADA - ...`.

### `block`

```powershell
.\core\bin\guia.ps1 block D-NNN --reason "Por que esta pausando"
```

Pausa a task: status -> `Bloqueada`, preserva WIP, registra `task.blocks[] = [{reason, at}, ...]`. `--reason` e **obrigatorio**. Para retomar, use `unblock`.

Bloqueia se a task ja esta em estado terminal ou ja em `Bloqueada`. Imprime `NOME DA DEMANDA: D-NNN - #BLOQUEADA - ...`.

### `unblock`

```powershell
.\core\bin\guia.ps1 unblock D-NNN [--note "O que destravou"]
```

Retoma uma task pausada: status `Bloqueada` -> `Em desenvolvimento`. Fecha `task.blocks[-1].unblockedAt`. `--note` e opcional.

Falha se a task nao estava em `Bloqueada`. Imprime `NOME DA DEMANDA: D-NNN - #DEV - ...`.

### `validate` (deprecado)

Ainda existe como subcomando do CLI por compatibilidade. Nao ha mais skill para `/validate`. O fluxo recomendado e `/ready` -> humano testa -> `/finish`.

### `depends` (D-067)

Gerencia dependencias entre demandas. Uma task pode declarar que **depende** de outras; `start`/`promote` ficam **recusados** ate cada dependencia chegar a um status terminal (`Validada`, `Finalizada`, `Resolvida` ou `Cancelada`).

```powershell
# Declarar na criacao (repetivel):
.\core\bin\guia.ps1 feature "Titulo" --depends-on D-001 --depends-on D-002

# Pos-criacao:
.\core\bin\guia.ps1 depends add    [D-NNN] --on D-XYZ [--on D-ABC]
.\core\bin\guia.ps1 depends remove [D-NNN] --on D-XYZ
.\core\bin\guia.ps1 depends list   [D-NNN] [--json]
```

`add` recusa auto-dependencia, id inexistente em `tasks.json`, e qualquer dep que crie **ciclo** no grafo. `remove` e idempotente. `list` mostra cada dependencia com status atual e marca quais ainda bloqueiam.

### `stats` (D-052)

```powershell
.\core\bin\guia.ps1 stats [D-NNN] [--json]
```

Mostra o timing/throughput de uma task a partir dos timestamps ricos (ISO-8601 com timezone) capturados nas transicoes: `startedAt` (entrada em *Em desenvolvimento* via create/`start`/`promote`), `readyAt` (ultimo `ready`), `finishedAt` (terminal: Validada/Finalizada/Cancelada) e os intervalos de `blocks[]` (`blockedAt`/`unblockedAt`). Sem id, usa a task corrente.

Campos computados (segundos): `elapsedTotalSeconds` (= `finishedAt − startedAt`, wall-clock incl. pausas), `elapsedBlockedSeconds` (= Σ dos bloqueios fechados), `activeTimeSeconds` (= total − bloqueado); mais os contadores `blockCount`/`unblockCount`/`readyCount`. `--json` emite o objeto cru para consumo por agente. **Backfill:** tasks criadas antes do D-052 nao tem os campos e aparecem como `null` (nada e inventado).

### `render`

```powershell
.\core\bin\guia.ps1 render [--check] [--verb <nome>]
```

Wrapper de `core/build/render-skills.py`. Regenera as skills a partir de `core/manifest/manifest.yaml` em dois destinos:

- `plugins/guia/commands/<verbo>.md` - plugin command do Claude Code (`plugins/guia/.claude-plugin/plugin.json`, namespace `guia`). Surgem namespaced como `/guia:feature`, `/guia:bug`, `/guia:chore`, etc. (commands namespaceiam; skills surgiriam bare).
- `plugins/guia/.agents/skills/<verbo>/SKILL.md` - convencao AGENTS.md cross-tool para Codex + Antigravity.

Cada verbo do manifest emite dois arquivos. `--check` sai com codigo != 0 se qualquer um estiver fora de sincronia. `--verb <nome>` limita o render a um verbo especifico.

Os dois destinos sao distribuiveis: ao instalar o pack em outro projeto, copie `plugins/guia/commands/` (Claude) e/ou `plugins/guia/.agents/skills/` (Codex/Antigravity) junto com `plugins/guia/.claude-plugin/plugin.json`, `core/manifest/manifest.yaml`, `core/src/guia.py`, `core/bin/guia.ps1` e `.guia/`. Decisao arquitetural em [`docs/adr/0006-plugin-oficial-claude-code.md`](../adr/0006-plugin-oficial-claude-code.md).

## Aliases conversacionais

Os comandos acima sao expostos para agentes via skills/shims. No Claude Code (plugin oficial, namespace `guia`) os atalhos saem namespaced; em Codex/Antigravity (via `plugins/guia/.agents/skills/`) o nome curto continua valendo:

| Alias Claude | Alias Codex/Antigravity | Subcomando | Emoji |
| --- | --- | --- | --- |
| `/guia:feature` | `/feature` ou `$feature` | `feature` | ✨ |
| `/guia:bug` | `/bug` ou `$bug` | `bug` | 🐛 |
| `/guia:chore` | `/chore` ou `$chore` | `chore` | 🧹 |
| `/guia:backlog` | `/backlog` ou `$backlog` | `backlog` | — |
| `/guia:promote <id>` | `/promote` ou `$promote` | `promote` | — |
| `/guia:plan` | `/plan` ou `$plan` | `plan` | — |
| `/guia:start` | `/start` ou `$start` | `start` | — |
| `/guia:ready` | `/ready` ou `$ready` | `ready` | — |
| `/guia:finish` | `/finish` ou `$finish` | `finish` | — |
| `/guia:cancel` | `/cancel` ou `$cancel` | `cancel` | — |
| `/guia:block` | `/block` ou `$block` | `block` | — |
| `/guia:unblock` | `/unblock` ou `$unblock` | `unblock` | — |
| `/guia:status` | `/status` ou `$status` | `status` | — |

> **Removido na Fase 4 do ADR-0011 (2026-06-07):** `/guia:issue` e `ai issue` nao existem mais — use `/guia:bug`. Tasks legacy com `kind=issue` (ex.: `I-006`) continuam navegaveis e renderizam como "Bug (legacy)" 🐛 em `.guia/DEMANDAS.md`.
