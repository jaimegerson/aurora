#!/usr/bin/env python3
"""Aurora — envio de SMS pelo seu telemóvel Android (Termux + Termux:API).

Este programa corre NO TELEMÓVEL. Pergunta ao seu servidor "há SMS para enviar?",
envia-o pelo cartão SIM com `termux-sms-send` e confirma ao servidor.
Só usa a biblioteca standard do Python. Sem terceiros.

Uso:
  python telemovel_sms.py --configurar    (1.ª vez: pede o endereço do servidor e o token)
  python telemovel_sms.py --teste         (verifica a ligação ao servidor, sem enviar nada)
  python telemovel_sms.py                 (fica a correr e a enviar)
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

CONF = os.path.expanduser('~/.aurora_sms.json')
IDLE = 2.0          # segundos entre perguntas quando não há nada para enviar
SEND_TIMEOUT = 40   # segundos máximos para o telemóvel enviar um SMS


def log(msg):
    print(time.strftime('%H:%M:%S'), msg, flush=True)


def load_conf():
    try:
        with open(CONF, encoding='utf-8') as f:
            c = json.load(f)
    except (OSError, ValueError):
        sys.exit('Ainda não está configurado. Corra:  python telemovel_sms.py --configurar')
    c['url'] = c['url'].rstrip('/')
    return c


def configure():
    print('Endereço do servidor (ex.: https://aurora.dyteffes.co.za)')
    url = input('> ').strip().rstrip('/')
    if not url.startswith('https://'):
        sys.exit('O endereço tem de começar por https://')
    print('Token do telemóvel (copiado do painel de administração → SMS)')
    token = input('> ').strip()
    sim = input('Cartão SIM a usar: 1 ou 2 (Enter = o do sistema) > ').strip()
    conf = {'url': url, 'token': token, 'sim': int(sim) if sim in ('1', '2') else None}
    with open(CONF, 'w', encoding='utf-8') as f:
        json.dump(conf, f)
    os.chmod(CONF, 0o600)
    print('Guardado em', CONF)


def call(conf, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(conf['url'] + path, data=data, method='POST' if body is not None else 'GET', headers={
        'Authorization': 'Bearer ' + conf['token'], 'Content-Type': 'application/json', 'User-Agent': 'AuroraPhone/1.0', 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode() or '{}')


def send_sms(conf, to, text):
    cmd = ['termux-sms-send']
    if conf.get('sim'):
        cmd += ['-s', str(conf['sim'] - 1)]   # termux conta os SIM a partir de 0
    cmd += ['-n', to, text]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=SEND_TIMEOUT)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or f'código {r.returncode}').strip()[:150])


def test(conf):
    try:
        r = call(conf, '/api/sms/proximo/')
    except urllib.error.HTTPError as e:
        sys.exit(f'Servidor respondeu {e.code}. ' + ('Token errado ou telemóvel desactivado.' if e.code == 401 else ''))
    except Exception as e:
        sys.exit(f'Sem ligação ao servidor: {e}')
    print('Ligação OK.', 'Há uma mensagem na fila (será enviada quando correr sem --teste).' if r.get('id') else 'Fila vazia.')


def main():
    if '--configurar' in sys.argv:
        return configure()
    conf = load_conf()
    if '--teste' in sys.argv:
        return test(conf)
    log('A correr. Ctrl+C para parar.')
    wait = IDLE
    while True:
        try:
            m = call(conf, '/api/sms/proximo/')
            wait = IDLE
            if not m.get('id'):
                time.sleep(IDLE)
                continue
            masked = m['to'][:7] + '••••'
            try:
                send_sms(conf, m['to'], m['text'])
                call(conf, f"/api/sms/{m['id']}/feito/", {'ok': True})
                log(f"#{m['id']} enviado para {masked}")
            except Exception as e:  # falha de envio: avisa o servidor, que volta a tentar
                log(f"#{m['id']} FALHOU: {e}")
                try:
                    call(conf, f"/api/sms/{m['id']}/feito/", {'ok': False, 'error': str(e)[:150]})
                except Exception:
                    pass
                time.sleep(3)
        except urllib.error.HTTPError as e:
            log(f'Servidor respondeu {e.code}' + (' (token errado ou telemóvel desactivado)' if e.code == 401 else ''))
            time.sleep(60 if e.code == 401 else 10)
        except KeyboardInterrupt:
            log('Parado.')
            return
        except Exception as e:  # rede em baixo, etc.: espera e tenta de novo, com pausa crescente
            log(f'Sem ligação ({e}). A tentar de novo em {int(wait)}s')
            time.sleep(wait)
            wait = min(wait * 2, 30)


if __name__ == '__main__':
    main()
