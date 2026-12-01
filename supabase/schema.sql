-- =============================================================================
-- Feito no Seridó — schema do banco de dados (Supabase / PostgreSQL)
--
-- Como aplicar: Supabase Dashboard > SQL Editor > New query > cole este arquivo
-- inteiro > Run. O script é idempotente: pode ser executado mais de uma vez.
--
-- Princípios:
--   * Row Level Security (RLS) ativo em todas as tabelas.
--   * O navegador nunca define preço, total ou estoque: pedidos são criados pela
--     função place_order(), que lê os preços do banco e baixa o estoque.
--   * Mudanças de status de pedido passam por funções que validam a transição.
-- =============================================================================

create extension if not exists unaccent with schema extensions;

-- -----------------------------------------------------------------------------
-- Funções utilitárias
-- -----------------------------------------------------------------------------

create or replace function public.slugify(value text)
returns text
language sql
stable
set search_path = ''
as $$
    select trim(both '-' from regexp_replace(
        lower(extensions.unaccent(coalesce(value, ''))),
        '[^a-z0-9]+', '-', 'g'
    ));
$$;

create or replace function public.touch_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

-- -----------------------------------------------------------------------------
-- Perfis (1:1 com auth.users)
-- -----------------------------------------------------------------------------

create table if not exists public.profiles (
    id          uuid primary key references auth.users (id) on delete cascade,
    role        text not null default 'buyer' check (role in ('buyer', 'artisan', 'admin')),
    full_name   text not null default '',
    phone       text not null default '',
    store_name  text,
    slug        text unique,
    bio         text not null default '',
    city        text,
    craft       text,
    avatar_url  text,
    created_at  timestamptz not null default now(),
    updated_at  timestamptz not null default now()
);

create index if not exists profiles_role_idx on public.profiles (role);

drop trigger if exists profiles_touch on public.profiles;
create trigger profiles_touch before update on public.profiles
    for each row execute function public.touch_updated_at();

-- Funções de papel (security definer evita recursão nas políticas de RLS)
create or replace function public.is_artisan()
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
    select exists (
        select 1 from public.profiles
        where id = (select auth.uid()) and role in ('artisan', 'admin')
    );
$$;

create or replace function public.is_admin()
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
    select exists (
        select 1 from public.profiles
        where id = (select auth.uid()) and role = 'admin'
    );
$$;

-- Cria o perfil automaticamente quando alguém se cadastra
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_meta  jsonb := coalesce(new.raw_user_meta_data, '{}'::jsonb);
    v_role  text := case when v_meta ->> 'role' = 'artisan' then 'artisan' else 'buyer' end;
    v_name  text := left(trim(coalesce(v_meta ->> 'full_name', '')), 120);
    v_store text := nullif(left(trim(coalesce(v_meta ->> 'store_name', '')), 120), '');
begin
    insert into public.profiles (id, role, full_name, phone, store_name, slug, city, craft)
    values (
        new.id,
        v_role,
        v_name,
        left(coalesce(v_meta ->> 'phone', ''), 30),
        case when v_role = 'artisan' then coalesce(v_store, nullif(v_name, '')) end,
        case when v_role = 'artisan'
            then nullif(public.slugify(coalesce(v_store, v_name)), '') || '-' || substr(new.id::text, 1, 6)
        end,
        nullif(left(coalesce(v_meta ->> 'city', ''), 80), ''),
        nullif(left(coalesce(v_meta ->> 'craft', ''), 80), '')
    )
    on conflict (id) do nothing;
    return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
    after insert on auth.users
    for each row execute function public.handle_new_user();

-- Comprador(a) que decide vender passa a ser artesã(o)
create or replace function public.become_artisan(p_store_name text, p_city text, p_craft text)
returns public.profiles
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_uid     uuid := auth.uid();
    v_store   text := left(trim(coalesce(p_store_name, '')), 120);
    v_profile public.profiles;
