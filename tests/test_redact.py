import json

import pytest
from fake_secrets import FILES, KEY_LINES, SECRETS, P, private_key

from coderag.redact import MASK, is_secret_name, mask


def masked(text: str, path: str) -> str:
    result = mask(text.encode(), path)
    assert result.safe
    return result.source.decode()


@pytest.mark.parametrize("path", FILES)
def test_no_secret_is_left_and_no_line_moves(path: str) -> None:
    text = FILES[path]
    result = mask(text.encode(), path)
    after = result.source.decode()

    assert result.safe and result.count
    assert P not in after
    assert [secret for secret in SECRETS if secret in after] == []
    assert after.count("\n") == text.count("\n")
    changed = [(a, b) for a, b in zip(text.split("\n"), after.split("\n"), strict=True) if a != b]
    assert all(MASK in b for _, b in changed)
    assert mask(result.source, path).source == result.source  # a second time changes nothing


def test_every_made_up_secret_is_in_a_file() -> None:
    together = "\n".join(FILES.values())
    assert [secret for secret in SECRETS if secret not in together] == []


def test_what_is_not_secret_stays() -> None:
    compose = masked(FILES["docker-compose.yml"], "docker-compose.yml")
    assert "POSTGRES_USER: shop" in compose and "PGDATA: /data" in compose
    assert f"postgresql://shop:{MASK}@db:5432/shop" in compose
    assert "OTHER_TOKEN=${OTHER_TOKEN}" in compose and "file: ./db_password.txt" in compose
    settings = json.loads(masked(FILES["api/appsettings.json"], "api/appsettings.json"))
    assert settings["ConnectionStrings"]["Shop"] == (
        f"Server=db;Database=shop;User Id=sa;Password={MASK};Encrypt=true"
    )
    assert settings["Smtp"] == {"Host": "mail", "Port": 25, "Password": MASK}
    assert settings["AllowedHosts"] == "*"
    workflow = masked(FILES[".github/workflows/ci.yml"], ".github/workflows/ci.yml")
    assert "GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}" in workflow and "--region eu" in workflow
    secret = masked(FILES["deploy/secret.yaml"], "deploy/secret.yaml")
    assert "value: debug" in secret and "secretKeyRef: { name: shop, key: second }" in secret


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("a.py", "token = parser.next()\nif token == '(':\n    password = read(password)\n"),
        (
            "a.cs",
            "var token = Request.Headers[name];\nTask Run(CancellationToken token = default);\n",
        ),
        ("a.ts", 'type User = { password: string; token?: string };\n<input type="password" />;\n'),
        ("a.go", 'if tok.Kind == "ident" { password := os.Getenv("DB_PASSWORD") }\n'),
        ("a.py", 'if "-----BEGIN PRIVATE KEY-----" in text:\n    raise ValueError("a key")\n'),
        ("a.yaml", "password: ${DB_PASSWORD}\ntoken: '{{ .Values.token }}'\nmax_tokens: 500\n"),
        (
            "a.yaml",
            "secretName: shop-tls\nkeyboard: qwerty\nimage: localhost:5000/shop@sha256:ab\n",
        ),
        ("a.json", '{"tokenizer": "bpe", "passwordRules": {"length": 8}, "secret": null}\n'),
        ("a.yml", "permissions:\n  id-token: write\n  contents: read\n"),
        ("a.py", "data = {'password': 'x'}['password']\n".replace("'x'", "secret_of(user)")),
        ("a.py", 'assert "Confirm Password: " in out\nassert "call" in out\n'),
        ("a.py", '"""Uses `x`."""\nself.password = password\n"""And `y`."""\n'),
        ("a.md", "password = hash_password(raw)\nlogin(user=user, password=password)\n"),
        ("a.md", "Token: what you get from the service.\n\nAsk for a password.\n"),
        ("a.sql", "SELECT password, token FROM users WHERE password = @password;\n"),
        ("a.ts", 'const url = "http://localhost:3000/x?mail=a@b.example";\n'),
    ],
)
def test_code_that_only_speaks_of_secrets_is_not_touched(path: str, text: str) -> None:
    assert mask(text.encode(), path).source.decode() == text


