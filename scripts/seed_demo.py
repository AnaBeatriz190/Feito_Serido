"""
Cria lojas e produtos de demonstração no Supabase.

Uso (na raiz do projeto, depois de aplicar supabase/schema.sql):
    python scripts/seed_demo.py                 # cria os dados de demonstração
    python scripts/seed_demo.py --senha MinhaSenha123
    python scripts/seed_demo.py --remover       # apaga as contas de demonstração

Usa a SUPABASE_SECRET_KEY do ambiente selecionado (ignora o RLS).
Restrito a Staging; nunca executa com dados reais de Production.
As contas criadas usam e-mails @demo.feitonoserido.local e já vêm confirmadas.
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
    EnvironmentConfig,
    EnvironmentConfigurationError,
    load_admin_environment_config,
    validate_supabase_project_identity,
)
from core.helpers import unique_slug  # noqa: E402

DOMAIN = "demo.feitonoserido.local"

ARTISANS = [
    {
        "email": f"zefinha@{DOMAIN}",
        "full_name": "Josefa Medeiros",
        "store_name": "Ateliê Dona Zefinha",
        "city": "Picuí",
        "craft": "Renda renascença",
        "phone": "(83) 99999-0001",
        "bio": "Aprendi a renda renascença com minha mãe aos 12 anos. Hoje ensino as meninas da comunidade "
        "e cada peça leva de dias a semanas de trabalho, ponto por ponto.",
        "products": [
            (
                "rendas-bordados",
                "Toalha de mesa em renda renascença",
                380.00,
                2,
                False,
                None,
                "Toalha redonda de 1,20 m, feita à mão em linha de algodão branca. "
                "Peça para mesas de jantar e ocasiões especiais.",
            ),
            (
                "rendas-bordados",
                "Caminho de mesa renascença",
                165.00,
                4,
                False,
                None,
                "Caminho de mesa de 1,40 m × 35 cm com motivos florais tradicionais do Cariri e Seridó.",
            ),
            (
                "rendas-bordados",
                "Jogo americano (4 peças)",
                220.00,
                0,
                True,
                20,
                "Quatro lugares americanos em renda renascença. Feito sob encomenda: escolha a cor da linha.",
            ),
        ],
    },
    {
        "email": f"tiao@{DOMAIN}",
        "full_name": "Sebastião Dantas",
        "store_name": "Cerâmica Mestre Tião",
        "city": "Picuí",
        "craft": "Ceramista",
        "phone": "(83) 99999-0002",
        "bio": "Trabalho com o barro da região há mais de 30 anos. Minhas peças são moldadas no torno "
        "e queimadas em forno a lenha, do jeito que meu avô fazia.",
        "products": [
            (
                "ceramica",
                "Moringa de barro tradicional",
                75.00,
                8,
                False,
                None,
                "Moringa de 2 litros que mantém a água fresquinha. Barro natural, sem esmalte.",
            ),
            (
                "ceramica",
                "Panela de barro com tampa",
                120.00,
                5,
                False,
                None,
                "Panela de 3 litros para cozidos e feijão. Curada e pronta para uso.",
            ),
            (
                "decoracao",
                "Vaso decorativo pintado à mão",
                95.00,
                1,
                False,
                None,
                "Vaso de 35 cm com pintura em engobe inspirada nas cores do sertão.",
            ),
        ],
    },
    {
        "email": f"sabores@{DOMAIN}",
        "full_name": "Maria das Graças Silva",
        "store_name": "Sabores da Serra",
        "city": "Nova Floresta",
        "craft": "Doceira",
        "phone": "(83) 99999-0003",
        "bio": "Doces caseiros feitos com frutas da região e receitas de família. Tudo produzido em pequenas fornadas.",
        "products": [
            (
                "doces-sabores",
                "Doce de leite em barra (500 g)",
                22.00,
                30,
                False,
                None,
                "Doce de leite cremoso cortado em barra, embalado artesanalmente.",
            ),
            (
                "doces-sabores",
                "Cocada de forno (caixa com 12)",
                30.00,
                15,
                False,
                None,
                "Cocadas douradas, crocantes por fora e macias por dentro.",
            ),
            (
                "doces-sabores",
                "Bolo de rolo tradicional",
                45.00,
                0,
                True,
                3,
                "Bolo de rolo com goiabada, feito na hora do pedido. Aproximadamente 1 kg.",
            ),
        ],
    },
]


def service(settings: EnvironmentConfig):
    if settings["APP_ENV"] != "staging":
        raise PermissionError("seed_demo.py só pode ser executado com APP_ENV=staging.")
    validate_supabase_project_identity(
        settings["APP_ENV"],
        settings["SUPABASE_URL"],
        expected_project_ref=settings.get("SUPABASE_PROJECT_REF"),
    )
    if not settings["SUPABASE_URL"] or not settings["SUPABASE_SECRET_KEY"]:
        sys.exit("Defina as credenciais Supabase da configuração de Staging.")
    return create_client(
        settings["SUPABASE_URL"],
        settings["SUPABASE_SECRET_KEY"],
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )


def demo_users(client):
    users, page = [], 1
    while True:
        batch = client.auth.admin.list_users(page=page, per_page=200)
        users += [u for u in batch if (u.email or "").endswith("@" + DOMAIN)]
        if len(batch) < 200:
            return users
        page += 1


def remove(client):
    users = demo_users(client)
    for user in users:
        client.auth.admin.delete_user(user.id)
        print("removido:", user.email)
    print(f"{len(users)} conta(s) de demonstração removida(s).")


def seed(client, password: str):
    categories = {c["slug"]: c["id"] for c in client.table("categories").select("id, slug").execute().data}
    if not categories:
        sys.exit("Tabela de categorias vazia. Aplique supabase/schema.sql antes.")
    existing = {u.email for u in demo_users(client)}

    for artisan in ARTISANS:
        if artisan["email"] in existing:
            print("já existe:", artisan["email"])
            continue
        user = client.auth.admin.create_user(
            {
                "email": artisan["email"],
                "password": password,
                "email_confirm": True,
                "user_metadata": {
                    "full_name": artisan["full_name"],
                    "phone": artisan["phone"],
                    "role": "artisan",
                    "store_name": artisan["store_name"],
                    "city": artisan["city"],
                    "craft": artisan["craft"],
                },
            }
        ).user
        client.table("profiles").update({"bio": artisan["bio"]}).eq("id", user.id).execute()
        rows = [
            {
                "artisan_id": user.id,
                "category_id": categories[cat],
                "slug": unique_slug(name),
                "name": name,
                "description": description,
                "price": price,
                "stock": stock,
                "made_to_order": made_to_order,
                "production_days": days,
                "status": "published",
                "featured": index == 0,
            }
            for index, (cat, name, price, stock, made_to_order, days, description) in enumerate(artisan["products"])
        ]
        client.table("products").insert(rows).execute()
        print(f"criada: {artisan['store_name']} ({artisan['email']}) com {len(rows)} produtos")

    buyer_email = f"cliente@{DOMAIN}"
    if buyer_email not in existing:
        client.auth.admin.create_user(
            {
                "email": buyer_email,
                "password": password,
                "email_confirm": True,
                "user_metadata": {"full_name": "Cliente Demonstração", "phone": "(83) 99999-0100", "role": "buyer"},
            }
        )
        print("criada: compradora", buyer_email)

    print("\nPronto! Senha das contas de demonstração:", password)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--senha", help="senha das contas de demonstração (padrão: gerada aleatoriamente)")
    parser.add_argument("--remover", action="store_true", help="remove as contas de demonstração e seus produtos")
    args = parser.parse_args()
    try:
        settings = load_admin_environment_config()
        client = service(settings)
    except (EnvironmentConfigurationError, PermissionError) as error:
        parser.error(str(error))
    if args.remover:
        remove(client)
    else:
        seed(client, args.senha or "Demo-" + secrets.token_urlsafe(9))


if __name__ == "__main__":
    main()
