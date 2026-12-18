#!/bin/bash
# Aplica um update da Aurora no cPanel. Seguro para correr várias vezes.
# Não toca na base de dados nem em aurora_private (só faz cópia antes de migrar).
set -euo pipefail

APP="$HOME/aurora_app"
VENV="$HOME/virtualenv/aurora_app/3.11"     # versão Python escolhida no Setup Python App
BACKUPS="$HOME/aurora_backups"
LOG="$HOME/aurora_deploy.log"

exec >>"$LOG" 2>&1
echo "=== Deploy $(date '+%F %T') ==="

if [ ! -f "$VENV/bin/activate" ]; then echo "ERRO: ambiente virtual não encontrado em $VENV"; exit 1; fi
# 'activate' do cPanel também carrega as variáveis de ambiente da aplicação
source "$VENV/bin/activate"
cd "$APP"

# 1) Cópia de segurança da base de dados (guarda as últimas 14)
mkdir -p "$BACKUPS"
if [ -f db.sqlite3 ]; then
  cp db.sqlite3 "$BACKUPS/db-$(date +%Y%m%d-%H%M%S).sqlite3"
  ls -1t "$BACKUPS"/db-*.sqlite3 | tail -n +15 | xargs -r rm -f
fi

# 2) Dependências, base de dados, ficheiros estáticos
pip install -q -r requirements.txt
python manage.py migrate --noinput
python manage.py collectstatic --noinput -v0
python manage.py check --deploy >/dev/null 2>&1 || echo "AVISO: check --deploy com avisos (veja manualmente)"

# 3) Reiniciar a aplicação (Passenger)
mkdir -p tmp && touch tmp/restart.txt
echo "=== Deploy concluído ==="