begin
    if v_uid is null then
        raise exception 'Faça login para continuar.';
    end if;
    if char_length(v_store) < 2 then
        raise exception 'Informe o nome da sua loja.';
    end if;

    update public.profiles
       set role       = case when role = 'admin' then 'admin' else 'artisan' end,
           store_name = v_store,
           slug       = coalesce(slug, nullif(public.slugify(v_store), '') || '-' || substr(v_uid::text, 1, 6)),
           city       = nullif(left(trim(coalesce(p_city, '')), 80), ''),
           craft      = nullif(left(trim(coalesce(p_craft, '')), 80), '')
     where id = v_uid
    returning * into v_profile;

    return v_profile;
end;
$$;

alter table public.profiles enable row level security;

drop policy if exists "Users can read their own profile" on public.profiles;
drop policy if exists "Profiles are readable" on public.profiles;
create policy "Profiles are readable"
    on public.profiles for select
    to anon, authenticated
    using (role = 'artisan' or id = (select auth.uid()) or (select public.is_admin()));

drop policy if exists "Users update their own profile" on public.profiles;
create policy "Users update their own profile"
    on public.profiles for update
    to authenticated
    using (id = (select auth.uid()))
    with check (id = (select auth.uid()));

revoke all on public.profiles from anon, authenticated;
grant select on public.profiles to anon, authenticated;
-- "role" e "slug" ficam de fora: ninguém se promove a admin pela API
grant update (full_name, phone, store_name, bio, city, craft, avatar_url) on public.profiles to authenticated;

-- -----------------------------------------------------------------------------
-- Categorias
-- -----------------------------------------------------------------------------

create table if not exists public.categories (
    id          bigint generated always as identity primary key,
    slug        text not null unique,
    name        text not null,
    description text not null default '',
    sort_order  smallint not null default 0
);

alter table public.categories enable row level security;

drop policy if exists "Categories are public" on public.categories;
create policy "Categories are public"
    on public.categories for select
    to anon, authenticated
    using (true);

drop policy if exists "Admins manage categories" on public.categories;
create policy "Admins manage categories"
    on public.categories for all
    to authenticated
    using ((select public.is_admin()))
    with check ((select public.is_admin()));

revoke all on public.categories from anon, authenticated;
grant select on public.categories to anon, authenticated;
grant insert, update, delete on public.categories to authenticated;

insert into public.categories (slug, name, description, sort_order) values
    ('ceramica',          'Cerâmica',            'Peças de barro moldadas à mão: potes, moringas, panelas e decoração.', 1),
    ('rendas-bordados',   'Rendas e Bordados',   'Renda renascença, labirinto, bordados e crochê.', 2),
    ('tecelagem',         'Tecelagem',           'Redes, mantas, tapetes e peças feitas no tear.', 3),
    ('couro',             'Couro',               'Bolsas, sandálias, cintos e acessórios em couro.', 4),
    ('madeira',           'Madeira',             'Utensílios, esculturas e objetos entalhados.', 5),
    ('doces-sabores',     'Doces e Sabores',     'Doces, queijos, bolos e delícias do sertão.', 6),
    ('acessorios',        'Acessórios',          'Bijuterias, bolsas e acessórios artesanais.', 7),
    ('decoracao',         'Decoração',           'Objetos para casa feitos com materiais da região.', 8)
on conflict (slug) do nothing;

-- -----------------------------------------------------------------------------
-- Produtos
-- -----------------------------------------------------------------------------

create table if not exists public.products (
    id              uuid primary key default gen_random_uuid(),
    artisan_id      uuid not null references public.profiles (id) on delete cascade,
    category_id     bigint references public.categories (id) on delete set null,
    slug            text not null unique,
    name            text not null check (char_length(name) between 2 and 120),
    description     text not null default '' check (char_length(description) <= 5000),
    price           numeric(10, 2) not null check (price > 0 and price < 100000),
    stock           integer not null default 0 check (stock >= 0),
    made_to_order   boolean not null default false,
    production_days smallint check (production_days between 1 and 120),
    images          text[] not null default '{}' check (cardinality(images) <= 6),
    weight_g        integer check (weight_g > 0),
    length_cm       numeric(6, 1) check (length_cm > 0),
    width_cm        numeric(6, 1) check (width_cm > 0),
    height_cm       numeric(6, 1) check (height_cm > 0),
    status          text not null default 'published' check (status in ('draft', 'published', 'archived')),
    featured        boolean not null default false,
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now()
);

