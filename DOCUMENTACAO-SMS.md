# Aurora — Documentação do sistema de SMS

Versão do documento: 17/12/2026 · Estado: **em produção no cPanel, a funcionar com `outbox`** (SMS enviados pelo telemóvel do próprio dono da plataforma, sem terceiros).

---

## 1. Para que serve o SMS na Aurora

O SMS é usado para **um único fim**: enviar o código de 6 dígitos (OTP) de:

| Situação | Quem | Como entra |
|---|---|---|
| Registo | cliente, prestadora, guest house | telemóvel + código |
| Login | cliente, prestadora, guest house | telemóvel + código |
| 2FA do painel | administradores | email + palavra-passe, **depois** código por SMS |

Regras do código (em `accounts/otp.py`): 6 dígitos, válido **10 minutos**, máximo **5 tentativas** erradas, reenvio só **45 segundos** depois do anterior, guardado apenas como hash (HMAC).

---

## 2. Os quatro "drivers" (modos de envio)

O modo escolhe-se com a variável de ambiente **`AURORA_SMS_DRIVER`**. Só um está activo de cada vez.

| Driver | O que faz | Quando usar |
|---|---|---|
| `log` | Não envia nada: escreve no log. Com `AURORA_DEBUG=1` o código aparece num aviso no ecrã. | Desenvolvimento e **acesso de emergência** |
| `outbox` | **Fila própria**: grava o SMS na base de dados e o *seu* telemóvel (Termux) vai buscá-lo e envia-o. | **Produção actual (recomendado)** |
| `android` | Usa a app de terceiros *SMS Gateway for Android* (modo Cloud). | Alternativa, se não quiser o Termux |
| `africastalking` / `twilio` / `http` | Gateways profissionais ou genéricos. | Quando o volume crescer |

> **Atenção:** o código só aparece no ecrã com `AURORA_SMS_DRIVER=log` **e** `AURORA_DEBUG=1`. Com `outbox` nunca aparece no ecrã; segue só por SMS.

---

## 3. Como funciona o `outbox` (o sistema próprio)

```
Utilizador pede código
        │  (1) grava na fila (tabela SmsOutbox, estado "pendente")
        ▼
   SERVIDOR (cPanel)  ◄───── (2) a cada 2 s: "há SMS?"  ───── TELEMÓVEL (Termux)
        │                                                          │
        └──── (3) devolve {id, to, text} ─────────────────────────►│
                                                                   │ (4) envia o SMS pelo SIM
        ◄──────── (5) POST "feito" {ok:true} ──────────────────────┘
        │  estado → "enviado" e o texto do SMS é apagado
```

O telemóvel só faz **pedidos de saída** (HTTPS) ao servidor. Não precisa de IP público nem de abrir portas.

### 3.1 Estados de cada mensagem

| Estado | Significado |
|---|---|
| `pending` (Pendente) | Na fila, à espera de um telemóvel |
| `sending` (A enviar) | Um telemóvel pegou nela; tem **90 s** para confirmar, senão volta à fila |
| `sent` (Enviado) | Confirmado; o texto é apagado |
| `failed` (Falhou) | Esgotou **3 tentativas**; o texto é apagado |
| `expired` (Expirado) | Esperou mais de **10 minutos**; já não vale a pena enviar; texto apagado |

Mensagens com mais de **24 horas** são apagadas por completo da tabela.

### 3.2 Parâmetros (em `accounts/sms_api.py` e `telemovel_sms.py`)

| Parâmetro | Valor | Onde |
|---|---|---|
| Validade do código na fila (`CODE_TTL`) | 10 minutos | `sms_api.py` |
| Tempo para confirmar (`LOCK`) | 90 segundos | `sms_api.py` |
| Tentativas máximas (`MAX_ATTEMPTS`) | 3 | `sms_api.py` |
| Retenção na tabela (`KEEP`) | 1 dia | `sms_api.py` |
| Telemóvel "online" se visto há menos de | 60 segundos | `models.py` (`SmsDevice.online`) |
| Intervalo de pergunta (`IDLE`) | 2 segundos | `telemovel_sms.py` |
| Tempo máximo para enviar um SMS (`SEND_TIMEOUT`) | 40 segundos | `telemovel_sms.py` |

