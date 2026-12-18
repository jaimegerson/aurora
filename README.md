# Aurora — plataforma (Django)

Marketplace para adultos em Maputo, conforme a especificação técnica v0.3: três perfis (prestadora, guest house, cliente), painel de administração com RBAC, chat com consentimento, reservas com dupla aceitação, avaliações da experiência, faturação desligada por configuração (modo sombra + trial) e botão de ajuda/denúncia em todos os ecrãs. Responsivo (mobile-first) e instalável como PWA.

Stack: **Python 3.11+ / Django**, SQLite por omissão (PostgreSQL recomendado em produção), sem Node nem Composer. Poucas dependências (ver `requirements.txt`).

## Índice

1. [Instalar e correr localmente](#instalar-e-correr-localmente)
2. [Contas de demonstração](#contas-de-demonstração)
3. [Instalar num servidor cPanel](#instalar-num-servidor-cpanel)
4. [SMS e 2FA](#sms-e-2fa)
5. [Variáveis de ambiente](#variáveis-de-ambiente)
6. [Comandos de gestão](#comandos-de-gestão)
7. [Testes](#testes)
8. [O que está implementado](#o-que-está-implementado-fase-1--mvp)
9. [Antes de lançar](#antes-de-lançar)
10. [Actualizações](#actualizações-git--cpanel)
11. [Estrutura do projecto](#estrutura-do-projecto)

## Instalar e correr localmente

1. Instale o Python 3.11+ em python.org (marque "Add python.exe to PATH").
2. No terminal, dentro desta pasta:

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

3. Abra http://127.0.0.1:8000

Linux/macOS: `source .venv/bin/activate` em vez de `.venv\Scripts\activate`.
Se o `pip` falhar por rede: `pip install -r requirements.txt --default-timeout=120 --retries 10`.

## Contas de demonstração

Em desenvolvimento (driver `log` + `AURORA_DEBUG=1`) o código SMS aparece num aviso no ecrã.

| Perfil | Acesso |
|---|---|
| Cliente | telemóvel `84 300 0000` |
| Prestadoras | `84 100 0000` … `84 100 0005` |
| Guest houses | `84 200 0000` … `84 200 0002` |
| Administração | `/admin/` — `admin@example.com` / `ChangeMe-Now-123` + código 2FA |

**Mude a palavra-passe do admin de imediato.** Para um arranque limpo (sem demo): `python manage.py seed` com `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_PHONE` definidos no ambiente. O `seed` só cria o admin se o email ainda não existir; alterar `ADMIN_PASSWORD` depois não tem efeito (use `admin_reset`).

## Instalar num servidor cPanel

Abra `CHECKLIST-CPANEL.html` num navegador: guia passo a passo para quem nunca usou cPanel (12 blocos com caixas de verificação).

Resumo: *Setup Python App* (Python 3.11, raiz `aurora_app`), instalar `requirements.txt`, definir as variáveis (ver abaixo), e no terminal:

```
source /home/<utilizador>/virtualenv/aurora_app/3.11/bin/activate
cd /home/<utilizador>/aurora_app
python manage.py migrate
python manage.py collectstatic --noinput
```

Depois **Restart** na app. Sem `collectstatic` + Restart o site aparece sem CSS.

## SMS e 2FA

O SMS envia o código de 6 dígitos (válido 10 min, 5 tentativas, reenvio após 45 s) no registo, no login e no 2FA do painel de administração (email + palavra-passe + código).

Escolha o modo com `AURORA_SMS_DRIVER`:

| Driver | Descrição |
|---|---|
| `log` | Desenvolvimento. Com `AURORA_DEBUG=1` mostra o código no ecrã. **Único modo que o mostra.** |
| `outbox` | **Recomendado em produção sem terceiros.** O servidor guarda o SMS numa fila e o seu telemóvel Android (Termux) vai buscá-lo e envia-o pelo SIM. |
| `android` | App *SMS Gateway for Android* (modo Cloud). |
| `africastalking`, `twilio`, `http` | Gateways profissionais / genéricos. |

### Sistema `outbox` (resumo)

```
Utilizador pede código → fila (SmsOutbox) ⇄ telemóvel pergunta a cada 2 s → envia → confirma
```

- API do telemóvel (Bearer token): `GET /api/sms/proximo/` e `POST /api/sms/<id>/feito/`.
- Cada mensagem: 90 s para confirmar, até 3 tentativas, expira em 10 min, apagada após 24 h; o texto é apagado assim que é enviado.
- O token do telemóvel é mostrado uma só vez e guardado como hash. Vários telemóveis partilham a fila sem duplicar.
- Administração: `/admin/` → **Sistema → SMS (telemóveis)** (só super-admin): criar/desactivar/apagar telemóveis, ver fila e enviar SMS de teste.
- Telemóvel: instale Termux, Termux:API e Termux:Boot **pelo F-Droid**; `python telemovel_sms.py --configurar`, `--teste`, e depois correr (ver `telemovel/` e `GUIA-TELEMOVEL-SMS.html`).

Documentação completa (arquitectura, API, estados, segurança, resolução de problemas, registo de alterações): **`DOCUMENTACAO-SMS.html`** / `DOCUMENTACAO-SMS.md`.

## Variáveis de ambiente

| Variável | Função |
|---|---|
| `AURORA_SECRET_KEY` | Chave secreta Django (gere com `gerar_chaves`) |
| `AURORA_FILE_KEY` | Chave Fernet para cifrar documentos (gere com `gerar_chaves`) |
| `AURORA_DEBUG` | `0` em produção |
| `AURORA_ALLOWED_HOSTS` | Domínios permitidos |
| `AURORA_DB` | Caminho da base SQLite, se não for a por omissão |
| `AURORA_PRIVATE_ROOT` | Pasta dos ficheiros privados (fora do `static`) |
| `AURORA_SMS_DRIVER` | `log`, `outbox`, `android`, `africastalking`, `twilio`, `http` |
| `AURORA_SMS_ASYNC` | `1` (defeito): drivers externos enviam em segundo plano |
| `SMSGATE_*` | Só driver `android` |
| `AT_USERNAME`, `AT_API_KEY`, `AT_SENDER_ID`, `AT_SANDBOX` | Só `africastalking` |
| `TWILIO_SID`, `TWILIO_TOKEN`, `TWILIO_FROM` | Só `twilio` |
| `SMS_HTTP_URL`, `SMS_HTTP_TOKEN`, `SMS_HTTP_SENDER` | Só `http` |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_PHONE` | Só para o `seed` inicial |

No cPanel as variáveis definem-se em *Setup Python App*; o Terminal pode não as ver (o site e o terminal podem usar bases de dados diferentes — confirme a linha "Base de dados em uso" dos comandos abaixo e, se preciso, prefixe `AURORA_DB=/caminho`).

## Comandos de gestão

| Comando | Função |
|---|---|
| `python manage.py seed` / `seed_demo` | Dados iniciais / dados de demonstração |
| `python manage.py gerar_chaves` | Gera `AURORA_SECRET_KEY`, `AURORA_FILE_KEY` e uma palavra-passe sugerida |
| `python manage.py admin_reset --email E --phone P` | Cria ou repõe o super-admin sem passar pelo 2FA (acesso de emergência) |
| `python manage.py sms_device_new "Telemóvel 1"` | Regista um telemóvel e mostra o token (uma vez) |
| `python manage.py sms_test +2588XXXXXXXX` | Envia um SMS de teste pelo driver activo |
| `python manage.py billing_tick` | Avisos de fim de trial (agendar diariamente) |

Palavra-passe esquecida de uma conta existente: `python manage.py changepassword +2588XXXXXXXX`.

## Testes

`python manage.py test` — **81 testes**: menores, OTP, listagem, privacidade de fotos, chat, reservas, avaliações, faturação, auditoria, RBAC, 2FA, apagamento de conta e de utilizadores pelo admin, drivers de SMS e todo o sistema `outbox` (token, fila, tentativas, expiração, dois telemóveis, privacidade).

## O que está implementado (Fase 1 — MVP)

- Registo 18+ com confirmação, OTP por SMS, trial por telemóvel/dispositivo, banimento por telemóvel/dispositivo.
- Prestadora: perfil, fotos (EXIF removido, moderadas antes de aparecerem), disponibilidade semanal, pausa, verificação (documento + selfie com código, cifrados), responder/contestar avaliações.
- Guest house: dados, fotos, alvará/NUIT, pedidos de reserva (confirma ou recusa disponibilidade; não vê dados das pessoas).
- Cliente: feed, explorar com filtros básicos e avançados (por plano), distância, favoritos, bloqueio, conversas, reservas, avaliações.
- Reserva só confirma com aceitação de ambas as partes (+ guest house, se escolhida); só reservas concluídas podem ser avaliadas; ranking bayesiano com decaimento temporal.
- Segurança de conteúdo: mensagens sobre menores são bloqueadas e abrem denúncia de prioridade 1; denúncia sem login; contactos de apoio editáveis.
- Administração: painel/SLA, verificação (cada visualização de documento fica no registo), moderação de fotos, denúncias por prioridade, avaliações, perfis, clientes (com apagar utilizador, só super-admin, confirmação "APAGAR" e auditoria), conteúdo (FAQ, legais, avisos), configuração, administradores por papel, SMS (telemóveis), auditoria com cadeia de hashes verificável, financeiro (ligar cobrança por âmbito global/cidade/segmento, trial, planos, cupões, créditos, receita simulada).

## Antes de lançar

- **SMS**: `outbox` está operacional; o telemóvel é ponto único de falha (registe um segundo) e o remetente é o número do SIM. Para volume alto, mude `AURORA_SMS_DRIVER` para um gateway profissional (Twilio/Africa's Talking exigem remetente pré-registado em Moçambique).
- **Pagamentos M-Pesa / e-Mola / mKesh**: a lógica de webhooks idempotentes, carteira e faturas está em `billing/services.py`; falta o conector de cada operadora (Fase 2) e PDF de fatura.
- **Textos legais** são rascunho — revisão por advogado. **Confirme os números de apoio** (só a Linha Fala Criança 116 está pré-carregada).
- Chat usa polling de 4 s; trocar por WebSocket (Django Channels) quando houver carga.
- Produção: `AURORA_DEBUG=0`, `AURORA_SECRET_KEY`, `AURORA_ALLOWED_HOSTS`, `AURORA_FILE_KEY`, PostgreSQL, HTTPS, e `python manage.py billing_tick` num agendador diário.
- Ficheiros privados ficam em `private/` (fora do `static`); faça cópia de segurança com a base de dados. A chave `AURORA_FILE_KEY` também tem de ter cópia: sem ela os documentos cifrados não se recuperam.

## Actualizações (Git + cPanel)

`.cpanel.yml` e `deploy.sh` aplicam cada update: copiam os ficheiros (sem tocar em `db.sqlite3` nem `private/`), fazem cópia da base de dados em `~/aurora_backups`, correm `migrate` e `collectstatic` e reiniciam a aplicação. O resultado fica em `~/aurora_deploy.log`.

Actualização manual: substituir só os ficheiros alterados → `migrate` (se houver migrações) → `collectstatic --noinput` (se mudou CSS/JS) → Restart.

## Estrutura do projecto

```
accounts/      utilizadores, OTP, SMS (sms.py, sms_api.py), modelos SmsDevice/SmsOutbox
backoffice/    painel de administração (/admin/)
billing/       planos, trial, carteira, faturação (desligada por omissão)
core/          perfis, reservas, chat, avaliações, auditoria, comandos seed/gerar_chaves
templates/     HTML (admin/ inclui sms.html)
static/        CSS, JS, PWA (sw.js, manifest.json)
telemovel/     telemovel_sms.py + arranque-automatico.sh (corre no Android/Termux)
```

Documentos: `CHECKLIST-CPANEL.html`, `GUIA-TELEMOVEL-SMS.html`, `DOCUMENTACAO-SMS.html`.