create index if not exists products_listing_idx on public.products (status, created_at desc);
create index if not exists products_artisan_idx on public.products (artisan_id);
create index if not exists products_category_idx on public.products (category_id);

drop trigger if exists products_touch on public.products;
create trigger products_touch before update on public.products
    for each row execute function public.touch_updated_at();

alter table public.products enable row level security;

drop policy if exists "Published products are public" on public.products;
create policy "Published products are public"
    on public.products for select
    to anon, authenticated
    using (status = 'published');

drop policy if exists "Artisans read their products" on public.products;
create policy "Artisans read their products"
    on public.products for select
    to authenticated
    using (artisan_id = (select auth.uid()));

drop policy if exists "Artisans manage their products" on public.products;
drop policy if exists "Artisans create products" on public.products;
create policy "Artisans create products"
    on public.products for insert
    to authenticated
    with check (artisan_id = (select auth.uid()) and (select public.is_artisan()));

drop policy if exists "Artisans update their products" on public.products;
create policy "Artisans update their products"
    on public.products for update
    to authenticated
    using (artisan_id = (select auth.uid()) or (select public.is_admin()))
    with check (artisan_id = (select auth.uid()) or (select public.is_admin()));

drop policy if exists "Artisans delete their products" on public.products;
create policy "Artisans delete their products"
    on public.products for delete
    to authenticated
    using (artisan_id = (select auth.uid()) or (select public.is_admin()));

revoke all on public.products from anon, authenticated;
grant select on public.products to anon, authenticated;
-- "featured" (vitrine da página inicial) só pode ser alterado por admin via SQL
grant insert (artisan_id, category_id, slug, name, description, price, stock, made_to_order,
              production_days, images, weight_g, length_cm, width_cm, height_cm, status)
    on public.products to authenticated;
grant update (category_id, name, description, price, stock, made_to_order, production_days,
              images, weight_g, length_cm, width_cm, height_cm, status)
    on public.products to authenticated;
grant delete on public.products to authenticated;

-- -----------------------------------------------------------------------------
-- Favoritos
-- -----------------------------------------------------------------------------

create table if not exists public.favorites (
    user_id    uuid not null default auth.uid() references auth.users (id) on delete cascade,
    product_id uuid not null references public.products (id) on delete cascade,
    created_at timestamptz not null default now(),
    primary key (user_id, product_id)
);

alter table public.favorites enable row level security;

drop policy if exists "Users manage their favorites" on public.favorites;
create policy "Users manage their favorites"
    on public.favorites for all
    to authenticated
    using (user_id = (select auth.uid()))
    with check (user_id = (select auth.uid()));

revoke all on public.favorites from anon, authenticated;
grant select, insert, delete on public.favorites to authenticated;

-- -----------------------------------------------------------------------------
-- Pedidos
-- -----------------------------------------------------------------------------

create table if not exists public.orders (
    id                 uuid primary key default gen_random_uuid(),
    code               text not null unique
                           default upper(substr(replace(gen_random_uuid()::text, '-', ''), 1, 8)),
    buyer_id           uuid references auth.users (id) on delete set null,
    status             text not null default 'pending'
                           check (status in ('pending', 'confirmed', 'shipped', 'delivered', 'cancelled')),
    customer_name      text not null,
    customer_phone     text not null,
    customer_email     text not null default '',
    delivery_method    text not null default 'pickup' check (delivery_method in ('pickup', 'delivery')),
    address_zip        text,
    address_street     text,
    address_number     text,
    address_complement text,
    address_district   text,
    address_city       text,
    address_state      text,
    payment_method     text not null default 'pix' check (payment_method in ('pix', 'cash', 'card')),
    notes              text not null default '',
    subtotal           numeric(10, 2) not null default 0,
    shipping_fee       numeric(10, 2) not null default 0,
    total              numeric(10, 2) not null default 0,
    created_at         timestamptz not null default now(),
    updated_at         timestamptz not null default now()
);

create index if not exists orders_buyer_idx on public.orders (buyer_id, created_at desc);

drop trigger if exists orders_touch on public.orders;
create trigger orders_touch before update on public.orders
    for each row execute function public.touch_updated_at();

