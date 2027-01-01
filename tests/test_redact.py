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
    cut = private_key().split("-----END")[0]
    assert not mask(cut.encode(), "server.txt").safe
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