### 3.3 Vários telemóveis (redundância)
Pode registar vários telemóveis. A fila é partilhada e o servidor garante que **cada mensagem só é entregue a um** (reserva atómica). Se um telemóvel cair, o outro continua.

---

## 4. Referência da API (usada pelo telemóvel)

Autenticação em todos os pedidos: cabeçalho `Authorization: Bearer <TOKEN>`. Só por HTTPS. Token inválido ou telemóvel desactivado → **401**.

### `GET /api/sms/proximo/`
Devolve a próxima mensagem e marca o telemóvel como visto.

```json
{"id": 12, "to": "+258841234567", "text": "Aurora – o seu código: 123456. Válido por 10 min. Não o partilhe."}
```
Se não houver nada: `{"id": null}`.

### `POST /api/sms/<id>/feito/`
Corpo JSON: `{"ok": true}` ou `{"ok": false, "error": "motivo"}`.
- `ok: true` → estado `sent`, texto apagado, contador do telemóvel +1.
- `ok: false` → volta a `pending` (até 3 tentativas) ou passa a `failed`.
- Só o telemóvel que pegou na mensagem a pode confirmar; outro recebe **404**.

---

## 5. Modelo de dados (`accounts/models.py`, migração `0002_smsdevice_smsoutbox`)

**SmsDevice** (telemóvel autorizado): `name`, `token_hash` (SHA-256 do token; o token em si nunca é guardado), `active`, `last_seen`, `sent_count`, `created_at`.

**SmsOutbox** (fila): `phone`, `body`, `status`, `attempts`, `device`, `locked_until`, `error`, `created_at`, `sent_at`.

---

## 6. Segurança

- **Token**: gerado aleatoriamente (`secrets.token_urlsafe(32)`), mostrado **uma única vez**, guardado só como hash. Se se perder, cria-se outro.
- **Telemóvel perdido ou roubado**: Admin → SMS → **Desactivar** ou **Apagar**. O token deixa de funcionar de imediato.
- **Privacidade do código**: o texto do SMS é apagado assim que é enviado/expira. No painel só se vê o número parcial (`+25884••••`) e o estado.
- **Sem exposição**: o telemóvel não aceita ligações de fora; só chama o servidor.
- **Ficheiro de configuração no telemóvel** (`~/.aurora_sms.json`) tem o token e é criado com permissões `600`. Proteja o telemóvel com bloqueio de ecrã.
- **API sem cookies/CSRF**: usa só o token (por isso é isenta de CSRF); não há sessão.

---

## 7. Ecrã de administração: *SMS (telemóveis)*

Menu **Sistema → SMS (telemóveis)** (`/admin/sms/`), **só para super-admin**.

- Aviso vermelho se o driver activo **não** for `outbox`.
- Contadores das últimas 24 h: pendentes, a enviar, enviados, falhados, expirados.
- Lista de telemóveis: nome, **online/offline/desactivado**, última vez visto, total enviado; botões Desactivar/Activar e Apagar.
- **Adicionar telemóvel** → mostra o token **uma vez**.
- **SMS de teste** para um número.
- Últimas 30 mensagens da fila (número parcial, estado, tentativas, telemóvel, hora, erro).

Todas as acções (criar/desactivar/apagar telemóvel) ficam no **registo de auditoria**.

---

## 8. Ficheiros do sistema de SMS