create table if not exists public.order_items (
    id            bigint generated always as identity primary key,
    order_id      uuid not null references public.orders (id) on delete cascade,
    product_id    uuid references public.products (id) on delete set null,
    artisan_id    uuid references public.profiles (id) on delete set null,
    product_name  text not null,
    product_slug  text,
    product_image text,
    unit_price    numeric(10, 2) not null check (unit_price >= 0),
    quantity      integer not null check (quantity between 1 and 99),
    line_total    numeric(10, 2) generated always as (unit_price * quantity) stored,
    made_to_order boolean not null default false,
    status        text not null default 'pending'
                      check (status in ('pending', 'confirmed', 'shipped', 'delivered', 'cancelled')),
    created_at    timestamptz not null default now(),
    updated_at    timestamptz not null default now()
);

create index if not exists order_items_order_idx on public.order_items (order_id);
create index if not exists order_items_artisan_idx on public.order_items (artisan_id, created_at desc);

drop trigger if exists order_items_touch on public.order_items;
create trigger order_items_touch before update on public.order_items
    for each row execute function public.touch_updated_at();

-- Helpers de RLS (security definer evita recursão entre orders <-> order_items)
create or replace function public.is_order_buyer(p_order_id uuid)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
    select exists (select 1 from public.orders where id = p_order_id and buyer_id = (select auth.uid()));
$$;

create or replace function public.is_order_artisan(p_order_id uuid)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
    select exists (
        select 1 from public.order_items
        where order_id = p_order_id and artisan_id = (select auth.uid())
    );
$$;

alter table public.orders enable row level security;
alter table public.order_items enable row level security;

drop policy if exists "Buyers and artisans read orders" on public.orders;
create policy "Buyers and artisans read orders"
    on public.orders for select
    to authenticated
    using (
        buyer_id = (select auth.uid())
        or public.is_order_artisan(id)
        or (select public.is_admin())
    );

drop policy if exists "Buyers and artisans read order items" on public.order_items;
create policy "Buyers and artisans read order items"
    on public.order_items for select
    to authenticated
    using (
        artisan_id = (select auth.uid())
        or public.is_order_buyer(order_id)
        or (select public.is_admin())
    );

-- Escrita somente pelas funções abaixo
revoke all on public.orders from anon, authenticated;
revoke all on public.order_items from anon, authenticated;
grant select on public.orders to authenticated;
grant select on public.order_items to authenticated;

-- Recalcula o status geral do pedido a partir dos itens
create or replace function public.refresh_order_status(p_order_id uuid)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_total     int;
    v_cancelled int;
    v_delivered int;
    v_shipped   int;
    v_confirmed int;
    v_status    text;
begin
    select count(*),
           count(*) filter (where status = 'cancelled'),
           count(*) filter (where status = 'delivered'),
           count(*) filter (where status = 'shipped'),
           count(*) filter (where status = 'confirmed')
      into v_total, v_cancelled, v_delivered, v_shipped, v_confirmed
      from public.order_items
     where order_id = p_order_id;

    v_status := case
        when v_total = 0 or v_cancelled = v_total then 'cancelled'
        when v_delivered + v_cancelled = v_total then 'delivered'
        when v_shipped + v_delivered + v_cancelled = v_total then 'shipped'
        when v_confirmed + v_shipped + v_delivered > 0 then 'confirmed'
        else 'pending'
    end;

    update public.orders set status = v_status where id = p_order_id and status <> v_status;
end;
$$;

-- Cria um pedido a partir do carrinho. Preços e estoque vêm do banco.
--   p_items:    [{"product_id": "<uuid>", "quantity": 2}, ...]
--   p_customer: {"name", "phone", "email", "delivery_method", "payment_method", "notes",
--                "zip", "street", "number", "complement", "district", "city", "state"}
create or replace function public.place_order(p_items jsonb, p_customer jsonb)
returns public.orders
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_uid      uuid := auth.uid();
    v_order    public.orders;
    v_item     jsonb;
    v_product  public.products;
    v_qty      int;
    v_subtotal numeric(10, 2) := 0;
    v_delivery text := coalesce(nullif(p_customer ->> 'delivery_method', ''), 'pickup');
    v_payment  text := coalesce(nullif(p_customer ->> 'payment_method', ''), 'pix');
    v_name     text := left(trim(coalesce(p_customer ->> 'name', '')), 120);
    v_phone    text := left(trim(coalesce(p_customer ->> 'phone', '')), 30);
