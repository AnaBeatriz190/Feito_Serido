# Mercado Pago (teste) pelo checkout da loja

Em Staging explicitamente autorizado, a opção **Mercado Pago (teste)** aparece no checkout normal para um carrinho com produtos de uma única artesã. A preferência usa os produtos, preços e quantidades carregados do catálogo no backend. O teste não cria pedidos, não altera estoque e não confirma o pagamento. Não há OAuth, webhook ou fluxo de produção.

## Habilitar em Staging

Configure no ambiente protegido da aplicação de Staging:

- `APP_ENV=staging`
- `MERCADOPAGO_TEST_DEMO_ENABLED=true` — autorização explícita; o padrão é desabilitado.
- `MERCADOPAGO_TEST_ACCESS_TOKEN` — Access Token de **teste** da aplicação Mercado Pago. Obtenha-o selecionando **Test** no painel Developers.
- `MERCADOPAGO_TEST_RETURN_BASE_URL` — origem pública HTTPS desta aplicação, sem caminho, query ou fragmento (por exemplo, `https://staging.exemplo.com`).
- As configurações existentes de Staging, incluindo `STAGING_PROJECT_REF`, `SUPABASE_URL` e `SUPABASE_PUBLISHABLE_KEY`, que conectam o catálogo ao projeto de homologação.

O domínio de retorno precisa ser um nome DNS público; `localhost`, IPs locais, domínios reservados, HTTP e portas diferentes de 443 são recusados antes de chamar a API. Reinicie o processo web após configurar as variáveis. Não configure a flag nem o token em Production. A aplicação sempre bloqueia a opção em Production, mesmo se a flag for definida.

## Executar pelo fluxo normal

1. Acesse a aplicação Staging e entre como compradora.
2. No catálogo de Staging, adicione produtos ao carrinho. Para testar Mercado Pago, mantenha produtos de uma única artesã.
3. Abra o carrinho, avance para o checkout e selecione **Mercado Pago (teste)**.
4. Envie o formulário. O navegador será redirecionado ao sandbox do Mercado Pago.

Carrinhos de várias artesãs não exibem a opção; uma tentativa de POST manipulada também é recusada com mensagem explicativa. Os meios manuais existentes não mudam. Se o estoque mudou desde que o carrinho foi carregado, revise o carrinho antes de iniciar o teste.

## Rota `/demonstracao/mercado-pago/` retornando 404

A rota é registrada pela aplicação, mas retorna 404 intencionalmente se `APP_ENV` não for `development` ou `staging`, ou se `MERCADOPAGO_TEST_DEMO_ENABLED` não estiver explicitamente habilitada. Em Staging, verifique essas variáveis no processo web e reinicie-o após a configuração. A rota é apenas uma página de orientação para seguir pelo catálogo/carrinho; o checkout de pagamento começa no fluxo normal.

## Diagnóstico do erro após Continuar

A preferência anterior enviava apenas `items`: não enviava `payer`, `back_urls` nem `auto_return`. Na documentação atual da Preferences API, `items` e o Access Token são obrigatórios, mas `payer` é opcional. Portanto, a ausência de `payer` não é, por si só, um defeito da preferência. Também não havia URL `localhost` ou `127.0.0.1` na requisição, pois nenhum `back_urls` era enviado. A falta de `back_urls` explica não retornar automaticamente ao site, mas não permite concluir que ela causou a mensagem de erro ao continuar o pagamento.