| Ficheiro | Função |
|---|---|
| `accounts/sms.py` | Drivers (`log`, `outbox`, `android`, `africastalking`, `twilio`, `http`) e escolha do driver |
| `accounts/sms_api.py` | API para o telemóvel (`proximo`, `feito`), limpeza da fila, hash do token |
| `accounts/models.py` | `SmsDevice` e `SmsOutbox` |
| `accounts/migrations/0002_smsdevice_smsoutbox.py` | Cria as tabelas |
| `accounts/urls.py` | Rotas `/api/sms/...` |
| `accounts/otp.py` | Geração e verificação do código (já existia) |
| `backoffice/views.py`, `backoffice/urls.py` | Ecrã e acções do admin para SMS |
| `templates/admin/sms.html` | Ecrã do admin |
| `core/templatetags/aurora.py` | Entrada "SMS (telemóveis)" no menu |
| `telemovel/telemovel_sms.py` | **Programa que corre no telemóvel** |
| `telemovel/arranque-automatico.sh` | Arranque automático (Termux:Boot) |
| `accounts/management/commands/sms_test.py` | Teste de envio pelo Terminal |
| `accounts/management/commands/sms_device_new.py` | Cria um telemóvel e mostra o token |
| `accounts/management/commands/admin_reset.py` | Cria/repõe o super-admin sem 2FA |
| `core/management/commands/gerar_chaves.py` | Gera `AURORA_SECRET_KEY` e `AURORA_FILE_KEY` |

---

## 9. Variáveis de ambiente (cPanel → Setup Python App)

| Variável | Valor | Nota |
|---|---|---|
| `AURORA_SMS_DRIVER` | `outbox` | O modo actual |
| `AURORA_SMS_ASYNC` | `1` (defeito) | Só para `android`/gateways externos: envia em segundo plano |
| `SMSGATE_USER`, `SMSGATE_PASS`, `SMSGATE_URL`, `SMSGATE_SIM` | — | Só no driver `android` (já não são precisas) |
| `AT_USERNAME`, `AT_API_KEY`, `AT_SENDER_ID`, `AT_SANDBOX` | — | Só no driver `africastalking` |
| `TWILIO_SID`, `TWILIO_TOKEN`, `TWILIO_FROM` | — | Só no driver `twilio` |
| `SMS_HTTP_URL`, `SMS_HTTP_TOKEN`, `SMS_HTTP_SENDER` | — | Só no driver `http` |
| `AURORA_DEBUG` | `0` em produção | `1` só com driver `log`, para ver o código no ecrã |

Depois de alterar qualquer variável: **Restart** no Setup Python App.

---

## 10. Instalação e actualização

### 10.1 Primeira instalação (o que fez)
1. Carregar o projecto para `~/aurora_app` e extrair.
2. Terminal (com o ambiente activado):
   ```
   source /home/zbkezlzv/virtualenv/aurora_app/3.11/bin/activate
   cd /home/zbkezlzv/aurora_app
   python manage.py migrate
   ```
3. Setup Python App: `AURORA_SMS_DRIVER=outbox` → **Restart**.
4. Criar o telemóvel e obter o token:
   ```
   python manage.py sms_device_new "Telemóvel 1"
   ```
   (ou em `/admin/` → SMS → Adicionar telemóvel).
5. No telemóvel (ver secção 11).

### 10.2 Actualizar ficheiros mais tarde
Substitua só os ficheiros alterados (não toque em `db.sqlite3`, `private/` nem `aurora_private/`). Se houver migrações novas: `python manage.py migrate`. Se mudou CSS/JS: `python manage.py collectstatic --noinput`. Depois **Restart**.

---

## 11. Configurar o telemóvel (Android + Termux)

1. Instale **F-Droid** (f-droid.org) e, por ele, **Termux**, **Termux:API** e **Termux:Boot**. *Não use a versão da Play Store.*
2. No Termux:
   ```
   pkg update -y
   pkg install -y python termux-api
   ```
3. Android → Apps → **Termux:API** → Permissões → **SMS** (e Telefone, se pedir).
4. Passe `telemovel_sms.py` para o telemóvel (Downloads) e copie:
   ```
   termux-setup-storage
   cp ~/storage/downloads/telemovel_sms.py ~/
   ```
5. Configure:
   ```
   python telemovel_sms.py --configurar
   ```
   | Pergunta | Resposta |
   |---|---|
   | Endereço do servidor | `https://aurora.dyteffes.co.za` (https, sem `/` no fim) |
   | Token | o token do passo 10.1 (colar inteiro) |
   | SIM | `1` ou `2`; Enter para o SIM do sistema |
