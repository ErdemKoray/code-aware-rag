import pytest
from pydantic import ValidationError

from coderag.config import MissingSettingError, Settings, require


def test_settings_reads_api_key_from_env(monkeypatch):
    monkeypatch.setenv("VOYAGE_API_KEY", "test-key")

    settings = Settings(_env_file=None)

    assert settings.voyage_api_key is not None
    assert settings.voyage_api_key.get_secret_value() == "test-key"


def test_empty_api_key_is_treated_as_missing(monkeypatch):
    monkeypatch.setenv("VOYAGE_API_KEY", "")

    settings = Settings(_env_file=None)

    assert settings.voyage_api_key is None


def test_require_fails_with_clear_message_when_key_missing(monkeypatch):
    monkeypatch.delenv("VOYAGE_API_KEY", raising=False)

    settings = Settings(_env_file=None)

    with pytest.raises(MissingSettingError, match="VOYAGE_API_KEY"):
        require(settings.voyage_api_key, "VOYAGE_API_KEY")


def test_max_file_size_bytes_defaults_to_500_000(monkeypatch):
    monkeypatch.delenv("MAX_FILE_SIZE_BYTES", raising=False)

    settings = Settings(_env_file=None)

    assert settings.max_file_size_bytes == 500_000


def test_max_file_size_bytes_can_be_overridden_from_env(monkeypatch):
    monkeypatch.setenv("MAX_FILE_SIZE_BYTES", "1234")

    settings = Settings(_env_file=None)

    assert settings.max_file_size_bytes == 1234


@pytest.mark.parametrize("value", ["0", "-1"])
def test_max_file_size_bytes_must_be_positive(monkeypatch, value):
    monkeypatch.setenv("MAX_FILE_SIZE_BYTES", value)

    with pytest.raises(ValidationError, match="max_file_size_bytes"):
        Settings(_env_file=None)


def test_max_chunk_bytes_defaults_to_4_000(monkeypatch):
    monkeypatch.delenv("MAX_CHUNK_BYTES", raising=False)

    settings = Settings(_env_file=None)

    assert settings.max_chunk_bytes == 4_000


def test_max_chunk_bytes_can_be_overridden_from_env(monkeypatch):
    monkeypatch.setenv("MAX_CHUNK_BYTES", "1234")

    settings = Settings(_env_file=None)

    assert settings.max_chunk_bytes == 1234


@pytest.mark.parametrize("value", ["0", "-1"])
def test_max_chunk_bytes_must_be_positive(monkeypatch, value):
    monkeypatch.setenv("MAX_CHUNK_BYTES", value)

    with pytest.raises(ValidationError, match="max_chunk_bytes"):
        Settings(_env_file=None)


