# Regressão SQL do Supabase Staging

Esta suíte não faz parte da coleta padrão de `pytest`. Ela chama explicitamente
as funções SQL reais e usa conexões PostgreSQL distintas. **Não a execute contra
Production.**

## Estado da proposta SQL

[`supabase/proposals/PROPOSTA_NAO_EXECUTADA_20261201_ordem_de_bloqueios.sql`](../supabase/proposals/PROPOSTA_NAO_EXECUTADA_20261201_ordem_de_bloqueios.sql)
é uma proposta transportada para revisão, não uma migração aplicada. Ela fica
fora de `supabase/migrations`; o `supabase/schema.sql` continua sem essas
alterações. Não presuma que Staging ou Production contenham essa proposta. Antes
de qualquer aplicação futura, compare as funções, assinaturas, owners, grants e
triggers com o banco de desenvolvimento e valide primeiro nesse ambiente.

## Pré-requisitos

- `APP_ENV=staging` e `SUPABASE_URL` da fonte selecionada. A fonte é exclusivamente
  o ambiente do processo ou `.env.staging` com `APP_ENV=staging`; não há combinação
  entre elas nem fallback para `.env`. Se qualquer variável de configuração
  Supabase, segredo ou contato estiver no processo, use o processo como fonte
  completa e inclua `SUPABASE_URL`. Para esta validação não são necessárias
  chaves Supabase publishable ou secret/service-role.
- `STAGING_PROJECT_REF`, copiado do painel do projeto Staging por um canal confiável.
  Configure-a na mesma fonte selecionada que a URL. A validação aceita somente
  `https://<referência>.supabase.co` e compara a identidade com o host do DSN
  antes de abrir conexões de teste.
- `STAGING_TEST_BUYER_ID` e `STAGING_TEST_ARTISAN_ID`, UUIDs conferidos no painel
  do Staging para as contas fictícias listadas abaixo. A suíte confere os papéis
  em `public.profiles` e não consulta `auth.users`.
- Uma URI PostgreSQL do projeto Staging: Direct Connection ou Shared Session
  Pooler (Supavisor, Session mode). Se `STAGING_TEST_DATABASE_URL` não estiver
  definido no processo, a suíte a solicita com entrada oculta.
- As contas fictícias `cliente@demo.feitonoserido.local` (perfil `buyer`) e
  `tiao@demo.feitonoserido.local` (perfil `artisan`) já existentes no Staging.
  Não são necessárias senhas de usuário nem a chave Supabase `service_role`.
- Uma credencial PostgreSQL exclusiva de Staging. Ela precisa conectar ao banco,
  usar o schema `public`, assumir `authenticated`, ler `profiles`, `categories`,
  `products`, `orders`, `order_items`, `favorites` e `reviews`, inserir/remover
  produtos de teste e atualizar/remover pedidos de teste. Os bloqueios explícitos
  `FOR UPDATE` também exigem privilégio `UPDATE` nas tabelas bloqueadas
  (`orders`, `order_items`, `products`); a única atualização direta é de
  `orders.status`. Como a suíte cria, consulta e limpa fixtures por SQL direto em
  tabelas com RLS, a credencial precisa ser proprietária das tabelas ou ter
  `BYPASSRLS`, além desses grants explícitos.
  Essa permissão é poderosa: use uma credencial dedicada, limitada ao projeto
  Staging, e não uma chave Supabase `service_role`. As funções de pedido usadas
  com claims exigem `EXECUTE` para `authenticated` e associação do login a esse
  papel. `refresh_order_status` está revogada para `authenticated`; o login
  precisa de `EXECUTE` nessa função. As sessões do teste usam o mesmo login, então
  ele só precisa observar suas próprias linhas em `pg_stat_activity`.
- Schema e categorias já aplicados no Staging. A suíte não aplica migrações.

Antes de conectar, a suíte valida `APP_ENV=staging`, a referência da
`SUPABASE_URL` selecionada contra `STAGING_PROJECT_REF` e a URI escolhida:

- Direct Connection: host exato `db.<referência-Staging>.supabase.co`, porta
  5432 (ou omitida, o padrão PostgreSQL).
- Shared Session Pooler: host oficial `aws-<índice>-<região>.pooler.supabase.com`,
  porta 5432 e usuário exato `postgres.<referência-Staging>`.
- Transaction Pooler (porta 6543), hosts fora dos padrões oficiais, parâmetros
  de URI que possam redirecionar o host e referências de outros projetos são
  recusados. Copie a URI e o hostname do painel **Connect** do próprio projeto;
  não tente deduzir a região.

Não use uma chave administrativa Supabase como substituto da URI PostgreSQL.
Prefira a entrada oculta; não coloque a URI completa em argumentos, arquivos,
logs ou histórico do PowerShell. A URI também é ocultada da representação do
objeto de conexão da suíte.

## Compatibilidade do Session Pooler