def test_names_that_are_secret() -> None:
    for name in (
        "password DB_PASSWORD dbPass clientSecret apiKey API-KEY x-api-key accessToken secret2 "
        "aws_access_key_id PRIVATE_KEY_BASE64 spring.datasource.password APIKey"
    ).split():
        assert is_secret_name(name), name
    for (
        name
    ) in "tokenizer compass passenger secretName token_url max_tokens key keyId user".split():
        assert not is_secret_name(name), name


def test_what_cannot_be_masked_is_not_safe() -> None:
    cut = private_key().split("-----END")[0].split("ZmFr")[0].rstrip()
    assert not mask(f"{cut}_and_more_of_it\n".encode(), "server.txt").safe
    # not YAML, and nothing says where the value ends
    assert not mask(b"a: {{ if }\npassword: |\n  one\n  two\n b: [\n", "values.yaml").safe
    assert mask(b"a: {{ if }\nname: |\n  one\n b: [\n", "values.yaml").safe


def test_a_value_does_not_reach_the_next_line() -> None:
    after = masked('class In:\n    apiKey = "header-key"\n    http = "http"\n', "a.py")
    assert after == f'class In:\n    apiKey = "{MASK}"\n    http = "http"\n'
    three = masked('password = """one\ntwo"""\nname = "x"\n', "a.py")
    assert three == f'password = """{MASK}\n{MASK}"""\nname = "x"\n'


def test_a_secret_name_with_nothing_behind_it_in_a_text() -> None:
    for text in ('print("password = ", x)\n', 'say("the token =  ")\n'):
        assert masked(text, "a.py") == text


KEY = private_key("EC PRIVATE KEY")
HEADER = KEY.split("\n")[0]
CUT = KEY.split("-----END")[0]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (f"a = 1\n{KEY}\n", "\nb = two\n"),
        (f"a = 1\n{CUT}", "b = two\n"),  # the last line is missing
        (f'const KEY = "{CUT}".replace(/x/, "");'.replace("\n", "\\n"), "\nconst b = two;\n"),
        ("\n".join(f'  "{line}\\n" +' for line in KEY.split("\n")), '\n  "";\nb = two;\n'),
        (private_key(indent="    # ") + "\n", "b = two\n"),
        (KEY.replace(HEADER, f"{HEADER}\nProc-Type: 4,ENCRYPTED\nDEK-Info: AES,0A1B2C\n"), "\nb\n"),
        ("-----BEGIN PRIVATE KEY-----\nc2hvcnQ=\nbGluZXM=\n-----END PRIVATE KEY-----", "\nb\n"),
        (KEY.replace("\n", "\r\n"), "\r\nb = two\r\n"),
    ],
)
def test_only_the_key_is_taken_out_of_a_file(before: str, after: str) -> None:
    for path in ("a.ts", "a.py", "a.txt"):
        result = mask((before + after).encode(), path)
        text = result.source.decode()
        assert result.safe and result.count
        assert not any(part in text for part in (*KEY_LINES, "c2hvcnQ", "bGluZXM", "0A1B2C"))
        assert text.endswith(after) and text.count("\n") == (before + after).count("\n")
        assert mask(result.source, path).source == result.source


