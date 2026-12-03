# Testes de integração (Supabase de homologação)

Estes testes acessam um **projeto Supabase exclusivo de homologação**. Eles não fazem parte da suíte padrão (`pytest`), que usa apenas mocks.

> ⚠️ Nunca aponte estes testes para o banco de produção. As travas do `conftest.py` recusam a execução quando a URL coincide com `PRODUCTION_SUPABASE_URL` ou quando a chave secreta é usada.

## Como rodar

No GitHub Actions: aba **Actions → Integration (staging) → Run workflow**. É preciso configurar antes o ambiente `staging` (veja `docs/CI_CD.md`).

Localmente (PowerShell):

```powershell
$env:SUPABASE_TEST_ENVIRONMENT = "staging"
$env:INTEGRATION_SUPABASE_URL = "https://SEU-PROJETO-DE-HOMOLOGACAO.supabase.co"
$env:INTEGRATION_SUPABASE_PUBLISHABLE_KEY = "sb_publishable_..."
$env:PRODUCTION_SUPABASE_URL = "https://SEU-PROJETO-DE-PRODUCAO.supabase.co"   # trava de segurança
pytest integration_tests -m integration
```

Sem essas variáveis, os testes são pulados (não falham).

## O que já é verificado

- Categorias e produtos publicados são públicos; rascunhos não aparecem.
- Pedidos, itens de pedido e favoritos não são visíveis para visitantes.
- Visitantes não conseguem criar produtos nem pedidos.
- Perfis de compradores não são expostos.

## Próximos testes recomendados

1. **RLS com usuários autenticados:** criar, no projeto de homologação, uma compradora e uma artesã de teste e verificar que cada uma só vê os próprios pedidos e produtos.
2. **Funções de pedido:** `place_order` recusa estoque insuficiente e baixa o estoque corretamente; `cancel_order` devolve o estoque.
3. **Transições de status:** `set_order_item_status` recusa transições inválidas.
4. **Migrations:** aplicar `supabase/schema.sql` em um banco vazio (Supabase CLI local ou projeto descartável) e rodar novamente para provar que o script é idempotente.
5. **Integridade:** chaves estrangeiras e `check constraints` (preço positivo, quantidade de 1 a 99).

Testes que gravam dados devem criar registros com prefixo identificável (ex.: `ci-`) e removê-los ao final, sempre no projeto de homologação.