begin
    if v_uid is null then
        raise exception 'Faça login para finalizar o pedido.';
    end if;
    if p_items is null or jsonb_typeof(p_items) <> 'array' or jsonb_array_length(p_items) = 0 then
        raise exception 'Seu carrinho está vazio.';
    end if;
    if jsonb_array_length(p_items) > 50 then
        raise exception 'O carrinho tem itens demais para um único pedido.';
    end if;
    if char_length(v_name) < 3 then
        raise exception 'Informe seu nome completo.';
    end if;
    if char_length(regexp_replace(v_phone, '\D', '', 'g')) < 10 then
        raise exception 'Informe um telefone com DDD.';
    end if;
    if v_delivery not in ('pickup', 'delivery') then
        raise exception 'Forma de entrega inválida.';
    end if;
    if v_payment not in ('pix', 'cash', 'card') then
        raise exception 'Forma de pagamento inválida.';
    end if;
    if v_delivery = 'delivery' and (
        coalesce(trim(p_customer ->> 'street'), '') = '' or
        coalesce(trim(p_customer ->> 'number'), '') = '' or
        coalesce(trim(p_customer ->> 'district'), '') = '' or
        coalesce(trim(p_customer ->> 'city'), '') = '' or
        coalesce(trim(p_customer ->> 'state'), '') = ''
    ) then
        raise exception 'Preencha o endereço completo para entrega.';
    end if;

    insert into public.orders (
        buyer_id, customer_name, customer_phone, customer_email, delivery_method, payment_method, notes,
        address_zip, address_street, address_number, address_complement, address_district, address_city, address_state
    ) values (
        v_uid, v_name, v_phone,
        left(coalesce(p_customer ->> 'email', ''), 200),
        v_delivery, v_payment,
        left(coalesce(p_customer ->> 'notes', ''), 1000),
        case when v_delivery = 'delivery' then left(p_customer ->> 'zip', 12) end,
        case when v_delivery = 'delivery' then left(p_customer ->> 'street', 160) end,
        case when v_delivery = 'delivery' then left(p_customer ->> 'number', 20) end,
        case when v_delivery = 'delivery' then left(p_customer ->> 'complement', 80) end,
        case when v_delivery = 'delivery' then left(p_customer ->> 'district', 80) end,
        case when v_delivery = 'delivery' then left(p_customer ->> 'city', 80) end,
        case when v_delivery = 'delivery' then upper(left(p_customer ->> 'state', 2)) end
    )
    returning * into v_order;

    for v_item in select * from jsonb_array_elements(p_items) loop
        begin
            v_qty := (v_item ->> 'quantity')::int;
        exception when others then
            raise exception 'Quantidade inválida no carrinho.';
        end;
        if v_qty is null or v_qty < 1 or v_qty > 99 then
            raise exception 'Quantidade inválida no carrinho.';
        end if;

        select * into v_product
          from public.products
         where id = (v_item ->> 'product_id')::uuid and status = 'published'
           for update;

        if not found then
            raise exception 'Um dos produtos do carrinho não está mais disponível.';
        end if;
        if v_product.artisan_id = v_uid then
            raise exception 'Você não pode comprar o próprio produto "%".', v_product.name;
        end if;
        if not v_product.made_to_order then
            if v_product.stock < v_qty then
                raise exception 'Estoque insuficiente para "%". Disponível: %.', v_product.name, v_product.stock;
            end if;
            update public.products set stock = stock - v_qty where id = v_product.id;
        end if;

        insert into public.order_items (
            order_id, product_id, artisan_id, product_name, product_slug, product_image,
            unit_price, quantity, made_to_order
        ) values (
            v_order.id, v_product.id, v_product.artisan_id, v_product.name, v_product.slug,
            v_product.images[1], v_product.price, v_qty, v_product.made_to_order
        );

        v_subtotal := v_subtotal + v_product.price * v_qty;
    end loop;

    update public.orders
       set subtotal = v_subtotal,
           total    = v_subtotal + shipping_fee
     where id = v_order.id
    returning * into v_order;

    return v_order;