@pytest.mark.parametrize(
    "text",
    [
        f'<TextArea placeholder=\'{{"key": "{HEADER}…"}}\'\n  autoComplete="off" />\n',
        f'body = key.replace("{HEADER}", "").replace("-----END EC PRIVATE KEY-----", "")\n',
        f"pem = `{HEADER}\\n${{body}}\\n-----END EC PRIVATE KEY-----`;\n",
    ],
)
def test_code_around_the_header_of_a_key_stays(text: str) -> None:
    assert masked(text, "a.tsx") == text


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("a.py", 'url = f"{base}?token={quote(x)}&page=1"\n'),
        ("a.py", "say(f\"password_hash={'set' if pw else 'NULL'}\")\n"),
        ("a.py", 'h = f\'token={env["DB_TOKEN"]} {get("X-Api-Key")}\'\n'),
        ("a.py", 'dsn = f"postgresql://{user}:{quote(pw, safe=str())}@{host}/{name}"\n'),
        ("a.cs", 'var u = $"&page=1&apikey={Uri.EscapeDataString(apiKey)}";\n'),
        ("a.ts", "const u = `/x?token=${encodeURIComponent(token)}&page=1`;\n"),
        ("a.yml", 'db: "Host=db;Password=${DB_PASSWORD:?Set DB_PASSWORD in .env}"\n'),
        ("a.tsx", '<input type="password" autoComplete="off" />\n'),
        ("a.tsx", '<label htmlFor="password" className="block text-sm">\n'),
    ],
)
def test_code_inside_a_text_is_no_secret(path: str, text: str) -> None:
    assert masked(text, path) == text


@pytest.mark.parametrize(
    ("path", "text", "expected"),
    [
        ("a.py", 'f"?token=SECRET{quote(x)}&b=1"', 'f"?token=MASK{quote(x)}&b=1"'),
        ("a.py", 'f"?token={quote(x)}SECRET&b=1"', 'f"?token={quote(x)}MASK&b=1"'),
        ("a.py", "f\"?token={a['k']}SECRET&b=1\"", "f\"?token={a['k']}MASK&b=1\""),
        ("a.py", "f\"?token={x or 'SECRET'}\"", "f\"?token={x or 'MASK'}\""),
        ("a.py", "f\"?token={quote('SECRET')}\"", "f\"?token={quote('MASK')}\""),
        ("a.py", "f\"{dial('Host=a;Password=SECRET')}\"", "f\"{dial('Host=a;Password=MASK')}\""),
        ("a.py", "f\"{get(password='SECRET')}\"", "f\"{get(password='MASK')}\""),
        ("a.py", 'f"pg://u:SECRET@{host}"', 'f"pg://u:MASK@{host}"'),
        ("a.py", '"?token={SECRET!}"', '"?token=MASK"'),  # no f: the braces are text
        ("a.ts", '"?token=${!SECRET}"', '"?token=MASK"'),
        ("a.ts", "`?token=SECRET${x}`", "`?token=MASK${x}`"),
        ("a.cs", '$"Password=SECRET;User={F(u)}"', '$"Password=MASK;User={F(u)}"'),
        ("a.yml", "token: ${T:-SECRET}", "token: ${T:-MASK}"),
        ("a.yml", "u: ${U:-pg://u:SECRET@db/x}", "u: ${U:-pg://u:MASK@db/x}"),
        ("a.yml", 'db: "Host=x;Password=${P:-SECRET one}"', 'db: "Host=x;Password=${P:-MASK}"'),
        (
            "a.html",
            '<input name="password" value="SECRET">',
            '<input name="password" value="MASK">',
        ),
        ("a.json", '{"password": "{SECRET}x"}', '{"password": "MASK"}'),
    ],
)
def test_a_secret_beside_or_inside_code_is_taken_out(path: str, text: str, expected: str) -> None:
    secret = f"{P}x9"
    after = masked(text.replace("SECRET", secret), path)
    assert secret not in after
    assert after == expected.replace("MASK", MASK)


def test_a_private_key_in_one_string() -> None:
    line = '"key": "' + private_key().replace("\n", "\\n") + '"'
    after = masked("{" + line + "}", "key.json")
    assert not any(part in after for part in KEY_LINES)
    json.loads(after)


@pytest.mark.parametrize(
    "source",
    [b"", b"\n", b"\xff\xfe\x00 password=\x80abc", b"password: \n", b"password=", b"[[[{{{ token:"],
)
def test_any_bytes_can_be_masked(source: bytes) -> None:
    for path in ("a.yaml", "a.json", "a.py", "a", "a.env"):
        assert mask(source, path).source.count(b"\n") == source.count(b"\n")
