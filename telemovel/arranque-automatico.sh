#!/data/data/com.termux/files/usr/bin/sh
# Copie este ficheiro para ~/.termux/boot/aurora-sms.sh  (precisa da app Termux:Boot)
termux-wake-lock
cd "$HOME"
while true; do
  python "$HOME/telemovel_sms.py" >> "$HOME/aurora_sms.log" 2>&1
  sleep 5
done
