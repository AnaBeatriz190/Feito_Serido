"""
Cadastra os primeiros produtores reais e seus produtos na vitrine.

Uso (na raiz do projeto):
    python scripts/cadastrar_produtores.py

- Usa a SUPABASE_SECRET_KEY do ambiente selecionado só para criar as contas das lojas; os produtos
  são cadastrados entrando como cada loja (mesmas regras de segurança do painel).
- Em Production, exige --allow-production-writes.
- Idempotente: lojas e produtos já existentes (mesmo e-mail / mesmo nome) são mantidos.
- As lojas são criadas com e-mails internos (@lojas.feitonoserido.local), sem senha conhecida.
  Para entregar a loja ao produtor: Supabase > Authentication > Users > editar o e-mail
  para o e-mail real dele; depois ele usa "Esqueci minha senha" no site para criar a senha.
- Fotos ficam em scripts/fotos/.
"""

from __future__ import annotations

import argparse
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from supabase import ClientOptions, create_client  # noqa: E402

from config import (  # noqa: E402
    Config,
    EnvironmentConfig,
    EnvironmentConfigurationError,
    load_admin_environment_config,
    require_production_write_authorization,
    validate_supabase_project_identity,
)
from core.helpers import unique_slug  # noqa: E402

PHOTOS = ROOT / "scripts" / "fotos"
DOMAIN = "lojas.feitonoserido.local"
DEFAULT_STOCK = 10  # ajuste no painel da loja conforme a disponibilidade real

PRODUCERS = [
    {
        "email": f"sitio-coque@{DOMAIN}",
        "full_name": "Pedro Reginaldo",
        "store_name": "Sítio Coque",
        "city": "Picuí",
        "craft": "Queijos e laticínios de cabra",
        "phone": "",
        "bio": "Sítio Coque · Bem Viver. Queijos e iogurte feitos com leite de cabra no sertão de Picuí – PB.",
        "products": [
            {
                "name": "Queijo de cabra tipo boursin em azeite (bolinhas) – 206 g",
                "price": "28.00",
                "weight_g": 206,
                "photo": "sitio-coque-boursin-azeite.jpg",
                "description": (
                    "Queijo de cabra tipo boursin em versão bolinhas, imersas em azeite de oliva.\n"
                    "Pote de vidro com 206 g.\n\n"
                    "Produzido no Sítio Coque, em Picuí – PB."
                ),
            },
            {
                "name": "Iogurte natural de leite de cabra – 300 ml",
                "price": "12.00",
                "weight_g": None,
                "photo": "sitio-coque-iogurte-cabra.jpg",
                "description": (
                    "Iogurte natural feito com leite de cabra, sem adoçante.\n"
                    "Garrafa de 300 ml.\n\n"
                    "Produzido no Sítio Coque, em Picuí – PB."
                ),
            },
            {
                "name": "Queijo de cabra natural tradicional – aprox. 300 g",
                "price": "28.00",
                "weight_g": 300,
                "photo": "sitio-coque-queijo-cabra.jpg",
                "description": (
                    "Queijo de cabra natural, receita tradicional.\n"
                    "Ingredientes: leite de cabra, coagulante, cloreto de cálcio e sal.\n"
                    "Cada peça pesa aproximadamente 300 g.\n\n"
                    "Produzido no Sítio Coque, em Picuí – PB."
                ),
            },
        ],
    },
    {
        "email": f"delicias-da-quixaba@{DOMAIN}",
        "full_name": "Associação de Mulheres Delícias da Quixaba",
        "store_name": "Delícias da Quixaba",
        "city": "Picuí",
        "craft": "Geleias artesanais",
        "phone": "",
        "bio": "Produtos artesanais da Associação de Mulheres Delícias da Quixaba, em Picuí – PB.",
        "products": [
            {
                "name": "Geleia de abacaxi com pimenta",
                "price": "25.00",
                "weight_g": None,
                "photo": "quixaba-geleia-abacaxi-pimenta.jpg",
                "description": (
                    "Geleia de abacaxi com pimenta, produzida pela Associação de Mulheres "
                    "Delícias da Quixaba, em Picuí – PB."
                ),
            },
        ],
    },
    {
        "email": f"irandi-alimentos@{DOMAIN}",
        "full_name": "Irandi Alimentos",
        "store_name": "Irandi Alimentos",
        "city": "Alagoa Grande",
        "craft": "Frios artesanais",
        "phone": "",
        "bio": "Produtos artesanais para sua tábua de frios, produzidos em Alagoa Grande – PB.",
        "products": [
            {
                "name": "Salame artesanal – aprox. 150 g",
                "price": "16.00",
                "weight_g": 150,
                "photo": "irandi-salame.jpg",
                "description": (
                    "Salame artesanal, aproximadamente 150 g.\n\nProduzido por Irandi Alimentos, de Alagoa Grande – PB."
                ),
            },
            {
                "name": "Queijo artesanal Bêbado maturado no vinho – aprox. 150 g",
                "price": "16.00",
                "weight_g": 150,
                "photo": "irandi-queijo-bebado.jpg",
                "description": (
                    "Queijo artesanal Bêbado, maturado no vinho. Base de mussarela, feito com leite de vaca.\n"
                    "Aproximadamente 150 g.\n\n"
                    "Produzido por Irandi Alimentos, de Alagoa Grande – PB."
                ),
            },
        ],
    },
]


