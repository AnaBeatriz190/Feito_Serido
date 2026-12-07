# 🛍️ E-commerce Regional de Picuí – PB

[![CI](https://github.com/AnaBeatriz190/Feito_Serido/actions/workflows/ci.yml/badge.svg)](https://github.com/AnaBeatriz190/Feito_Serido/actions/workflows/ci.yml)
[![Security](https://github.com/AnaBeatriz190/Feito_Serido/actions/workflows/security.yml/badge.svg)](https://github.com/AnaBeatriz190/Feito_Serido/actions/workflows/security.yml)

> **Projeto acadêmico — Disciplina de Desenvolvimento e Execução de Projeto de Software**
>
> Plataforma de comércio eletrônico voltada à valorização dos comerciantes, artesãs e pequenos empreendedores de Picuí, Paraíba.

---

## 📌 Sobre o projeto

O **E-commerce Regional de Picuí – PB** consiste no desenvolvimento de uma plataforma de comércio eletrônico destinada à divulgação e comercialização de produtos de comerciantes, artesãs e pequenos empreendedores locais.

A proposta é reunir produtos e negócios regionais em um único ambiente digital, facilitando o acesso dos consumidores às ofertas disponíveis na cidade e ampliando a visibilidade dos empreendimentos locais.

Inicialmente, o projeto terá como foco o município de **Picuí, Paraíba**, considerando a possibilidade de expansão futura para outras cidades do Seridó Oriental Paraibano.

Além de seu propósito comercial, o projeto é desenvolvido como atividade avaliativa final da disciplina de **Desenvolvimento e Execução de Projeto de Software**, com o objetivo de aplicar conhecimentos relacionados ao planejamento, levantamento de requisitos, desenvolvimento, implementação, testes e acompanhamento de um projeto de software.

---

## 🚀 Como executar

### 1. Pré-requisitos

- Python 3.11 ou superior
- Um projeto no [Supabase](https://supabase.com) (o plano gratuito basta)

### 2. Banco de dados

1. No painel do Supabase, abra **SQL Editor → New query**.
2. Cole todo o conteúdo de [`supabase/schema.sql`](supabase/schema.sql) e clique em **Run**.
   O script cria tabelas, políticas de segurança (RLS), funções de pedido e o bucket de imagens. Pode ser executado mais de uma vez.
3. Em **Authentication → URL Configuration**, defina:
   - **Site URL:** `http://127.0.0.1:5000`
   - **Redirect URLs:** `http://127.0.0.1:5000/conta/callback` (e o endereço de produção, quando houver)

[`supabase/proposals/PROPOSTA_NAO_EXECUTADA_20261201_ordem_de_bloqueios.sql`](supabase/proposals/PROPOSTA_NAO_EXECUTADA_20261201_ordem_de_bloqueios.sql) é uma proposta não aplicada, fora das migrations e não incorporada ao `schema.sql`. O esquema local não confirma o estado de nenhum banco remoto.

### 3. Aplicação

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   |   Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # preencha com as chaves do seu projeto Supabase
```

Selecione o ambiente explicitamente antes de iniciar. Para desenvolvimento local:

```powershell
$env:APP_ENV = "development"
python app.py
```

```bash
export APP_ENV=development
python app.py             # abre em http://127.0.0.1:5000
```

O Docker Compose usa o `.env` local e é restrito a Development:

```powershell
$env:APP_ENV = "development"
docker compose up --build
```

Para Staging e Production, execute a imagem com `APP_ENV`, credenciais públicas necessárias e a referência esperada do projeto injetadas pelo ambiente de hospedagem. Defina `STAGING_PROJECT_REF` em Staging e `PRODUCTION_PROJECT_REF` em Production, conferindo cada valor no painel do projeto correspondente. A aplicação valida localmente se a URL é exatamente `https://<referência>.supabase.co`; não deriva a referência esperada da URL. A imagem inicia com Gunicorn e não carrega `.env`; nunca coloque credenciais nela.

### 4. Dados de demonstração (opcional)

`seed_demo.py` é restrito a Staging e recusa Production, inclusive com qualquer opção de autorização. Forneça `APP_ENV=staging`, `STAGING_PROJECT_REF` e as três configurações Supabase (`SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` e `SUPABASE_SECRET_KEY`) por variáveis de ambiente completas ou por um `.env.staging` local que declare o ambiente e a referência esperada. Se qualquer configuração administrativa já estiver injetada, o script usa exclusivamente as variáveis injetadas e não combina valores com arquivos; nesse caso, injete o conjunto completo, incluindo a URL e a referência.

```powershell
$env:APP_ENV = "staging"
python scripts/seed_demo.py             # cria 3 lojas, 9 produtos e uma compradora
python scripts/seed_demo.py --remover   # remove tudo que foi criado pelo script
```

As contas de demonstração usam e-mails `@demo.feitonoserido.local`; a senha é exibida ao final do script.

O cadastro de produtores reais também exige Staging ou Production explícitos. Em Production, a operação exige `--allow-production-writes`; revise o destino e obtenha autorização operacional antes de usar essa opção.

### 5. Testes automatizados

```bash
pip install -r requirements-dev.txt   # dependências de testes e ferramentas de qualidade
pytest                                # roda todos os testes
pytest --cov                          # com relatório de cobertura (mínimo exigido: 75%)
```

Os testes não acessam o Supabase real: o `tests/conftest.py` não carrega o `.env`, bloqueia qualquer conexão e usa dados simulados.

A opção Mercado Pago (teste), isolada do registro de pedidos e do estoque, usa os produtos do catálogo pelo carrinho/checkout normal em Staging. Configuração e limitações: [`docs/MERCADO_PAGO_DEMO.md`](docs/MERCADO_PAGO_DEMO.md).

A suíte SQL real de concorrência fica fora do pytest padrão e do CI. Ela cria e limpa fixtures em um PostgreSQL **Staging explicitamente validado**; pré-requisitos, validação Direct/Session Pooler e execução manual estão em [`staging_tests/README.md`](staging_tests/README.md). Os testes unitários de preflight em `tests/` usam somente dados falsos e conexões simuladas.

### 6. CI/CD

Todo Pull Request e todo push na `main` passam automaticamente pelo **GitHub Actions**:

| Workflow | O que verifica |
|---|---|
| **CI** | Ruff (lint e formatação), sintaxe Python/JavaScript, YAML e workflows; testes em Python 3.11 e 3.13 com cobertura mínima de 75% |
| **Security** | Credenciais expostas (gitleaks + política do repositório), Bandit e dependências vulneráveis (pip-audit); também roda toda semana |
| **Release** | Ao criar uma tag `vX.Y.Z`: testa, empacota e publica a Release |
| **Deploy** | Publicação manual em `staging` ou `production`, com aprovação, health check e rollback. A publicação real está desativada até a hospedagem ser definida |

Antes de enviar código, rode as mesmas verificações localmente:

```powershell
pip install -r requirements-dev.txt
pre-commit install              # uma vez: verifica a cada commit
pre-commit run --all-files      # lint, formatação, segurança, YAML, credenciais
pytest --cov                    # testes e cobertura
```

Documentação completa (ambientes, Secrets, proteção de branches, deploy, rollback e solução de problemas): **[docs/CI_CD.md](docs/CI_CD.md)**.

### Estrutura de pastas

```text
app.py              # cria a aplicação Flask, filtros de template e tratamento de erros
config.py           # seleção isolada da configuração por ambiente
core/               # serviços: Supabase, sessão/login, carrinho, catálogo, utilitários, ícones
routes/             # rotas: public (vitrine), shop (carrinho/checkout), account (conta), painel (artesã)
templates/          # páginas Jinja (base.html + macros.html + uma pasta por área)
static/             # css/app.css (design system), js/app.js (interações), img/
supabase/schema.sql # banco de dados completo com RLS
scripts/            # cadastro de produtores, dados de demonstração e scripts de CI (scripts/ci/)
tests/              # testes automatizados com mocks (pytest)
integration_tests/  # testes contra o Supabase de homologação (manuais)
staging_tests/      # regressão concorrente SQL para execução manual em Staging
supabase/proposals/ # propostas SQL não aplicadas, fora das migrations
.github/            # workflows do GitHub Actions, Dependabot e template de PR
docs/               # documentação técnica (CI_CD.md)
pyproject.toml      # configuração do Ruff, Bandit e cobertura
```

---

## 🎯 Objetivos

### Objetivo geral

Desenvolver uma plataforma de comércio eletrônico para Picuí–PB, destinada à divulgação de produtos e negócios locais, aplicando conhecimentos e práticas de desenvolvimento e execução de projetos de software.

### Objetivos específicos

- 🏪 Ampliar a visibilidade dos comerciantes, artesãs e pequenos empreendedores locais.
- 🛒 Disponibilizar um catálogo digital para consulta dos produtos.
- 🔎 Facilitar a pesquisa e a navegação por categorias de produtos.
- 👥 Permitir a apresentação dos vendedores e de seus empreendimentos.
- 📦 Implementar funcionalidades de carrinho e gerenciamento de pedidos, conforme o escopo definido.
- 📱 Desenvolver uma interface responsiva e intuitiva.
- 🗂️ Utilizar ferramentas de gerenciamento para organizar e acompanhar as atividades.
- 💻 Aplicar tecnologias de desenvolvimento web e banco de dados.
- 🧪 Realizar testes para verificar o funcionamento das funcionalidades implementadas.

---

## 💡 Justificativa

A transformação digital tem ampliado as possibilidades de comercialização de produtos e serviços. Entretanto, pequenos comerciantes e artesãs nem sempre dispõem de recursos técnicos ou financeiros para manter suas próprias lojas virtuais.

Diante desse cenário, o projeto propõe uma plataforma centralizada que facilite a divulgação dos negócios locais, aproxime comerciantes e consumidores e contribua para a valorização da economia regional.

A iniciativa também possui relevância acadêmica, pois permite aplicar, na prática, os conhecimentos adquiridos na disciplina de Desenvolvimento e Execução de Projeto de Software. O trabalho envolve a identificação de necessidades, o levantamento e a validação de requisitos, o planejamento das funcionalidades, a implementação da aplicação, a realização de testes e a documentação técnica.

Dessa forma, o projeto busca aliar o desenvolvimento de uma solução tecnológica a uma necessidade do comércio local, utilizando ferramentas e práticas que auxiliem na organização e na execução das atividades.

---

## ⚙️ Tecnologias e ferramentas

| Tecnologia / Ferramenta | Finalidade |
|:--|:--|
| 🐍 **Python** | Linguagem de programação utilizada no back-end. |
| 🌶️ **Flask** | Framework web responsável pelas rotas, regras de negócio e processamento das requisições. |
| 🧩 **Jinja** | Mecanismo de templates para geração dinâmica de páginas HTML a partir do Flask. |
| 🌐 **HTML5** | Estruturação do conteúdo das páginas. |
| 🎨 **CSS3** | Estilização e responsividade da interface. |
| ⚡ **JavaScript** | Implementação de interações e comportamentos dinâmicos no front-end. |
| 🗄️ **Supabase / PostgreSQL** | Persistência e gerenciamento dos dados da aplicação. |
| 📋 **Jira** | Organização, distribuição e acompanhamento das tarefas do projeto. |
| 🔀 **Git** | Controle de versão do código-fonte. |
| 🐙 **GitHub** | Hospedagem do repositório e colaboração no desenvolvimento. |

> **Nota técnica:** as páginas são renderizadas no servidor com Jinja2. Todo acesso ao banco passa pelo Flask, usando a chave pública do Supabase e o token da pessoa logada, de modo que as políticas de RLS do banco sempre se aplicam. A chave secreta não é usada pelo site, apenas pelo script de demonstração.

---

## 🏗️ Arquitetura da aplicação

A aplicação será estruturada utilizando Flask no back-end e templates Jinja para a renderização das páginas.

O Flask será responsável por receber as requisições, processar as regras de negócio, consultar ou atualizar os dados e disponibilizar as informações necessárias à interface.

O Supabase será utilizado como solução de persistência, com PostgreSQL como banco de dados relacional. A integração poderá ser realizada por meio de uma biblioteca cliente ou de uma conexão apropriada com o banco de dados, conforme a arquitetura adotada.

A interface será construída com HTML, CSS e JavaScript, buscando manter a separação entre apresentação, processamento e armazenamento dos dados.

### 🔄 Fluxo simplificado

```text
👤 Usuário
    |
    v
🌐 Interface Web
 HTML + CSS + JavaScript
    |
    v
🌶️ Flask + Jinja
 Rotas e regras de negócio
    |
    v
🗄️ Supabase / PostgreSQL
 Persistência dos dados
```

---

## 🛒 Funcionalidades previstas

### 👥 Área pública

- Página inicial com apresentação da plataforma.
- Catálogo de produtos.
- Pesquisa e filtragem por categorias.
- Página de detalhes dos produtos.
- Página de comerciantes e artesãs.
- Perfil individual dos vendedores.
- Layout adaptado a computadores e dispositivos móveis.

### 🛍️ Área do consumidor

- Cadastro e autenticação, caso adotados.
- Consulta de produtos e vendedores.
- Carrinho de compras.
- Alteração de quantidades e remoção de itens.
- Finalização de pedidos.
- Consulta do histórico e do estado dos pedidos, caso implementada.

### 🏪 Área do comerciante

- Cadastro e edição de produtos.
- Gerenciamento de preços e disponibilidade.
- Consulta de pedidos relacionados aos seus produtos.
- Atualização do estado dos pedidos, conforme as permissões definidas.
- Edição das informações do próprio empreendimento.

### 🛡️ Área administrativa

- Gerenciamento de usuários e vendedores.
- Gerenciamento de produtos e categorias.
- Consulta e administração de pedidos.
- Controle das permissões de acesso.
- Moderação das informações publicadas na plataforma.

> As funcionalidades descritas representam o escopo previsto. A implementação definitiva dependerá dos requisitos validados e das prioridades estabelecidas para a primeira versão.

---

## 🗄️ Estrutura de dados prevista

O banco de dados deverá contemplar as principais entidades necessárias ao funcionamento da plataforma.

| Entidade | Descrição |
|:--|:--|
| 👤 Usuários | Dados de identificação e informações necessárias à autenticação. |
| 🏪 Vendedores | Informações dos comerciantes, artesãs e empreendimentos. |
| 📦 Produtos | Nome, descrição, preço, categoria, imagens e disponibilidade. |
| 🏷️ Categorias | Classificação dos produtos. |
| 🛒 Pedidos | Informações gerais das compras realizadas. |
| 🧾 Itens do pedido | Produtos, quantidades e valores de cada pedido. |
| 📍 Endereços | Informações necessárias à entrega, quando aplicável. |

O modelo definitivo será estabelecido durante o desenvolvimento, considerando os relacionamentos entre as entidades e as regras de negócio aprovadas.

---

## 📋 Gerenciamento e acompanhamento com Jira

O **Jira** será utilizado para organizar e acompanhar as atividades relacionadas ao desenvolvimento da plataforma.

A ferramenta permitirá dividir o trabalho em tarefas menores, definir prioridades e monitorar o andamento das atividades durante a execução do projeto.

### Organização das atividades

- 🗂️ **Épicos:** agrupamento de grandes funcionalidades do sistema.
- 📝 **Histórias de usuário:** descrição das necessidades dos usuários.
- ⚙️ **Tarefas:** atividades necessárias à implementação.
- 🔹 **Subtarefas:** divisão de atividades complexas em etapas menores.
- 🚦 **Status:** acompanhamento das atividades, como *A fazer*, *Em andamento* e *Concluído*.
- 🔝 **Prioridades:** identificação das tarefas mais importantes.
- ✅ **Critérios de aceitação:** condições necessárias para considerar uma atividade concluída.

### Etapas de desenvolvimento

1. 🔍 Levantamento e validação de requisitos.
2. 📝 Definição do escopo do sistema.
3. 📋 Planejamento e organização das tarefas no Jira.
4. 🎨 Prototipação e definição das interfaces.
5. 🗄️ Modelagem do banco de dados.
6. 💻 Desenvolvimento do front-end e do back-end.
7. 🔗 Integração com o banco de dados.
8. 🧪 Testes e correções.
9. 📚 Documentação e avaliação dos resultados.

As etapas poderão ser ajustadas conforme as necessidades identificadas durante a execução do projeto.

---

## 🔐 Segurança e qualidade

O desenvolvimento deverá considerar boas práticas de segurança e qualidade, incluindo:

- 🔒 Validação dos dados enviados pelos usuários.
- 🔑 Proteção das credenciais e das informações de conexão.
- 👮 Controle de acesso às funcionalidades administrativas.
- 🔐 Armazenamento seguro de senhas, caso exista autenticação própria.
- 🛡️ Aplicação das políticas de segurança do Supabase, incluindo Row Level Security (RLS), quando aplicável.
- 🧪 Testes dos principais fluxos de navegação e compra.
- 📱 Verificação da responsividade em diferentes dispositivos.
- ⚖️ Tratamento dos dados pessoais em conformidade com a Lei Geral de Proteção de Dados (LGPD).

As chaves privadas e as credenciais administrativas não deverão ser disponibilizadas no código-fonte público ou no front-end.

---

## 📈 Resultados esperados

Espera-se desenvolver um protótipo funcional de uma plataforma de comércio eletrônico para Picuí–PB, com interface responsiva, catálogo de produtos, apresentação dos vendedores e funcionalidades compatíveis com o escopo estabelecido.

No âmbito acadêmico, o projeto deverá demonstrar a aplicação prática dos conhecimentos relacionados ao desenvolvimento e à execução de projetos de software, incluindo levantamento de requisitos, planejamento, implementação, testes, acompanhamento das tarefas e documentação técnica.

Também se espera evidenciar como uma solução tecnológica pode contribuir para a divulgação e a valorização dos pequenos negócios locais.

---

## 🚧 Status do projeto

**Situação:** Versão funcional em desenvolvimento.

Implementado: vitrine com busca, filtros e paginação; páginas de produto e de artesãs; cadastro e login (com confirmação de e-mail e recuperação de senha); carrinho e checkout com pedidos registrados no banco (preços e estoque validados no servidor); acompanhamento de pedidos; favoritos e avaliações; painel da artesã com cadastro de produtos e fotos, gestão de pedidos e perfil da loja.

Próximos passos sugeridos: pagamento online (ex.: Mercado Pago), cálculo de frete, notificações por e-mail/WhatsApp, área administrativa e testes automatizados.

O escopo, as funcionalidades e as decisões técnicas poderão ser ajustados conforme a validação dos requisitos e o andamento das atividades.

---

## 🎓 Contexto acadêmico

Este projeto é desenvolvido como **atividade avaliativa final da disciplina de Desenvolvimento e Execução de Projeto de Software**, com o propósito de integrar conhecimentos de desenvolvimento web às práticas de planejamento, implementação, testes e acompanhamento de projetos de software.

---

<div align="center">

**💚 Valorizando o comércio local por meio da tecnologia.**

*Picuí – Paraíba, Brasil*

</div>