end;
$$;

-- Artesã(o) avança o status de um item que vendeu
create or replace function public.set_order_item_status(p_item_id bigint, p_status text)
returns public.order_items
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_item public.order_items;
begin
    select * into v_item from public.order_items where id = p_item_id for update;

    if not found or (v_item.artisan_id is distinct from auth.uid() and not public.is_admin()) then
        raise exception 'Item de pedido não encontrado.';
    end if;

    if not (
        (v_item.status = 'pending'   and p_status in ('confirmed', 'cancelled')) or
        (v_item.status = 'confirmed' and p_status in ('shipped', 'delivered', 'cancelled')) or
        (v_item.status = 'shipped'   and p_status = 'delivered')
    ) then
        raise exception 'Não é possível mudar este item de "%" para "%".', v_item.status, p_status;
    end if;

    if p_status = 'cancelled' and not v_item.made_to_order and v_item.product_id is not null then
        update public.products set stock = stock + v_item.quantity where id = v_item.product_id;
    end if;

    update public.order_items set status = p_status where id = p_item_id returning * into v_item;
    perform public.refresh_order_status(v_item.order_id);
    return v_item;
end;
$$;

-- Comprador(a) cancela um pedido que ainda não foi confirmado
create or replace function public.cancel_order(p_order_id uuid)
returns public.orders
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_order public.orders;
begin
    select * into v_order from public.orders where id = p_order_id for update;

    if not found or v_order.buyer_id is distinct from auth.uid() then
        raise exception 'Pedido não encontrado.';
    end if;
    if exists (
        select 1 from public.order_items
        where order_id = p_order_id and status not in ('pending', 'cancelled')
    ) then
        raise exception 'Este pedido já foi confirmado pela artesã e não pode ser cancelado aqui. Fale com ela pelo WhatsApp.';
    end if;

    update public.products p
       set stock = p.stock + oi.quantity
      from public.order_items oi
     where oi.order_id = p_order_id
       and oi.product_id = p.id
       and oi.status = 'pending'
       and not oi.made_to_order;

    update public.order_items set status = 'cancelled' where order_id = p_order_id;
    perform public.refresh_order_status(p_order_id);

    select * into v_order from public.orders where id = p_order_id;
    return v_order;
end;
$$;

-- -----------------------------------------------------------------------------
-- Avaliações
-- -----------------------------------------------------------------------------

create table if not exists public.reviews (
    id                uuid primary key default gen_random_uuid(),
    product_id        uuid not null references public.products (id) on delete cascade,
    user_id           uuid not null default auth.uid() references auth.users (id) on delete cascade,
    author_name       text not null default '',
    rating            smallint not null check (rating between 1 and 5),
    comment           text not null check (char_length(trim(comment)) between 3 and 1000),
    verified_purchase boolean not null default false,
    created_at        timestamptz not null default now(),
    unique (product_id, user_id)
);

create index if not exists reviews_product_idx on public.reviews (product_id, created_at desc);

create or replace function public.prepare_review()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    if exists (select 1 from public.products where id = new.product_id and artisan_id = new.user_id) then
        raise exception 'Você não pode avaliar o próprio produto.';
    end if;

    select coalesce(nullif(split_part(full_name, ' ', 1), ''), 'Cliente')
      into new.author_name
      from public.profiles where id = new.user_id;

    new.author_name := coalesce(new.author_name, 'Cliente');
    new.verified_purchase := exists (
        select 1
          from public.order_items oi
          join public.orders o on o.id = oi.order_id
         where o.buyer_id = new.user_id
           and oi.product_id = new.product_id
           and oi.status <> 'cancelled'
    );
    return new;
end;
$$;

drop trigger if exists reviews_prepare on public.reviews;
create trigger reviews_prepare before insert on public.reviews
    for each row execute function public.prepare_review();

alter table public.reviews enable row level security;

drop policy if exists "Reviews are public" on public.reviews;
create policy "Reviews are public"
    on public.reviews for select
    to anon, authenticated
    using (true);

