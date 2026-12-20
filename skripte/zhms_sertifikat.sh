#!/usr/bin/env bash
# Dopuna lanca sertifikata za www.meteo.co.me.
# Server ZHMS-a šalje samo svoj sertifikat, bez međusertifikata, pa Chromium na Linuxu ne može da potvrdi lanac.
# Skripta preuzme međusertifikat sa adrese koju navodi sam sertifikat servera (AIA, "CA Issuers"), potvrdi da je
# potpisan od priznatog korijenskog izdavača i da potpisuje sertifikat servera, i tek onda ga doda u NSS bazu
# korisnika (koju koristi Chromium) kao međusertifikat, bez povjerenja kao korijen. Provjera sertifikata ostaje uključena.
# Ako bilo šta ne uspije, ništa se ne dodaje i posao ide dalje.
set -u
HOST=www.meteo.co.me
ROOTS=/etc/ssl/certs/ca-certificates.crt
t=$(mktemp -d)
echo | timeout 20 openssl s_client -connect "$HOST:443" -servername "$HOST" -showcerts 2>/dev/null > "$t/chain.txt"
awk '/BEGIN CERTIFICATE/{n++} n==1{print} /END CERTIFICATE/ && n==1{exit}' "$t/chain.txt" > "$t/leaf.pem"
if ! openssl x509 -in "$t/leaf.pem" -noout 2>/dev/null; then echo "sertifikat: server nije vratio sertifikat"; exit 0; fi
echo "sertifikat servera: $(openssl x509 -in "$t/leaf.pem" -noout -subject -issuer -enddate | tr '\n' ' ')"
if openssl verify -CAfile "$ROOTS" "$t/leaf.pem" >/dev/null 2>&1; then echo "sertifikat: lanac je već potpun, ništa se ne dodaje"; exit 0; fi
url=$(openssl x509 -in "$t/leaf.pem" -noout -text | grep -o 'CA Issuers - URI:[^ ,]*' | head -1 | sed 's/CA Issuers - URI://')
if [ -z "$url" ]; then echo "sertifikat: nema AIA adrese međusertifikata"; exit 0; fi
echo "međusertifikat: $url"
curl -sS -m 30 -o "$t/inter.raw" "$url" || { echo "sertifikat: preuzimanje nije uspjelo"; exit 0; }
if grep -q "BEGIN CERTIFICATE" "$t/inter.raw"; then cp "$t/inter.raw" "$t/inter.pem"
else openssl x509 -inform DER -in "$t/inter.raw" -out "$t/inter.pem" 2>/dev/null || openssl pkcs7 -inform DER -in "$t/inter.raw" -print_certs -out "$t/inter.pem" 2>/dev/null
fi
if ! openssl verify -CAfile "$ROOTS" "$t/inter.pem" >/dev/null 2>&1; then echo "sertifikat: međusertifikat nije potpisan od priznatog izdavača, ne dodaje se"; exit 0; fi
if ! openssl verify -CAfile "$ROOTS" -untrusted "$t/inter.pem" "$t/leaf.pem" >/dev/null 2>&1; then echo "sertifikat: lanac se ni sa njim ne potvrđuje, ne dodaje se"; exit 0; fi
command -v certutil >/dev/null || sudo apt-get install -y -qq libnss3-tools >/dev/null 2>&1
mkdir -p "$HOME/.pki/nssdb"
[ -f "$HOME/.pki/nssdb/cert9.db" ] || certutil -d "sql:$HOME/.pki/nssdb" -N --empty-password
certutil -d "sql:$HOME/.pki/nssdb" -A -t ",," -n "zhms-medjusertifikat" -i "$t/inter.pem" && echo "sertifikat: međusertifikat dodat ($(openssl x509 -in "$t/inter.pem" -noout -subject))"
cat "$t/inter.pem" > "$t/bundle.pem"; cat "$ROOTS" >> "$t/bundle.pem"
curl -sS -o /dev/null --cacert "$t/bundle.pem" -m 30 -w "sertifikat: provjera sa punim lancem, kod=%{http_code}\n" "https://$HOST/" || true
