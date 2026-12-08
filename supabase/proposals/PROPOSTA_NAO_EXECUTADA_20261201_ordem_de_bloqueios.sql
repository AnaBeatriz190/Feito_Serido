-- PROPOSTA NÃO EXECUTADA
-- Revisar e comparar com o banco de desenvolvimento antes de qualquer aplicação.
--
-- Escopo: substituir somente os corpos de quatro funções já existentes.
-- Não cria/altera tabelas, não altera dados e não modifica grants/owners.
-- Este arquivo fica fora de supabase/migrations para não ser aplicado
-- acidentalmente por ferramentas de migração.
--
-- Pré-requisitos:
-- 1. Confirmar que as assinaturas e definições implantadas correspondem ao
--    schema local e que os grants/owners atuais são os esperados.
-- 2. Revisar triggers e operações adicionais que possam bloquear as mesmas
--    linhas de orders, order_items ou products.
-- 3. Executar primeiro em banco de desenvolvimento com testes concorrentes.
--
-- Ordem padronizada:
--   orders -> order_items (por id) -> products (por id).
-- place_order mantém sua própria linha de orders antes de bloquear os produtos,
-- que também são bloqueados por id para evitar ciclos entre checkouts.

BEGIN;

DO $preflight$
BEGIN
    IF to_regclass('public.orders') IS NULL
       OR to_regclass('public.order_items') IS NULL
       OR to_regclass('public.products') IS NULL THEN
        RAISE EXCEPTION
            'Pré-verificação falhou: orders, order_items e products precisam existir no schema public.';
    END IF;

    IF to_regprocedure('public.refresh_order_status(uuid)') IS NULL
       OR to_regprocedure('public.place_order(jsonb,jsonb)') IS NULL
       OR to_regprocedure('public.set_order_item_status(bigint,text)') IS NULL
       OR to_regprocedure('public.cancel_order(uuid)') IS NULL THEN
        RAISE EXCEPTION
            'Pré-verificação falhou: uma ou mais assinaturas locais de funções não existem no banco.';
    END IF;
END;
$preflight$;

CREATE OR REPLACE FUNCTION public.refresh_order_status(p_order_id uuid)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_total     int;
    v_cancelled int;
    v_delivered int;
    v_shipped   int;
    v_confirmed int;
    v_status    text;
BEGIN
    -- Também protege chamadas internas futuras contra a leitura dos itens
    -- seguida de bloqueio tardio da ordem.
    PERFORM 1
      FROM public.orders
     WHERE id = p_order_id
       FOR UPDATE;

    IF NOT FOUND THEN
        RETURN;
    END IF;

    SELECT count(*),
           count(*) FILTER (WHERE status = 'cancelled'),
           count(*) FILTER (WHERE status = 'delivered'),
           count(*) FILTER (WHERE status = 'shipped'),
           count(*) FILTER (WHERE status = 'confirmed')
      INTO v_total, v_cancelled, v_delivered, v_shipped, v_confirmed
      FROM public.order_items
     WHERE order_id = p_order_id;

    v_status := CASE
        WHEN v_total = 0 OR v_cancelled = v_total THEN 'cancelled'
        WHEN v_delivered + v_cancelled = v_total THEN 'delivered'
        WHEN v_shipped + v_delivered + v_cancelled = v_total THEN 'shipped'
        WHEN v_confirmed + v_shipped + v_delivered > 0 THEN 'confirmed'
        ELSE 'pending'
    END;

    UPDATE public.orders
       SET status = v_status
     WHERE id = p_order_id
       AND status <> v_status;
END;
$$;

CREATE OR REPLACE FUNCTION public.place_order(p_items jsonb, p_customer jsonb)
RETURNS public.orders
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_uid         uuid := auth.uid();
    v_order       public.orders;
    v_item        jsonb;
    v_product     public.products;
    v_product_id  uuid;
    v_qty         int;
    v_subtotal    numeric(10, 2) := 0;
    v_delivery    text := coalesce(nullif(p_customer ->> 'delivery_method', ''), 'pickup');
    v_payment     text := coalesce(nullif(p_customer ->> 'payment_method', ''), 'pix');
    v_name        text := left(trim(coalesce(p_customer ->> 'name', '')), 120);
    v_phone       text := left(trim(coalesce(p_customer ->> 'phone', '')), 30);
