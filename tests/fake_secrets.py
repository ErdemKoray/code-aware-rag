"""Made-up secrets, and files that hold them (S26).

The values are put together here from pieces, so that no file of this repository looks as if it held
a key: a scanner that reads the repository would be right to complain. FILES is a small repository;
SECRETS is every value that must never leave it.
"""

P = "hunter2-"  # every made-up password starts with it, so a leak is easy to search for

AWS_ID = "AKIA" + "QX7TESTFAKE00001"
AWS_KEY = "wJalrFAKE" + "FAKEutnFEMIbPxRfiCYzEXAMPLEKEY1"
GITHUB = "gh" + "p_" + "FaKe0123456789abcdefFaKe0123456789ab"
STRIPE = "sk_" + "live_" + "FaKe0123456789abcdef"
SLACK = "xox" + "b-" + "0123456789-FaKeFaKeFaKe"
GOOGLE = "AI" + "za" + "FaKe0123456789abcdefFaKe0123456789a"
JWT = "ey" + "JhbGciOiJIUzI1NiJ9." + "ey" + "JzdWIiOiJmYWtlIn0." + "FaKeSignature0123456789"
KEY_LINES = (
    "MIIEfakefakefakefakefakefakefakefake01",
    "fakefakefakefakefakefakefakefakefake02",
    "ZmFrZQ==",
)


def private_key(kind: str = "RSA PRIVATE KEY", indent: str = "") -> str:
    lines = [f"-----BEGIN {kind}-----", *KEY_LINES, f"-----END {kind}-----"]
    return "\n".join(indent + line for line in lines)


FILES: dict[str, str] = {
    "api/appsettings.json": f"""{{
  "ConnectionStrings": {{
    "Shop": "Server=db;Database=shop;User Id=sa;Password={P}sql;Encrypt=true",
    "Bus": "Endpoint=sb://shop.example;SharedAccessKeyName=root;SharedAccessKey={P}bus="
  }},
  "Jwt": {{ "Issuer": "shop", "SigningKey": "{P}jwt" }},
  "Smtp": {{ "Host": "mail", "Port": 25, "Password": 90210777 }},
  "Payment": {{ "Stripe": "{STRIPE}" }},
  "AllowedHosts": "*"
}}
""",
    "docker-compose.yml": f"""services:
  db:
    image: postgres:17
    environment:
      POSTGRES_USER: shop
      POSTGRES_PASSWORD: {P}compose
      PGDATA: /data
  api:
    environment:
      - DB_PASSWORD={P}list
      - DATABASE_URL=postgresql://shop:{P}url@db:5432/shop
      - API_TOKEN=${{API_TOKEN:-{P}default}}
      - OTHER_TOKEN=${{OTHER_TOKEN}}
secrets:
  db_password:
    file: ./db_password.txt
""",
    ".github/workflows/ci.yml": f"""on: push
jobs:
  test:
    env:
      GITHUB_TOKEN: ${{{{ secrets.GITHUB_TOKEN }}}}
      NPM_TOKEN: {P}npm
    steps:
      - run: curl -u deploy:{P}curl https://example.com
      - run: ./deploy --password {P}flag --region eu
      - run: git clone https://{GITHUB}@github.com/shop/shop
""",
    "deploy/secret.yaml": f"""apiVersion: v1
kind: Secret
metadata:
  name: shop
data:
  first: aHVudGVyMi1iYXNlNjQ=
stringData:
  second: {P}string
---
kind: Deployment
spec:
  env:
    - name: DB_PASSWORD
      value: "{P}env"
    - name: LOG_LEVEL
      value: debug
    - name: OTHER_PASSWORD
      valueFrom: {{ secretKeyRef: {{ name: shop, key: second }} }}
""",
    "deploy/values.yaml": f"""tls:
  privateKey: |
{private_key(indent="    ")}
  replicas: 2
passwords:
  - {P}first
  - {P}second
credentials:
  username: shop
  value: >-
    {P}folded
    {P}more
""",
    "config/app.toml": f"""[aws]
region = "eu-west-1"
access_key_id = "{AWS_ID}"
secret_access_key = "{AWS_KEY}"  # rotated
""",
    "config/app.properties": f"db.user=shop\ndb.password={P}prop\n# old.password={P}old\n",
    "web/Dockerfile": f"FROM node:22\nENV API_KEY {P}docker\nARG NPM_TOKEN={P}arg\n",
    "web/src/client.ts": f"""const apiKey: string = "{P}ts";
const map = {{ clientSecret: '{P}object', label: "Password" }};
const token = await getToken("refresh");
if (kind === "token") next("(");
const google = "{GOOGLE}";
""",
    "api/Mail.cs": f"""class Mail {{
    private const string SmtpPassword = "{P}cs";
    string conn = "Host=db;Username=x;Password={P}conn;";
    string Read(string password) => password.Trim();
}}
""",
    "legacy/config.php": f"""<?php
define('DB_PASSWORD', '{P}define');
$settings = ['password' => '{P}php', 'user' => 'shop'];
$pw = getenv("DB_PASSWORD");
""",
    "gateway/main.go": f"""package main

var apiToken string = "{P}go-token"

func sign() string {{ return "Bearer {JWT}" }}
""",
    "jobs/run.rb": f'client.password = "{P}rb"\nputs password\n',
    "tools/run.py": f'SLACK = "{SLACK}"\npassword: str = "{P}py"\ntoken = make_token()\n',
    "db/users.sql": f"CREATE USER shop WITH PASSWORD '{P}sqluser';\nSELECT password FROM users;\n",
    "web/web.config": f'<add key="ApiSecret" value="{P}xml"/>\n<password>{P}element</password>\n',
    "Makefile": f"deploy:\n\tTOKEN={P}make ./deploy\n",
    "docs/setup.md": f"# Setup\n\nThe password is asked for.\n\n```yaml\npassword: {P}doc\n```\n",
}

SECRETS: tuple[str, ...] = (
    *(P + name for name in (
        "sql bus jwt compose list url default npm curl flag string env first second folded "
        "more prop old docker arg ts object cs conn define php go-token rb py sqluser xml element "
        "make doc"
    ).split()),
    "90210777", "aHVudGVyMi1iYXNlNjQ=",
    AWS_ID, AWS_KEY, GITHUB, STRIPE, SLACK, GOOGLE, JWT, *KEY_LINES,
)  # fmt: skip
