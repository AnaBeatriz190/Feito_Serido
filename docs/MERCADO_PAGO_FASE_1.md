# Mercado Pago — Fase 1: base financeira

Esta migration cria somente o armazenamento privado para os dados financeiros do futuro Checkout Pro Marketplace via Preferences API. Ela **não** conecta ao Mercado Pago, não implementa OAuth, checkout ou webhook e não altera as RPCs, estados operacionais, itens ou estoque existentes.

## Arquivos

- Migration: `supabase/migrations/20261207142121_mercadopago_marketplace_financial_foundation.sql`
- Testes locais de contrato SQL: `tests/test_mercadopago_schema.py`

## Objetos criados

Todas as tabelas ficam no schema PostgreSQL `private`, que não deve ser incluído nos schemas expostos pelo PostgREST:

- `private.mercadopago_artisan_accounts`: vínculo artesã–conta Mercado Pago e colunas `bytea` para tokens **cifrados pela aplicação**.
- `private.order_payment_attempts`: tentativa financeira independente de `public.orders.status`, com valor, BRL, taxa da plataforma zero, chave local de idempotência e referência externa.
- `private.mercadopago_payments`: recursos de pagamento consultados no Mercado Pago.
- `private.payment_webhook_inbox`: metadados mínimos de notificações verificadas, sem guardar corpo ou assinatura brutos.
- `private.payment_outbox`: operações externas duráveis de criar preferência, cancelar pagamento e reembolsar.

As constraints monetárias mantêm `numeric(10, 2)`, exigem valor positivo e rejeitam explicitamente `NaN` nos valores de tentativa e pagamento. O outbox mantém uma FK direta para a tentativa e usa uma FK composta `(payment_id, payment_attempt_id)` para assegurar que um pagamento referenciado pertence à mesma tentativa. Para essa FK composta, `mercadopago_payments` declara `UNIQUE (id, payment_attempt_id)`; embora `id` já seja chave primária, a constraint composta é necessária como chave-alvo referenciável no PostgreSQL.

`anon` e `authenticated` não recebem acesso ao schema, tabelas ou sequências; RLS está habilitado e forçado, sem políticas de leitura. `service_role` recebe grants SQL, mas é uma credencial privilegiada que **não deve ser adicionada ao processo web atual**. O acesso futuro deve ocorrer em um componente servidor privilegiado isolado, ou por RPCs estreitas e auditadas; esta fase não implementa esse componente.

O tipo `bytea` e a separação do schema não cifram tokens automaticamente. Antes de armazenar qualquer token, a futura aplicação deve cifrá-lo com envelope encryption e chave externa ao banco, atualizar access/refresh tokens atomicamente e remover os tokens ao desconectar.

## Dependências e aplicação futura

Pré-requisitos:

1. Supabase PostgreSQL com as roles padrão `anon`, `authenticated` e `service_role`.
2. Esquema base já aplicado: `public.profiles`, `public.orders` e `gen_random_uuid()` disponíveis. No projeto atual, a base está em `supabase/schema.sql`.
3. Revisão da migration e confirmação do acesso privilegiado isolado. Não adicionar `private` aos schemas expostos do PostgREST.

Para validar futuramente, use primeiro uma instância Supabase **local e descartável**:

1. Inicie o stack local com `supabase start`.
2. Aplique `supabase/schema.sql` somente nessa instância local pelo Studio/SQL Editor local.
3. Aplique migrations locais pendentes com `supabase migration up`.
4. Execute `python -m pytest .\tests\test_mercadopago_schema.py .\tests\test_checkout.py .\tests\test_panel.py -q`.

Os testes da migration verificam estaticamente a presença das constraints de `NaN` e da chave/FK composta, sem conexão. Os testes de checkout/painel usam mocks conforme o `tests/conftest.py`; eles protegem os fluxos existentes, mas não substituem a validação do DDL em uma instância PostgreSQL descartável. Ainda é necessário confirmar em banco descartável a sintaxe, o comportamento da FK composta com `payment_id` nulo para `create_preference`, a rejeição de `NaN`, e a aplicação/reversão sob os papéis Supabase.

Não execute `supabase db push` contra Staging/Production como parte desta fase. Uma futura aplicação remota exige revisão/aprovação próprias, backup, confirmação de projeto e plano de reversão.

## Reversão

Em uma instância descartável local, depois de confirmar que não há dados necessários, a reversão estrutural é:

```sql
begin;
drop table if exists private.payment_outbox;
drop table if exists private.payment_webhook_inbox;
drop table if exists private.mercadopago_payments;
drop table if exists private.order_payment_attempts;
drop table if exists private.mercadopago_artisan_accounts;
commit;
```

O schema `private` é mantido intencionalmente: pode conter outros objetos e foi criado com `IF NOT EXISTS`. Essa reversão apaga todos os dados financeiros dessas tabelas. Se a migration já tiver sido aplicada a um ambiente compartilhado ou houver dados, **não** execute o bloco; prefira uma migration corretiva progressiva e siga o processo operacional de backup/aprovação. A reversão manual também precisa ser coordenada com o histórico de migrations do ambiente.

## Limites e próximos pontos

- Não há escrita de tokens até existir uma camada de cifragem e gestão de chaves.
- A Preferences API não recebe, por esta migration, uma garantia de idempotência do provedor; as chaves aqui criadas são locais.
- A regra online de uma única artesã, a reserva de estoque vinculada ao pagamento e a integração com a outbox exigirão uma nova RPC transacional. Não altere `place_order`, `cancel_order` nem `set_order_item_status` até essa proposta ser implementada e testada em separado.
- Ainda deve ser confirmado com o Mercado Pago o comportamento exato de `marketplace_fee` omitido/zero e a configuração de contas de teste.