def test_embedding_settings_have_documented_defaults(monkeypatch):
    for name in (
        "VOYAGE_MODEL",
        "EMBEDDING_DIM",
        "VOYAGE_REQUESTS_PER_MINUTE",
        "VOYAGE_TOKENS_PER_MINUTE",
        "VOYAGE_MAX_RETRIES",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.voyage_model == "voyage-4"
    assert settings.embedding_dim == 1024
    # The limits of an account without a payment method, as the service states them.
    assert settings.voyage_requests_per_minute == 3
    assert settings.voyage_tokens_per_minute == 10_000
    assert settings.voyage_max_retries == 6


def test_embedding_settings_can_be_overridden_from_env(monkeypatch):
    monkeypatch.setenv("VOYAGE_MODEL", "voyage-3-large")
    monkeypatch.setenv("EMBEDDING_DIM", "512")
    monkeypatch.setenv("VOYAGE_REQUESTS_PER_MINUTE", "3")
    monkeypatch.setenv("VOYAGE_TOKENS_PER_MINUTE", "10000")
    monkeypatch.setenv("VOYAGE_MAX_RETRIES", "0")

    settings = Settings(_env_file=None)

    assert (settings.voyage_model, settings.embedding_dim) == ("voyage-3-large", 512)
    assert (settings.voyage_requests_per_minute, settings.voyage_tokens_per_minute) == (3, 10_000)
    assert settings.voyage_max_retries == 0


@pytest.mark.parametrize("name", ["EMBEDDING_DIM", "VOYAGE_REQUESTS_PER_MINUTE"])
def test_embedding_numbers_must_be_positive(monkeypatch, name):
    monkeypatch.setenv(name, "0")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_the_api_key_never_shows_in_the_settings_text(monkeypatch):
    monkeypatch.setenv("VOYAGE_API_KEY", "pa-secret-value")

    settings = Settings(_env_file=None)

    assert "pa-secret-value" not in repr(settings)
    assert "pa-secret-value" not in str(settings)


def test_graph_db_path_defaults_to_the_index_folder_and_can_be_set(monkeypatch):
    monkeypatch.delenv("GRAPH_DB_PATH", raising=False)
    monkeypatch.delenv("INDEX_DIR", raising=False)
    assert Settings(_env_file=None).graph_db_path.as_posix() == "data/index/graph.sqlite"

    monkeypatch.setenv("GRAPH_DB_PATH", "elsewhere/g.sqlite")

    assert Settings(_env_file=None).graph_db_path.as_posix() == "elsewhere/g.sqlite"


def test_the_fusion_defaults_are_the_setting_the_sweep_chose(monkeypatch):
    for name in ("RRF_K", "RRF_DENSE_WEIGHT", "RRF_SPARSE_WEIGHT", "RRF_TEST_WEIGHT", "RRF_DEPTH"):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.rrf_k == 10
    assert settings.rrf_dense_weight == 1.0
    assert settings.rrf_sparse_weight == 0.75
    assert settings.rrf_test_weight == 0.8
    assert settings.rrf_depth == 50


def test_the_rerank_defaults_are_the_setting_the_measurement_chose(monkeypatch):
    for name in (
        "RERANK_MODEL",
        "RERANK_ENABLED",
        "RERANK_CANDIDATES",
        "RERANK_DOCUMENT",
        "RERANK_REQUESTS_PER_MINUTE",
        "RERANK_TOKENS_PER_MINUTE",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.rerank_model == "rerank-3"
    assert settings.rerank_enabled is False
    assert settings.rerank_candidates == 50
    assert settings.rerank_document == "embedding"
    assert (settings.rerank_requests_per_minute, settings.rerank_tokens_per_minute) == (
        2_000,
        2_000_000,
    )


def test_an_unknown_rerank_document_is_refused(monkeypatch):
    monkeypatch.setenv("RERANK_DOCUMENT", "summary")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_the_answer_defaults_use_the_small_model_and_keep_the_spend_limited(monkeypatch):
    for name in (
        "ANSWER_MODEL",
        "ANSWER_FINAL_MODEL",
        "ANSWER_MAX_TOKENS",
        "ANSWER_EFFORT",
        "ANSWER_DAILY_LIMIT_USD",
        "ANSWER_MONTHLY_LIMIT_USD",
        "EVAL_DAILY_LIMIT_USD",
        "EVAL_MONTHLY_LIMIT_USD",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.answer_model == "claude-haiku-5-5"
    assert settings.answer_final_model == "claude-sonnet-5-6"
    assert (settings.answer_max_tokens, settings.answer_effort) == (2_000, "low")
    assert (settings.answer_daily_limit_usd, settings.answer_monthly_limit_usd) == (0.5, 5.0)
    assert (settings.eval_daily_limit_usd, settings.eval_monthly_limit_usd) == (1.0, 5.0)


@pytest.mark.parametrize("name", ["ANSWER_DAILY_LIMIT_USD", "EVAL_MONTHLY_LIMIT_USD"])
def test_a_spend_limit_of_zero_is_allowed_and_a_negative_one_is_not(monkeypatch, name):
    monkeypatch.setenv(name, "0")
    assert getattr(Settings(_env_file=None), name.lower()) == 0

    monkeypatch.setenv(name, "-1")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_an_unknown_answer_effort_is_refused(monkeypatch):
    monkeypatch.setenv("ANSWER_EFFORT", "extreme")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_the_service_listens_on_this_machine_only_and_lets_no_origin_in_by_default(monkeypatch):
    for name in (
        "API_HOST",
        "API_PORT",
        "API_CORS_ORIGINS",
        "API_INDEX_MAX_TOKENS",
        "API_INDEX_ENABLED",
        "API_ALLOW_COSTLY_OPTIONS",
        "API_ALLOWED_HOSTS",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert (settings.api_host, settings.api_port) == ("127.0.0.1", 8000)
    assert settings.api_cors_origins == [] and settings.api_index_max_tokens == 100_000
    assert not settings.api_index_enabled and not settings.api_allow_costly_options
    assert settings.api_allowed_hosts == ["127.0.0.1", "localhost", "[::1]"]


@pytest.mark.parametrize(
    ("text", "origins"),
    [
        ("http://localhost:3000", ["http://localhost:3000"]),
        ("http://a.test, http://b.test ,", ["http://a.test", "http://b.test"]),
        ('["http://a.test", "http://b.test"]', ["http://a.test", "http://b.test"]),
    ],
)
def test_the_allowed_origins_come_as_a_comma_separated_list_or_json(monkeypatch, text, origins):
    monkeypatch.setenv("API_CORS_ORIGINS", text)

    assert Settings(_env_file=None).api_cors_origins == origins