6. Teste e arranque:
   ```
   python telemovel_sms.py --teste     # deve dizer "Ligação OK. Fila vazia."
   python telemovel_sms.py             # fica a correr
   ```
7. Funcionar sempre:
   - Bateria: Termux, Termux:API e Termux:Boot → **Sem restrições**.
   - `termux-wake-lock` (ou "Acquire wakelock" na notificação).
   - Arranque automático: abrir Termux:Boot uma vez; depois
     ```
     mkdir -p ~/.termux/boot
     cp ~/storage/downloads/arranque-automatico.sh ~/.termux/boot/aurora-sms.sh
     chmod +x ~/.termux/boot/aurora-sms.sh
     ```
   - Telemóvel sempre a carregar e com Wi-Fi/dados estáveis.

Registo do programa no telemóvel: `~/aurora_sms.log` (quando usa o arranque automático).

---

## 12. Operação diária

- **Ver se está tudo bem**: `/admin/` → SMS. O telemóvel deve estar **online** e a fila sem "Falhou".
- **Testar**: botão *Enviar SMS de teste*, ou no Terminal `python manage.py sms_test +2588XXXXXXXX` (com `outbox` coloca o SMS na fila e o telemóvel envia-o; com os outros drivers envia directamente e mostra erros legíveis).
- **Adicionar um segundo telemóvel**: repetir secção 11 com outro nome e **outro token**.
- **Trocar de telemóvel**: criar o novo, desactivar/apagar o antigo.

---

## 13. Resolução de problemas

| Sintoma | Causa provável | Solução |
|---|---|---|
| Admin mostra aviso "driver activo é …" | `AURORA_SMS_DRIVER` não é `outbox` ou falta Restart | Corrigir a variável e fazer Restart |
| Telemóvel "offline" | Termux fechado pelo Android, sem rede | Bateria sem restrições, wakelock, arranque automático; ver `~/aurora_sms.log` |
| `--teste` dá 401 | Token errado, telemóvel desactivado | `sms_device_new` novo + `--configurar` |
| `--teste` "Sem ligação" | Sem internet; endereço mal escrito | Verificar `https://…` sem barra no fim |
| Mensagens "Falhou" com erro de permissão | Falta permissão SMS à Termux:API | Ver passo 3 da secção 11 |
| Mensagens "Expirado" | Telemóvel esteve parado > 10 min | Normal; o utilizador pede outro código |
| SMS duplicado (raro) | Internet caiu entre envio e confirmação | Inofensivo: o código é o mesmo |
| Não consigo entrar no admin (2FA) | Telemóvel de SMS ainda não ligado | Ver secção 14 |
| "Aguarde alguns segundos antes de pedir novo código" | Limite de 45 s entre pedidos | Esperar 1 minuto ou `admin_reset` (limpa o limite) |
| Operadora bloqueou o SIM | Muito tráfego automático | SIM dedicado; para volume alto, gateway profissional (só muda `AURORA_SMS_DRIVER`) |

---

## 14. Acesso de emergência ao admin (sem SMS)

O terminal do cPanel funciona sem 2FA.

1. Activar o ambiente:
   ```
   source /home/zbkezlzv/virtualenv/aurora_app/3.11/bin/activate
   cd /home/zbkezlzv/aurora_app
   ```
2. Repor a conta de admin (pede a palavra-passe duas vezes; mínimo 10 caracteres):
   ```
   python manage.py admin_reset --email eu@exemplo.com --phone 845036325
   ```
   Mostra a linha **"Base de dados em uso: …"**. Se o site e o Terminal usarem bases diferentes (variável `AURORA_DB` só no site), repita com `AURORA_DB=/caminho python manage.py …`.
3. Ver o código no ecrã (só em emergência): `AURORA_SMS_DRIVER=log` + `AURORA_DEBUG=1`, Restart, pedir o código, e **repor** `outbox` e `AURORA_DEBUG=0`, Restart.