BEGIN
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Faça login para finalizar o pedido.';
    END IF;
    IF p_items IS NULL OR jsonb_typeof(p_items) <> 'array' OR jsonb_array_length(p_items) = 0 THEN
        RAISE EXCEPTION 'Seu carrinho está vazio.';
    END IF;
    IF jsonb_array_length(p_items) > 50 THEN
        RAISE EXCEPTION 'O carrinho tem itens demais para um único pedido.';
    END IF;
    IF char_length(v_name) < 3 THEN
        RAISE EXCEPTION 'Informe seu nome completo.';
    END IF;
    IF char_length(regexp_replace(v_phone, '\D', '', 'g')) < 10 THEN
        RAISE EXCEPTION 'Informe um telefone com DDD.';
    END IF;
    IF v_delivery NOT IN ('pickup', 'delivery') THEN
        RAISE EXCEPTION 'Forma de entrega inválida.';
    END IF;
    IF v_payment NOT IN ('pix', 'cash', 'card') THEN
        RAISE EXCEPTION 'Forma de pagamento inválida.';
    END IF;
    IF v_delivery = 'delivery' AND (
        coalesce(trim(p_customer ->> 'street'), '') = '' OR
        coalesce(trim(p_customer ->> 'number'), '') = '' OR
        coalesce(trim(p_customer ->> 'district'), '') = '' OR
        coalesce(trim(p_customer ->> 'city'), '') = '' OR
        coalesce(trim(p_customer ->> 'state'), '') = ''
    ) THEN
        RAISE EXCEPTION 'Preencha o endereço completo para entrega.';
    END IF;

    -- Valida os IDs e quantidades antes de adquirir locks de produtos.
    -- A validação de disponibilidade e estoque continua sendo feita depois
    -- dos locks, usando os registros atuais do banco.
    FOR v_item IN
        SELECT entry.value
          FROM jsonb_array_elements(p_items) AS entry(value)
    LOOP
        BEGIN
            v_qty := (v_item ->> 'quantity')::int;
        EXCEPTION WHEN OTHERS THEN
            RAISE EXCEPTION 'Quantidade inválida no carrinho.';
        END;

        IF v_qty IS NULL OR v_qty < 1 OR v_qty > 99 THEN
            RAISE EXCEPTION 'Quantidade inválida no carrinho.';
        END IF;

        BEGIN
            v_product_id := (v_item ->> 'product_id')::uuid;
        EXCEPTION WHEN invalid_text_representation THEN
            RAISE EXCEPTION 'Um dos produtos do carrinho não está mais disponível.';
        END;

        IF v_product_id IS NULL THEN
            RAISE EXCEPTION 'Um dos produtos do carrinho não está mais disponível.';
        END IF;
    END LOOP;

    INSERT INTO public.orders (
        buyer_id, customer_name, customer_phone, customer_email, delivery_method, payment_method, notes,
        address_zip, address_street, address_number, address_complement, address_district, address_city, address_state
    ) VALUES (
        v_uid, v_name, v_phone,
        left(coalesce(p_customer ->> 'email', ''), 200),
        v_delivery, v_payment,
        left(coalesce(p_customer ->> 'notes', ''), 1000),
        CASE WHEN v_delivery = 'delivery' THEN left(p_customer ->> 'zip', 12) END,
        CASE WHEN v_delivery = 'delivery' THEN left(p_customer ->> 'street', 160) END,
        CASE WHEN v_delivery = 'delivery' THEN left(p_customer ->> 'number', 20) END,
        CASE WHEN v_delivery = 'delivery' THEN left(p_customer ->> 'complement', 80) END,
        CASE WHEN v_delivery = 'delivery' THEN left(p_customer ->> 'district', 80) END,
        CASE WHEN v_delivery = 'delivery' THEN left(p_customer ->> 'city', 80) END,
        CASE WHEN v_delivery = 'delivery' THEN upper(left(p_customer ->> 'state', 2)) END
    )
    RETURNING * INTO v_order;

    -- Todas as chamadas a place_order bloqueiam produtos na mesma ordem,
    -- independentemente da ordem dos itens enviada pelo navegador.
    PERFORM p.id
      FROM public.products AS p
     WHERE p.id IN (
         SELECT DISTINCT (entry.value ->> 'product_id')::uuid
           FROM jsonb_array_elements(p_items) AS entry(value)
     )
     ORDER BY p.id
       FOR UPDATE OF p;

    FOR v_item IN
        SELECT value
          FROM jsonb_array_elements(p_items)
    LOOP
        v_qty := (v_item ->> 'quantity')::int;

        SELECT *
          INTO v_product
          FROM public.products
         WHERE id = (v_item ->> 'product_id')::uuid
           AND status = 'published'
           FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Um dos produtos do carrinho não está mais disponível.';
        END IF;
        IF v_product.artisan_id = v_uid THEN
            RAISE EXCEPTION 'Você não pode comprar o próprio produto "%".', v_product.name;
        END IF;
        IF NOT v_product.made_to_order THEN
            IF v_product.stock < v_qty THEN
                RAISE EXCEPTION 'Estoque insuficiente para "%". Disponível: %.', v_product.name, v_product.stock;
            END IF;
            UPDATE public.products
               SET stock = stock - v_qty
             WHERE id = v_product.id;
        END IF;

        INSERT INTO public.order_items (
            order_id, product_id, artisan_id, product_name, product_slug, product_image,
            unit_price, quantity, made_to_order
        ) VALUES (
            v_order.id, v_product.id, v_product.artisan_id, v_product.name, v_product.slug,
            v_product.images[1], v_product.price, v_qty, v_product.made_to_order
        );

        v_subtotal := v_subtotal + v_product.price * v_qty;
    END LOOP;

    UPDATE public.orders
       SET subtotal = v_subtotal,
           total = v_subtotal + shipping_fee
     WHERE id = v_order.id
    RETURNING * INTO v_order;

    RETURN v_order;
