#!/bin/sh
set -eu
: "${SAKHI_ENV_FILE:?Set SAKHI_ENV_FILE}"
: "${SYNTHETIC_DEMO_PASSWORD:?Set a synthetic demo account password of at least 15 characters}"
[ "${#SYNTHETIC_DEMO_PASSWORD}" -ge 15 ] || { echo 'Demo password too short' >&2; exit 1; }
# Send the password over stdin to the isolated backend, not via process arguments.
printf '%s' "$SYNTHETIC_DEMO_PASSWORD" | docker compose --env-file "$SAKHI_ENV_FILE" -p sakhi-deployment -f docker-compose.deploy.yml exec -T backend python -c '
import http.cookiejar,json,os,sys,uuid
from urllib.request import Request,build_opener,HTTPCookieProcessor
password=sys.stdin.read()
jar=http.cookiejar.CookieJar()
client=build_opener(HTTPCookieProcessor(jar))
origin=os.environ["AUTH_ALLOWED_ORIGINS"]
def call(method,path,payload,headers):
 request=Request("http://127.0.0.1:8000"+path,data=json.dumps(payload).encode(),headers={"Content-Type":"application/json",**headers},method=method)
 with client.open(request,timeout=15) as response: return json.load(response)
credentials={"email":"demo@example.test","password":password}
call("POST","/api/v1/auth/register",credentials,{"Origin":origin,"Idempotency-Key":str(uuid.uuid4())})
session=call("POST","/api/v1/auth/login",credentials,{"Origin":origin})
for start,end in [("2020-01-01","2020-01-05"),("2020-01-29","2020-02-02"),("2020-02-26","2020-03-01")]:
 headers={"Origin":origin,"X-CSRF-Token":session["csrf_token"],"Idempotency-Key":str(uuid.uuid4()),"Cookie":"; ".join(c.name+"="+c.value for c in jar)}
 record=call("POST","/api/v1/periods",{"date":start,"timezone":"UTC"},headers)
 headers["Idempotency-Key"]=str(uuid.uuid4())
 call("PUT","/api/v1/periods/"+record["id"]+"/end",{"date":end},headers)
print("Synthetic account and three synthetic periods created")
'