Esta alteração inclui `back_urls` HTTPS validados e `auto_return=approved`, necessários para a experiência de retorno. O modo Sandbox ainda depende de usar o Access Token obtido no seletor **Test** e os dados de cartão de teste do país da conta. Para o teste documentado, abra uma janela anônima sem sessão do Mercado Pago, use um e-mail válido se solicitado e preencha cartão, validade, CVV e titular conforme o cenário da [documentação oficial de cartões de teste](https://www.mercadopago.com.br/developers/pt/docs/your-integrations/test/cards). Por exemplo, o cenário aprovado usa titular `APRO` e o documento de teste indicado nessa página. Uma conta compradora de teste só é necessária quando o cenário exige login; o fluxo padrão de cartão não exige uma.

Sem executar uma compra nem consultar a resposta real da conta Mercado Pago, não é possível determinar qual dado específico provocou o “Ops”. Se a mensagem persistir usando o cartão/campos oficiais e credenciais do ambiente **Test**, confira o detalhe do erro no painel de pagamentos de teste. Não envie tokens ou dados de cartão reais.

## Limites de segurança

O POST do checkout é protegido por CSRF. O backend reconstrói as linhas da preferência a partir do carrinho da sessão e dos dados atuais do catálogo; não usa preço, quantidade ou ID de produto financeiro enviados pelo navegador. Preços e quantidades são validados, e somente um grupo de artesã pode prosseguir.

A Preferences API recebe o token exclusivamente no header `Authorization` e o código lê somente `MERCADOPAGO_TEST_ACCESS_TOKEN`. `payer` é omitido porque é opcional; não se envia o e-mail do perfil da loja ou do comprador automaticamente. O redirecionamento usa exclusivamente `sandbox_init_point`, nunca `init_point`, e exige HTTPS, host exato `sandbox.mercadopago.com.br`, caminho de redirecionamento esperado e `pref_id`. Destinos diferentes são recusados.

As três telas de retorno (`success`, `pending`, `failure`) são informativas. Ignoram parâmetros de query, removem-nos da URL e deixam explícito que nenhum estado financeiro foi verificado. O fluxo não chama `place_order`, não limpa o carrinho e não grava ou atualiza tabelas financeiras ou de estoque. Para isso, uma etapa futura exigirá implementação própria e validação confiável do pagamento.

## Retornos durante desenvolvimento

Como o seletor Mercado Pago (teste) permanece exclusivo de Staging autorizado, prefira configurar `MERCADOPAGO_TEST_RETURN_BASE_URL` com o domínio HTTPS já publicado de Staging. Não use `http://localhost:5000` nas preferências: o Mercado Pago recusa domínios locais para `back_urls`.

Para inspecionar as páginas de retorno em código local, acesse-as diretamente em `http://127.0.0.1:5000/demonstracao/mercado-pago/retorno/success` (ou `pending`/`failure`) com Development e a flag explicitamente habilitados. Se for indispensável receber o redirecionamento do Mercado Pago numa máquina local, use um túnel HTTPS temporário, como `ngrok http 5000`, e configure a URL pública gerada como `MERCADOPAGO_TEST_RETURN_BASE_URL` somente no processo de teste de Staging. Aponte o túnel para uma instância local isolada, sem dados reais ou credenciais de produção; um túnel torna a aplicação local acessível pela Internet. Nunca altere a configuração de Production. Ao terminar, remova a variável e encerre o túnel.

Referências oficiais:

- [Preferências de pagamento do Checkout Pro](https://www.mercadopago.com.br/developers/pt/docs/checkout-pro-preferences/create-payment-preference)
- [Referência da API — criar preferência](https://www.mercadopago.com.br/developers/pt/reference/online-payments/checkout-pro-preferences/create-preference/post)
- [Configurar URLs de retorno](https://www.mercadopago.com.br/developers/pt/docs/checkout-pro-preferences/configure-back-urls)
- [Credenciais](https://www.mercadopago.com.br/developers/en/docs/checkout-pro-orders/resources/credentials) — Access Token de teste é uma credencial privada de backend.
- [Testar uma integração Checkout Pro](https://www.mercadopago.com.br/developers/pt/docs/checkout-pro-orders/integration-test-introduction)
- [Contas de teste](https://www.mercadopago.com.br/developers/pt/docs/your-integrations/test/accounts)
- [Cartões de teste](https://www.mercadopago.com.br/developers/pt/docs/your-integrations/test/cards)

## Testes locais com mocks

Os testes não acessam Staging/Production, não enviam pagamentos e simulam a resposta da Preferences API:

```powershell
python -m pytest .\tests\test_mercadopago_demo.py .\tests\test_checkout.py -q
```
