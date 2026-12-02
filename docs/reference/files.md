# Reference: arquivos do processo

## Layout

```text
.guia/
  process.json       Configuracao do pacote neste projeto.
  tasks.json         Fonte programatica das demandas.
  backlog.json       Itens futuros, ainda nao iniciados.
  current-task.json  Demanda ativa.
  demand-title.txt   Titulo da demanda corrente (pointer estavel; rename do chat e opcional).
  docs-map.yaml      Opcional. Declaracao dos docs vivos para o hook do `finish`.
  reports/           Relatorios gerados por ready/finish.
  DEMANDAS.md        Historico legivel por humano. Espelha tasks.json em prosa.
  historico/         Demandas antigas arquivadas (D-090). Marcado ai-skip.

core/
  src/guia.py                CLI portavel, Python puro.
  bin/guia.ps1               Wrapper Windows que localiza Python e invoca core/src/guia.py.
  build/render-skills.py   Regenera plugins/guia/commands/ e plugins/guia/.agents/skills/ a partir do manifest.
  manifest/manifest.yaml   Fonte unica das skills (Codex, Claude, Antigravity).
  lock/check-lock.py       CLI de locks: list, lock, unlock, audit, check.
  hooks/commit-msg         Hook que valida marcas [unlock:<id>] (`git config core.hooksPath core/hooks`).
  templates/               Snippets enviados pro consumidor durante install.

plugins/guia/
  .claude-plugin/plugin.json       Manifest oficial Claude Code (name=guia). Define namespace dos skills.
  .claude-plugin/marketplace.json  Catalogo do marketplace local (source `../`, plugin root = plugins/guia/).
  commands/<verbo>.md              Saida do render para Claude Code (plugin command -> /guia:<verbo>). NAO editar a mao.
  .agents/skills/<verbo>/SKILL.md  Saida do render para Codex/Antigravity (convencao AGENTS.md). NAO editar a mao.

.guia/locks/
  registry.yaml      Fonte da verdade da lista de travas.
  lock-ignore.txt    Arquivos que nunca devem ser travados.
```

## `.guia/process.json`

Configuracao por projeto. Inclui:

- nome do projeto;
- comandos de teste e validacao;
- politica de lock (autovalidacao, etc.);
- `delivery.mode` (D-109): `direct` (padrao, quando ausente) ou `pr`. No modo `pr`, cada demanda trabalha num worktree ligado e o estado (`tasks.json`, `backlog.json`, `current-task.json`, `DEMANDAS.md`) mora so na arvore principal, fora do git: rodado de dentro de um worktree, o motor le e grava o `.guia/` da principal. Valor desconhecido conta como `direct`;
- `delivery.commit` (D-112): `format` = `legacy` (padrao: `kind(ID): titulo` + rodape `Task:`) ou `gitmoji-conventional` (`<emoji> <tipo>(ID): titulo`, corpo com o porque, marcas `[unlock:]` e `Co-Authored-By` de `coAuthor`); `delivery.baseBranch` (padrao `main`) e a base contra a qual se medem os arquivos da demanda para as travas;
- `delivery.worktree` (D-113, modo `pr`): modelos `path` (padrao `../{repo}-worktrees/{idCompact}` desde D-202; antes `../{repo}-{idCompact}`, que enchia a pasta pai - worktrees antigos seguem valendo pelo caminho gravado na demanda), `branch` (`{idLower}-{slug}`) e `from` (`origin/{baseBranch}`); `envFiles` copiados da principal para o worktree; `junctions` = pastas da principal ligadas no worktree (juncao no Windows, link simbolico no resto), criadas e desfeitas pelo motor. Placeholders: `{repo}`, `{id}`, `{idLower}`, `{idCompact}`, `{slug}` (titulo sem acento), `{baseBranch}`. No modo `direct` seguem os fixos `.claude/worktrees/<slug>` e `codex/<slug>`;
- `skills` (D-114, R12): skill acionada por etapa - `commit` (padrao: deteccao por nome do D-054), `ready` (`delivery-report`), `quality` (a lista de `QUALITY_SKILL_SUGGESTIONS`), `audit` (`pr-audit`; portao: sem a skill, o checklist embutido do `guia audit`, D-123), `deps` (`pr-bump`; sem ela o lote para e avisa: juntar versoes exige juizo, D-149). Valor: nome, lista, ou `null` (etapa sem skill); ausente = padrao. O motor anuncia, o agente confere se a skill existe e roda, e o resultado fica em `skillsRun` da demanda (`ran`/`missing`/`disabled`, via `--skill-ran`, `--skill-missing` e `--quality-skill`). Skill ausente nao trava a etapa;
- `delivery.audit.statusContext` (D-118): nome do status que a auditoria grava (padrao: o que o workflow de `issue_comment` grava). O `doctor --delivery` confere que a protecao o exige e que bate com o workflow;
- `delivery.changelog` (D-121): `style` = `inline` (padrao: entrada escrita no CHANGELOG) ou `fragments` (`guia changelog add`/`compile`); `dir` (padrao `changelog.d`), `file` (padrao `CHANGELOG.md`), `categoryByKind`;
- `delivery.gate.full` (D-122): comandos do portao completo que o `ship` roda no worktree antes do push (lista; cada um sem shell). O `ship` pula o tree que ja passou por estes mesmos comandos (D-182): cada passagem limpa grava `HEAD^{tree}` + a impressao dos comandos em `.guia/gate-passed.json` (estado local, fora do git); `guia gate` roda o portao e grava, `ship --rerun-gate` (ou `gate --rerun`) forca rodar de novo. Cada passagem grava tambem `task`, `mode` (`full`/`delta`) e `base` (merge-base com a `baseBranch`) - D-215. `delivery.gate.delta` (D-215, opcional): comandos enxutos que o `ship` roda no lugar do `full` quando decide o modo delta; sem ele, o `full` roda com `GUIA_GATE_MODE=delta` e `GUIA_GATE_BASE=<sha>` no ambiente e o projeto escolhe o que pular. O contrato do ambiente e a regra do modo estao em [`cli.md`](cli.md#ship). O CI do PR segue o juiz completo; `delivery.pr.requestToTest` (padrao `true`) e `delivery.pr.footer` (texto no fim do corpo do PR);
- `delivery.queue` (D-127): `ciTimeoutMinutes` (padrao 40) e `leaseStaleMinutes` (padrao 10) do executor da fila;
- `delivery.queue.conflicts` (D-164): `return` (padrao: conflito volta ao autor) ou `manager` (fica na fila em `conflict` para o gerente resolver);
- `delivery.queue.requiredChecks` (D-201): o que o executor faz quando o repositorio **nao tem politica de checks obrigatorios** (sem protecao de branch, `gh pr checks --required` sai com erro). `fallback` (padrao) julga pelos checks que rodaram - todos verdes libera, qualquer vermelho barra; `strict` so aceita politica de obrigatorios de verdade e deixa o item esperando. Valor desconhecido e **recusado** com a lista do que se aceita (num portao de merge, nao se assume a opcao mais frouxa em silencio), e no leitor qualquer valor diferente de `fallback` cai no lado estrito. O `mergeStateStatus` do GitHub segue sendo quem nega o merge sem protecao liberada;
- `delivery.queue.freezeOn` (D-216): **quais checks da main congelam a fila** depois de um merge. `"required"` (padrao) - os checks obrigatorios da protecao da `baseBranch` (branch protection e rulesets, lidos pelo `gh`); sem protecao legivel, os runs de workflow disparados pelo `push` do merge, o que deixa de fora os jobs dinamicos do GitHub (`Dependabot Updates`, CodeQL padrao), os agendados e os manuais. Obrigatorio que nao reporta no commit da main (ex.: o status da auditoria, que so existe no head do PR) conta como pendente enquanto o CI do push roda e e ignorado depois. Lista de nomes (`["CI", "test"]`) - so esses, por nome de workflow ou de check/job. `"all"` - qualquer run do commit (o comportamento anterior a D-216). Valor desconhecido e recusado. Congelada, a fila so integra item `hotfix` e descongela sozinha quando a main volta ao verde (ver [`cli.md`](cli.md#queue));
- `delivery.queue.noChecks` (D-201): repositorio onde **nenhum check reporta** ate o prazo. `wait` (padrao) deixa o item esperando e grava o motivo no log da fila; `merge` libera - decisao explicita de quem sabe que ali nao ha o que provar. Nao alcanca check vermelho nem check atrasado;
- `delivery.dependencies.trigger` (D-129): `on-idle` (padrao: o executor cria o lote do Dependabot com a fila vazia) ou outro valor para so `guia deps --now`; `delivery.dependencies.autonomy` (D-149): nivel de autonomia de cada lote novo (`manual`/`pr`/`queue`/`pilot`, limitado por `autonomy.ceiling`; ausente = o `autonomy.default`);
- `autonomy` (D-133): `default` (padrao `manual`) e `ceiling` (padrao `pilot`) dos niveis `manual` < `pr` < `queue` < `pilot`; `alwaysHuman` (globs que sempre param no dono) e `alwaysHumanLocks` (`"*"` ou lista de travas cujo `[unlock:]` para no dono) (D-134); `alwaysHuman: []` explicito desliga os caminhos (D-193); `solo` (`"on"`, D-193, ADR-0021: perfil SOLO local, so pelo `configure` - `[unlock:]` nao segura a fila, sem `alwaysHuman` proprio nenhum caminho para, `audit --approve` recusa achados acima do limite e `feature` entra nos tipos do auto-finish; D-200: tela e `alwaysHuman` viram aviso em `finish.warnings`, e o `queue run` varre as `Integrada`); `autoFinish` (D-135, R7: `kinds`, `bugRequiresRegressionTest`, `requireMainGreen`, `maxOpenFindings`, `blockIfUiChanged`, `uiPaths`, `testPaths`, `blockIfAlwaysHuman`, `remindAfterDays`; cada chave sobrepoe o padrao);
- `briefing.required` (D-205): `true` exige a explicacao do plano ao dono, em linguagem acessivel, antes da implementacao - o `next` de uma demanda `Em desenvolvimento` sem ela responde `brief` e o `ready` recusa; grava-se com `plan <id> --brief-file <arquivo>` (ou `--brief`, tambem no `start`) em `briefing` da demanda (`text`, `at`), que o `status` e o detalhe do painel mostram. Ausente ou `false` = nao exigida (epicos nunca);
- `archive.keepInDemandas` (D-090): quantas demandas mais recentes ficam em `.guia/DEMANDAS.md` antes do arquivamento (default `30`). As mais antigas migram para `.guia/historico/DEMANDAS.md`.

## `.guia/tasks.json`

Lista todas as demandas (features, bugs e chores) com status. Fonte programatica - leia daqui em vez de fazer parse de `.guia/DEMANDAS.md`.

`schemaVersion: 2` (D-052) adiciona timing rico por task: `startedAt` (entrada em desenvolvimento), `readyAt` (ultimo `ready`), `finishedAt` (estado terminal) em ISO-8601 com timezone, `readyCount`, e `blockedAt`/`unblockedAt` em cada item de `blocks[]`. Tasks anteriores ao D-052 nao tem esses campos (backfill = `null`). Use `guia stats <id>` para os derivados (elapsed total, tempo ativo) em vez de calcular a mao.

## `.guia/current-task.json`

A demanda ativa no momento. Contem `taskId`, `status`, `title`, `demandTitle`.

Exemplo:

```json
{
  "taskId": "D-016",
  "status": "Em desenvolvimento",
  "title": "Adicionar comando de export",
  "demandTitle": "D-016 ✨ - #DEV - Adicionar comando de export"
}
```

## `.guia/backlog.json`

Itens futuros (`B-NNN`). Cada entrada tem id, titulo e contexto. Promovidos via `/promote` viram feature, bug ou chore.

## `.guia/docs-map.yaml`

Opcional. Declara os documentos vivos do projeto (README, CHANGELOG, docs/reference, ADRs, etc.) e quando cada um deve ser considerado para atualizacao. Quando presente, o `guia.py finish` bloqueia o fechamento ate o agente registrar o que fez com cada candidato. Quando ausente, o hook vira no-op com aviso amigavel.

Schema completo em [`docs-map.md`](docs-map.md). Receita de uso em [`docs/how-to/manter-docs-atualizados.md`](../how-to/manter-docs-atualizados.md).

## `.guia/reports/`

Relatorios gerados por `ready` e `finish`. Nome no formato `<task-id>-<acao>-<timestamp>.md`. Servem como historico granular alem do `.guia/DEMANDAS.md`.

## `.guia/DEMANDAS.md`

Historico humano-legivel. Cada secao tem:

- ID e titulo;
- status;
- origem e tipo;
- contexto;
- arquivos modificados;
- o que foi feito;
- validacoes feitas;
- validacoes pendentes.

O script reescreve este arquivo a cada operacao. Nao edite a mao - voce sera sobrescrito.

Para nao crescer sem limite (e inflar o contexto do agente a cada operacao), o upsert mantem apenas as `archive.keepInDemandas` demandas mais recentes (default `30`) e arquiva as antigas em `.guia/historico/DEMANDAS.md` (D-090). `tasks.json` continua a fonte autoritativa de IDs - o arquivamento do `.md` nunca afeta a geracao do proximo ID.

## `.guia/historico/DEMANDAS.md`

Arquivo unico de historico (D-090). Recebe as demandas mais antigas retiradas de `.guia/DEMANDAS.md` quando o catalogo passa de `archive.keepInDemandas`. Comeca com o marcador `<!-- guia-fluxo: archive=true ai-skip=true -->` no topo: o agente deve checa-lo **antes** de carregar e pular o arquivo (nao puxar historico arquivado pro contexto). O append deduplica por ID, entao rodar o arquivamento varias vezes nao duplica nem corrompe.

## `.guia/locks/lock-ignore.txt`

Lista de paths/globs que **nunca** devem ser travados. Hoje inclui `.gitignore` e o proprio `.guia/locks/lock-ignore.txt`. Existe para evitar lock global acidental em arquivos triviais.

## `plugins/guia/.claude-plugin/plugin.json`

Manifest oficial do plugin Claude Code (spec: <https://code.claude.com/docs/en/plugins>). Define `name` (`ai`, vira namespace dos atalhos: `/guia:feature`, `/guia:bug`, ...), `description`, `version` e metadados (author, homepage, repository, license). Mudar so para bump de versao ou ajuste de metadados.

## `core/manifest/manifest.yaml`

Fonte unica das skills do pack. Estrutura por verbo + targets (`agent_skill` para Codex/Antigravity, `claude_command` para Claude Code). Editado a mao; consumido pelo `core/build/render-skills.py`.

## `plugins/guia/commands/<verbo>.md`

Saida do `core/build/render-skills.py` para Claude Code (plugin **command**, surge namespaced como `/guia:<verbo>` - plugin skills surgiriam bare). Cada verbo do manifest produz um arquivo flat. Nao editar manualmente. Edite `core/manifest/manifest.yaml` e rode `render-skills.py`.

## `plugins/guia/.agents/skills/<verbo>/SKILL.md`

Saida do `core/build/render-skills.py` para Codex + Antigravity (convencao AGENTS.md cross-tool, <https://agents.md/>). Cada verbo do manifest produz um arquivo. Nao editar manualmente. Edite `core/manifest/manifest.yaml` e rode `render-skills.py`.

Decisao arquitetural do layout em [`../adr/0006-plugin-oficial-claude-code.md`](../adr/0006-plugin-oficial-claude-code.md).