END;
$$;

CREATE OR REPLACE FUNCTION public.set_order_item_status(p_item_id bigint, p_status text)
RETURNS public.order_items
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_item        public.order_items;
    v_order_id    uuid;
    v_artisan_id  uuid;
BEGIN
    -- Verificação preliminar sem lock: evita que uma chamada não autorizada
    -- bloqueie a ordem. order_id/artisan_id são relidos após adquirir os locks.
    SELECT oi.order_id, oi.artisan_id
      INTO v_order_id, v_artisan_id
      FROM public.order_items AS oi
     WHERE oi.id = p_item_id;

    IF NOT FOUND
       OR (v_artisan_id IS DISTINCT FROM auth.uid() AND NOT public.is_admin()) THEN
        RAISE EXCEPTION 'Item de pedido não encontrado.';
    END IF;

    PERFORM 1
      FROM public.orders AS o
     WHERE o.id = v_order_id
       FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Item de pedido não encontrado.';
    END IF;

    SELECT *
      INTO v_item
      FROM public.order_items AS oi
     WHERE oi.id = p_item_id
       AND oi.order_id = v_order_id
       FOR UPDATE;

    IF NOT FOUND
       OR (v_item.artisan_id IS DISTINCT FROM auth.uid() AND NOT public.is_admin()) THEN
        RAISE EXCEPTION 'Item de pedido não encontrado.';
    END IF;

    IF NOT (
        (v_item.status = 'pending'   AND p_status IN ('confirmed', 'cancelled')) OR
        (v_item.status = 'confirmed' AND p_status IN ('shipped', 'delivered', 'cancelled')) OR
        (v_item.status = 'shipped'   AND p_status = 'delivered')
    ) THEN
        RAISE EXCEPTION 'Não é possível mudar este item de "%" para "%".', v_item.status, p_status;
    END IF;

    IF p_status = 'cancelled' AND NOT v_item.made_to_order AND v_item.product_id IS NOT NULL THEN
        UPDATE public.products
           SET stock = stock + v_item.quantity
         WHERE id = v_item.product_id;
    END IF;

    UPDATE public.order_items
       SET status = p_status
     WHERE id = p_item_id
    RETURNING * INTO v_item;

    PERFORM public.refresh_order_status(v_item.order_id);
    RETURN v_item;
END;
$$;

CREATE OR REPLACE FUNCTION public.cancel_order(p_order_id uuid)
RETURNS public.orders
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_order public.orders;
BEGIN
    -- Ordem de locks comum a todas as mutações: pedido, itens, produtos.
    SELECT *
      INTO v_order
      FROM public.orders
     WHERE id = p_order_id
       FOR UPDATE;

    IF NOT FOUND OR v_order.buyer_id IS DISTINCT FROM auth.uid() THEN
        RAISE EXCEPTION 'Pedido não encontrado.';
    END IF;

    -- Serializa itens deste pedido em ordem estável antes de validar status
    -- ou devolver estoque.
    PERFORM oi.id
      FROM public.order_items AS oi
     WHERE oi.order_id = p_order_id
     ORDER BY oi.id
       FOR UPDATE OF oi;

    IF EXISTS (
        SELECT 1
          FROM public.order_items
         WHERE order_id = p_order_id
           AND status NOT IN ('pending', 'cancelled')
    ) THEN
        RAISE EXCEPTION 'Este pedido já foi confirmado pela artesã e não pode ser cancelado aqui. Fale com ela pelo WhatsApp.';
    END IF;

    -- Adquire os locks dos produtos em ordem determinística; a agregação
    -- também cobre linhas repetidas do mesmo produto, caso cheguem pela RPC.
    PERFORM p.id
      FROM public.products AS p
     WHERE p.id IN (
         SELECT DISTINCT oi.product_id
           FROM public.order_items AS oi
          WHERE oi.order_id = p_order_id
            AND oi.status = 'pending'
            AND NOT oi.made_to_order
            AND oi.product_id IS NOT NULL
     )
     ORDER BY p.id
       FOR UPDATE OF p;

    UPDATE public.products AS p
       SET stock = p.stock + stock_return.quantity
      FROM (
          SELECT oi.product_id, sum(oi.quantity)::integer AS quantity
            FROM public.order_items AS oi
           WHERE oi.order_id = p_order_id
             AND oi.status = 'pending'
             AND NOT oi.made_to_order
             AND oi.product_id IS NOT NULL
           GROUP BY oi.product_id
      ) AS stock_return
     WHERE p.id = stock_return.product_id;

    UPDATE public.order_items
       SET status = 'cancelled'
     WHERE order_id = p_order_id
       AND status = 'pending';

    PERFORM public.refresh_order_status(p_order_id);

    SELECT *
      INTO v_order
      FROM public.orders
     WHERE id = p_order_id;

    RETURN v_order;
END;
$$;

COMMIT;

-- CREATE OR REPLACE FUNCTION preserva owner e ACL da função existente.
-- Confirmar esses valores antes/depois da aplicação no ambiente de desenvolvimento.