def admin_client(
    settings: EnvironmentConfig,
    *,
    allow_production_writes: bool = False,
):
    require_production_write_authorization(
        settings["APP_ENV"],
        authorized=allow_production_writes,
    )
    validate_supabase_project_identity(
        settings["APP_ENV"],
        settings["SUPABASE_URL"],
        expected_project_ref=settings.get("SUPABASE_PROJECT_REF"),
    )
    if not settings["SUPABASE_URL"] or not settings["SUPABASE_SECRET_KEY"]:
        sys.exit("Defina as credenciais Supabase do ambiente selecionado.")
    return create_client(
        settings["SUPABASE_URL"],
        settings["SUPABASE_SECRET_KEY"],
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )


def store_client(settings: EnvironmentConfig, email: str, password: str):
    """Entra como a própria loja: os cadastros passam pelas mesmas regras (RLS) do painel."""
    validate_supabase_project_identity(
        settings["APP_ENV"],
        settings["SUPABASE_URL"],
        expected_project_ref=settings.get("SUPABASE_PROJECT_REF"),
    )
    sb = create_client(
        settings["SUPABASE_URL"],
        settings["SUPABASE_PUBLISHABLE_KEY"],
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )
    sb.auth.sign_in_with_password({"email": email, "password": password})
    return sb


def find_user(admin, email: str):
    page = 1
    while True:
        batch = admin.auth.admin.list_users(page=page, per_page=200)
        for user in batch:
            if (user.email or "").lower() == email:
                return user
        if len(batch) < 200:
            return None
        page += 1


def upload_photo(sb, user_id: str, filename: str) -> str:
    data = (PHOTOS / filename).read_bytes()
    path = f"{user_id}/{filename}"
    bucket = sb.storage.from_(Config.STORAGE_BUCKET)
    bucket.upload(path, data, {"content-type": "image/jpeg", "cache-control": "31536000", "upsert": "true"})
    return bucket.get_public_url(path).rstrip("?")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--allow-production-writes",
        action="store_true",
        help="autoriza explicitamente escritas administrativas em Production",
    )
    args = parser.parse_args()
    try:
        settings = load_admin_environment_config()
        admin = admin_client(settings, allow_production_writes=args.allow_production_writes)
    except (EnvironmentConfigurationError, PermissionError) as error:
        parser.error(str(error))

    for producer in PRODUCERS:
        # Senha temporária aleatória, usada só por este script. A loja ainda usa e-mail
        # interno (não foi entregue ao produtor), então redefini-la não afeta ninguém.
        password = secrets.token_urlsafe(24)
        user = find_user(admin, producer["email"])
        if user:
            admin.auth.admin.update_user_by_id(user.id, {"password": password})
            print(f"Loja já existe: {producer['store_name']}")
        else:
            user = admin.auth.admin.create_user(
                {
                    "email": producer["email"],
                    "password": password,
                    "email_confirm": True,
                    "user_metadata": {
                        "full_name": producer["full_name"],
                        "phone": producer["phone"],
                        "role": "artisan",
                        "store_name": producer["store_name"],
                        "city": producer["city"],
                        "craft": producer["craft"],
                    },
                }
            ).user
            print(f"Loja criada: {producer['store_name']}")

        sb = store_client(settings, producer["email"], password)
        sb.table("profiles").update({"bio": producer["bio"]}).eq("id", user.id).execute()
        category_id = sb.table("categories").select("id").eq("slug", "doces-sabores").single().execute().data["id"]
        existing = {row["name"] for row in sb.table("products").select("name").eq("artisan_id", user.id).execute().data}
        for product in producer["products"]:
            if product["name"] in existing:
                print(f"  = já cadastrado: {product['name']}")
                continue
            image_url = upload_photo(sb, user.id, product["photo"])
            sb.table("products").insert(
                {
                    "artisan_id": user.id,
                    "category_id": category_id,
                    "slug": unique_slug(product["name"]),
                    "name": product["name"],
                    "description": product["description"],
                    "price": product["price"],
                    "stock": DEFAULT_STOCK,
                    "made_to_order": False,
                    "weight_g": product["weight_g"],
                    "images": [image_url],
                    "status": "published",
                }
            ).execute()
            print(f"  + {product['name']} – R$ {product['price'].replace('.', ',')}")
        sb.auth.sign_out()

    print("\nPronto. Confira em http://127.0.0.1:5000/produtos")


if __name__ == "__main__":
    main()
