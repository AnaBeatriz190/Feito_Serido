"""
Políticas de RLS para visitantes anônimos (chave publishable), contra o banco de homologação.

Nenhum teste grava dados com sucesso: as tentativas de escrita DEVEM ser bloqueadas pelo RLS.
Mesmo que uma política esteja quebrada, a escrita usa um artisan_id inexistente, de modo que a
chave estrangeira também impede a criação de qualquer registro.
"""

import uuid

import pytest
from postgrest.exceptions import APIError

PERMISSION_DENIED = {"42501", "PGRST301"}


def test_categories_are_public(anon_client):
    rows = anon_client.table("categories").select("slug").execute().data
    assert rows, "categorias devem estar visíveis para visitantes"


def test_only_published_products_are_visible(anon_client):
    rows = anon_client.table("products").select("status").limit(200).execute().data
    assert all(row["status"] == "published" for row in rows)


@pytest.mark.parametrize("table", ["orders", "order_items", "favorites"])
def test_private_tables_are_hidden_from_anon(anon_client, table):
    try:
        rows = anon_client.table(table).select("*").limit(1).execute().data
    except APIError as error:
        assert error.code in PERMISSION_DENIED
    else:
        assert rows == []


def test_anon_cannot_create_products(anon_client):
    with pytest.raises(APIError) as error:
        anon_client.table("products").insert(
            {
                "artisan_id": str(uuid.uuid4()),
                "slug": f"rls-teste-{uuid.uuid4().hex[:8]}",
                "name": "Teste de RLS (não deve ser criado)",
                "price": "1.00",
            }
        ).execute()
    assert error.value.code in PERMISSION_DENIED


def test_anon_cannot_place_orders(anon_client):
    with pytest.raises(APIError):
        anon_client.rpc("place_order", {"p_items": [], "p_customer": {}}).execute()


def test_buyer_phone_is_not_exposed(anon_client):
    """Perfis de compradores não podem ser lidos por visitantes (só lojas são públicas)."""
    rows = anon_client.table("profiles").select("role").limit(200).execute().data
    assert all(row["role"] == "artisan" for row in rows)