O Shared Pooler em modo Session é a alternativa IPv4 à Direct Connection. Nesse
modo, a sessão do cliente conserva sua conexão PostgreSQL enquanto estiver
aberta. Assim, as transações, locks transacionais e `SET LOCAL ROLE` usados pela
suíte não atravessam o limite de sessão. O Transaction Pooler não é compatível
com esse harness e é recusado pela porta 6543. Consulte a
[documentação de conexão do Supabase](https://supabase.com/docs/guides/database/connecting-to-postgres),
que descreve o modo Session como compatível com estado de sessão; o modo
Transaction devolve a conexão ao pool entre transações.

A suíte cria várias conexões simultâneas para sincronizar bloqueios. Confirme
que o pool do projeto tem capacidade livre suficiente para essas conexões. A
validação local não garante disponibilidade de slots ou conectividade no
ambiente Supabase.

## Execução explícita no PowerShell

### Pré-verificação da conexão

Antes de executar a suíte, é possível validar a conexão e os privilégios sem
criar ou modificar dados. A pré-verificação pede a URI por entrada oculta,
valida o destino Direct ou Session Pooler contra a `SUPABASE_URL` selecionada e
`STAGING_PROJECT_REF`, e executa
somente consultas de diagnóstico numa transação `READ ONLY`. Ela não inicia os
testes de concorrência:

```powershell
python -m pip install -r .\staging_tests\requirements.txt
$env:APP_ENV = "staging"
$env:STAGING_PROJECT_REF = "<referência conferida no painel do Staging>"
$env:SUPABASE_URL = "https://<referência>.supabase.co"
python .\staging_tests\check_postgres_staging.py
```

A Direct Connection requer IPv6 por padrão; o complemento IPv4 do Supabase
também permite usá-la em rede IPv4. Se esse complemento não estiver disponível,
use a URI Shared Session Pooler do mesmo projeto. A pré-verificação aceita os
dois modos explicitamente, informa qual validou e não seleciona um destino
alternativo por conta própria.

```powershell
python -m pip install -r tests/requirements.txt -r staging_tests/requirements.txt
$env:APP_ENV = "staging"
$env:STAGING_PROJECT_REF = "<referência conferida no painel do Staging>"
$env:SUPABASE_URL = "https://<referência>.supabase.co"
$env:STAGING_TEST_BUYER_ID = "<UUID da conta fictícia buyer no Staging>"
$env:STAGING_TEST_ARTISAN_ID = "<UUID da conta fictícia artisan no Staging>"
python -m pytest .\staging_tests\order_sql_concurrency.py -v
```

Forneça `STAGING_TEST_DATABASE_URL` por um mecanismo seguro antes do comando, ou
informe a URI no prompt oculto. Não a inclua em argumentos, arquivos versionados
ou histórico do PowerShell.

## Escopo e limpeza

Cada teste cria produtos e pedidos com IDs gerados pelo banco. O teardown registra
somente IDs retornados com sucesso e apaga pedidos apenas se ID, comprador e nota
marcadora ainda corresponderem; depois apaga produtos apenas se ID e artesã
corresponderem e não houver pedidos, favoritos ou avaliações referenciando-os.
Itens são removidos pela cascata do pedido. Se qualquer produto estiver ausente
ou tiver referência externa, toda a transação de limpeza é revertida. Nunca há
limpeza genérica por prefixo, email ou slug.

Os conflitos de cancelamento bloqueiam somente o pedido-alvo. As duas operações
são iniciadas em sequência controlada e a suíte verifica em `pg_stat_activity`
que ambas aguardam esse lock específico antes de liberá-lo. Uma sonda com
`FOR UPDATE NOWAIT` verifica que a operação da artesã não adquiriu o item antes
do pedido.
Nos checkouts, os payloads contêm os mesmos dois produtos em ordens opostas; a
suíte bloqueia o produto de menor UUID, confirma que ambas as sessões aguardam esse
lock e verifica que o segundo checkout não reteve o produto de maior UUID. Isso
exercita as ordens de lock relevantes, não apenas uma barreira sem contenção real.

As conexões definem `READ COMMITTED`, `statement_timeout=45s`,
`lock_timeout=12s`, `idle_in_transaction_session_timeout=60s` e `connect_timeout=10s`.
As sondas e esperas do harness também têm limites locais. A observação de sessões
concorrentes e a conclusão sem erro `40P01` significam apenas que aquela execução
não observou deadlock; não provam ausência universal de deadlocks.

Uma interrupção abrupta pode ocorrer depois de um commit e antes de o ID ser salvo
na memória do processo, ou impedir o teardown. Nesse caso podem sobrar fixtures;
a suíte não tenta removê-las automaticamente em execuções futuras. Inspecione
pedidos com notas `stgsql-*` e produtos correspondentes, confirme a execução
interrompida e limpe apenas IDs identificados como pertencentes a ela. Uma falha de
timeout ou permissão no teardown também deixa o teste marcado como falho.

Os testes chamam as funções SQL diretamente e definem claims fictícios por sessão.
Eles verificam locks, estoque, pedidos e itens no PostgreSQL, mas não testam a
assinatura/validação de JWT, o transporte PostgREST nem as políticas RLS como um
fluxo HTTP completo. A suíte ainda precisa ser executada contra um PostgreSQL de
desenvolvimento antes de ser considerada aprovada para Staging.