Palavra-passe esquecida (conta existente): `python manage.py changepassword +2588XXXXXXXX`.

---

## 15. Testes automáticos

`python manage.py test` → **81 testes**. Os que cobrem o SMS (`core/tests.py`):
`SmsDrivers` (driver desconhecido, falhas não rebentam o pedido, payload Twilio/Android) e `SmsOutboxSystem` (token obrigatório, fila vazia e "online", fluxo completo com texto apagado, 3 tentativas, bloqueio expirado, códigos antigos expiram, dois telemóveis sem duplicar, telemóvel alheio não confirma, driver `outbox` grava o código do login, admin cria telemóvel e token só aparece uma vez, só super-admin acede).

Teste de ponta a ponta feito: login real → fila → `telemovel_sms.py` → `termux-sms-send` (simulado) → confirmação, em cerca de 4 segundos.

---

## 16. Registo das alterações (por ordem)

| # | Alteração | Ficheiros |
|---|---|---|
| 1 | Versão inicial: só driver `log` (OTP escrito no log) | `accounts/sms.py` |
| 2 | Gateways externos: **Africa's Talking, Twilio, HTTP genérico**; `SafeGateway` (erros do gateway não rebentam o pedido); comando `sms_test` | `accounts/sms.py`, `sms_test.py` |
| 3 | Driver **`android`** (app SMS Gateway for Android, modo Cloud) | `accounts/sms.py` |
| 4 | Correcção do **erro 403** (a protecção do serviço recusava o `User-Agent` do Python) | `accounts/sms.py` |
| 5 | `sms_test` mostra erros legíveis (401, 403, sem ligação) | `sms_test.py` |
| 6 | Envio em **segundo plano**, `priority 100`, `ttl 300`, sem relatório de entrega (menos atraso) | `accounts/sms.py` |
| 7 | **Sistema próprio `outbox`**: modelos, migração `0002`, API do telemóvel, driver | `models.py`, `sms_api.py`, `urls.py`, `sms.py`, migração |
| 8 | Ecrã **Admin → SMS (telemóveis)** e entrada de menu; acções auditadas | `backoffice/*`, `sms.html`, `aurora.py` |
| 9 | Programa do telemóvel e arranque automático (Termux) | `telemovel/*` |
| 10 | Comandos de recuperação: `admin_reset`, `sms_device_new`, `gerar_chaves` | `management/commands/*` |
| 11 | Guias: `GUIA-TELEMOVEL-SMS.html`, `CHECKLIST-CPANEL.html`, este documento | — |

### Alterações ao projecto feitas na mesma altura (relacionadas com a instalação)
- **Apagar utilizadores** (super-admin, em Clientes/Perfis): `core/erasure.py`, `backoffice/views.py` (`user_delete`), `templates/admin/clients.html`, `profiles.html`. Contas banidas e administradores não se apagam; fica na auditoria.
- **Ficheiros do PWA na raiz** (`sw.js`, `manifest.json`, `offline.html`): `core/views_public.py`, `core/urls.py`.
- **CSS do admin sem estilo**: correr `collectstatic --noinput` + Restart; confirmar que não há pasta `static` na raiz do subdomínio.
- **Palavra-passe do admin**: `admin_reset` ou `changepassword`; `ADMIN_PASSWORD` só vale na criação da conta (comando `seed`).

---

## 17. Limites conhecidos e evolução

- O telemóvel é o **ponto único de falha** (bateria, rede, operadora). Mitigação: segundo telemóvel.
- O remetente é o **número do SIM**, não um nome ("Aurora").
- **Sem relatório de entrega** da operadora: sabe-se que o telemóvel enviou, não que foi entregue.
- Operadoras podem bloquear SIMs com envios automáticos em volume.
- Para crescer: mudar `AURORA_SMS_DRIVER` para um gateway profissional (`twilio`, `africastalking`, `http`); o resto do código não muda.
- Ideias futuras: alerta por email quando todos os telemóveis ficarem offline mais de 5 minutos; relatório diário de envios; limite de pedidos de código por IP.