drop policy if exists "Users write their reviews" on public.reviews;
create policy "Users write their reviews"
    on public.reviews for insert
    to authenticated
    with check (user_id = (select auth.uid()));

drop policy if exists "Users delete their reviews" on public.reviews;
create policy "Users delete their reviews"
    on public.reviews for delete
    to authenticated
    using (user_id = (select auth.uid()));

revoke all on public.reviews from anon, authenticated;
grant select on public.reviews to anon, authenticated;
grant insert (product_id, rating, comment) on public.reviews to authenticated;
grant delete on public.reviews to authenticated;

-- Média e total de avaliações por produto
create or replace view public.product_ratings
with (security_invoker = true)
as
    select product_id,
           round(avg(rating)::numeric, 1) as average,
           count(*)::int                  as total
      from public.reviews
     group by product_id;

grant select on public.product_ratings to anon, authenticated;

-- -----------------------------------------------------------------------------
-- Permissões das funções (por padrão o Postgres libera EXECUTE para todos)
-- -----------------------------------------------------------------------------

revoke execute on function public.handle_new_user()                  from public, anon, authenticated;
revoke execute on function public.prepare_review()                   from public, anon, authenticated;
revoke execute on function public.refresh_order_status(uuid)         from public, anon, authenticated;
revoke execute on function public.become_artisan(text, text, text)   from public, anon;
revoke execute on function public.place_order(jsonb, jsonb)          from public, anon;
revoke execute on function public.set_order_item_status(bigint, text) from public, anon;
revoke execute on function public.cancel_order(uuid)                 from public, anon;

grant execute on function public.become_artisan(text, text, text)    to authenticated;
grant execute on function public.place_order(jsonb, jsonb)           to authenticated;
grant execute on function public.set_order_item_status(bigint, text) to authenticated;
grant execute on function public.cancel_order(uuid)                  to authenticated;
grant execute on function public.is_artisan()                        to anon, authenticated;
grant execute on function public.is_admin()                          to anon, authenticated;
grant execute on function public.is_order_buyer(uuid)                to authenticated;
grant execute on function public.is_order_artisan(uuid)              to authenticated;

-- -----------------------------------------------------------------------------
-- Armazenamento de imagens (Supabase Storage)
-- Cada pessoa só envia/apaga arquivos dentro da própria pasta: <user_id>/arquivo
-- -----------------------------------------------------------------------------

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('product-images', 'product-images', true, 5242880, array['image/jpeg', 'image/png', 'image/webp'])
on conflict (id) do update
    set public             = excluded.public,
        file_size_limit    = excluded.file_size_limit,
        allowed_mime_types = excluded.allowed_mime_types;

drop policy if exists "Product images are public" on storage.objects;
create policy "Product images are public"
    on storage.objects for select
    to anon, authenticated
    using (bucket_id = 'product-images');

drop policy if exists "Users upload to their folder" on storage.objects;
create policy "Users upload to their folder"
    on storage.objects for insert
    to authenticated
    with check (bucket_id = 'product-images' and (storage.foldername(name))[1] = (select auth.uid())::text);

drop policy if exists "Users update their files" on storage.objects;
create policy "Users update their files"
    on storage.objects for update
    to authenticated
    using (bucket_id = 'product-images' and (storage.foldername(name))[1] = (select auth.uid())::text);

drop policy if exists "Users delete their files" on storage.objects;
create policy "Users delete their files"
    on storage.objects for delete
    to authenticated
    using (bucket_id = 'product-images' and (storage.foldername(name))[1] = (select auth.uid())::text);

-- -----------------------------------------------------------------------------
-- Papel service_role (chave secreta, usada só por scripts administrativos).
-- Projetos Supabase recentes não concedem acesso automático a tabelas novas.
-- -----------------------------------------------------------------------------

grant usage on schema public to service_role;
grant all on all tables in schema public to service_role;
grant all on all sequences in schema public to service_role;
grant execute on all functions in schema public to service_role;

-- Remove a tabela da versão anterior do projeto, que nunca chegou a ser usada
drop table if exists public.product_reviews;

-- Atualiza o cache de schema da API
notify pgrst, 'reload schema';
