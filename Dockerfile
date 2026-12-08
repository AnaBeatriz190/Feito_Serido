# Imagem oficial leve do Python
FROM python:3.11-slim

# Evita que o Python gere arquivos .pyc e garante logs imediatos no terminal
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Pasta de trabalho dentro do contêiner
WORKDIR /app

# 1) Copia primeiro o requirements.txt para aproveitar o cache de camadas (como ensinado no tutorial)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 2) Copia o restante do código da aplicação (templates, static, app.py, etc.)
COPY . .

# Documenta a porta usada pelo servidor WSGI
EXPOSE 5000

# O contêiner não assume Development quando APP_ENV estiver ausente.
CMD ["sh", "-c", "if [ -z \"${APP_ENV:-}\" ]; then echo 'APP_ENV must be explicitly set (development, test, staging, or production).' >&2; exit 1; fi; exec gunicorn --bind \"0.0.0.0:${PORT:-5000}\" app:app"]
