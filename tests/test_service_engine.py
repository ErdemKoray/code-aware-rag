import pytest
from service_helpers import index_it, make_engine, service_env

from coderag.generate.base import Usage
from coderag.generate.fake import FakeGenerator
from coderag.generate.ledger import Ledger
from coderag.generate.log import LogRecord
from coderag.service.engine import AskOptions, Engine
from coderag.service.errors import ServiceError
from coderag.service.stream import Delta, Failed, Finished, Started, Traced


@pytest.fixture
def settings(monkeypatch, tmp_path):
    return service_env(monkeypatch, tmp_path)


@pytest.fixture
def engine(settings):
    opened = make_engine(settings)
    yield opened
    opened.close()


@pytest.fixture
def indexed(engine) -> Engine:
    index_it(engine)
    return engine


def code_of(error: pytest.ExceptionInfo[ServiceError]) -> str:
    return error.value.code


def test_before_the_first_index_the_reads_say_there_is_none(engine):
    health = engine.health()
    assert (health.index_exists, health.graph_exists, health.points) == (False, False, 0)
    with pytest.raises(ServiceError) as error:
        engine.search("read_items", limit=3)
    assert code_of(error) == "no_index"
    with pytest.raises(ServiceError) as error:
        engine.symbol("read_items")
    assert code_of(error) == "no_graph"


def test_an_index_job_reports_progress_and_what_it_did(engine):
    result = index_it(engine)

    assert result["dry_run"] is False and result["embedded"] == result["chunks"] > 0
    assert result["graph"] == "created"
    job = engine.jobs.latest()
    assert job is not None and job.done == job.total > 0
    health = engine.health()
    assert health.index_exists and health.points == result["chunks"] and health.graph_exists


def test_a_dry_run_job_changes_nothing(engine, settings):
    result = index_it(engine, dry_run=True)

    assert result["dry_run"] is True and result["to_add"] == result["chunks"]
    assert not settings.graph_db_path.exists() and engine.health().points == 0


def test_a_job_over_the_token_ceiling_fails_with_its_reason(engine):
    engine.settings = engine.settings.model_copy(update={"api_index_max_tokens": 1})
    job = engine.start_index()
    finished = engine.jobs.wait(job.id, timeout=30)

    assert finished is not None and finished.state == "failed"
    assert finished.error is not None and finished.error.code == "index_refused"
    assert engine.health().points == 0


def test_a_request_cannot_raise_the_ceiling(engine):
    engine.settings = engine.settings.model_copy(update={"api_index_max_tokens": 1})

    job = engine.start_index(max_tokens=10**9)

    assert job.options["max_tokens"] == 1
    engine.jobs.wait(job.id, timeout=30)


def test_only_one_job_runs_at_a_time(engine):
    import threading

    gate = threading.Event()
    job = engine.jobs.start({}, lambda _job: (gate.wait(10), {})[1])
    with pytest.raises(ServiceError) as error:
        engine.start_index(dry_run=True)
    assert code_of(error) == "index_busy"
    gate.set()
    engine.jobs.wait(job.id)


def test_search_finds_the_code_in_every_mode(indexed):
    for mode in ("hybrid", "dense", "sparse"):
        hits = indexed.search("read_items", limit=5, mode=mode)
        assert any(item.hit.qualified_name == "read_items" for item in hits), mode


def test_the_context_has_blocks_and_nothing_found_is_an_error(indexed):
    pack = indexed.context("read_items", indexed.context_params(budget=3000))

    assert "app/main.py" in pack.files
    with pytest.raises(ServiceError) as error:
        indexed.context("read_items", indexed.context_params(budget=1))
    assert code_of(error) == "no_results"


def test_the_symbol_has_data_and_the_text_the_cli_prints(indexed):
    found = indexed.symbol("read_items")

    assert [item.symbol.name for item in found.matches] == ["read_items"]
    assert found.text.startswith("1 match for 'read_items'")
    with pytest.raises(ServiceError) as error:
        indexed.symbol("no_such_symbol_anywhere")
    assert code_of(error) == "not_found"


def events_of(stream):
    return list(stream)


def test_an_answer_streams_pieces_then_the_sources(indexed):
    stream = indexed.ask("where is read_items?")

    assert stream.prime() is None
    events = events_of(stream)
    kinds = [type(event) for event in events]
    assert kinds[0] is Started and kinds[-1] is Finished
    assert kinds[1] is Traced
    assert all(kind is Delta for kind in kinds[2:-1]) and len(kinds) > 3
    finished = events[-1]
    assert "".join(event.text for event in events[2:-1]) == finished.answer.text
    assert finished.answer.status == "ANSWERED" and not finished.answer.invalid_citations
    assert any(block.cited for block in finished.blocks)
    assert all(item.valid for item in finished.citations) and finished.citations


def test_the_second_ask_comes_from_the_cache_and_costs_nothing(indexed):
    events_of(indexed.ask("where is read_items?"))

    second = events_of(indexed.ask("where is read_items?"))[-1]
    fresh = events_of(indexed.ask("where is read_items?", AskOptions(use_cache=False)))[-1]

    assert second.answer.from_cache and not fresh.answer.from_cache


def test_the_spend_limit_stops_an_answer_before_the_first_word(settings, monkeypatch):
    engine = make_engine(
        settings.model_copy(update={"answer_daily_limit_usd": 0.01}),
        FakeGenerator(model="claude-haiku-5-5"),
    )
    try:
        index_it(engine)
        Ledger.from_settings(settings).log().append(
            LogRecord("claude-haiku-5-5", "v", "ANSWERED", False, Usage(), 0.05, 0.05, 0, 0, 0)
        )

        stream = engine.ask("where is read_items?")
        failure = stream.prime()

        assert isinstance(failure, Failed) and failure.error.code == "spend_limit"
    finally:
        engine.close()


def test_a_missing_key_fails_before_any_work(settings):
    from coderag.config import MissingSettingError

    def no_key(_settings, _model):
        raise MissingSettingError("ANTHROPIC_API_KEY is not set")

    engine = make_engine(settings)
    engine._generator_factory = no_key
    try:
        with pytest.raises(ServiceError) as error:
            engine.ask("where is read_items?")
        assert code_of(error) == "not_configured"
    finally:
        engine.close()


def test_reads_are_refused_while_an_index_job_writes(indexed):
    indexed._indexing = True
    for call in (
        lambda: indexed.search("read_items", limit=3),
        lambda: indexed.symbol("read_items"),
        lambda: indexed.context("read_items", indexed.context_params()),
    ):
        with pytest.raises(ServiceError) as error:
            call()
        assert code_of(error) == "indexing"
    assert indexed.health().status == "indexing"
    indexed._indexing = False


def test_a_second_process_cannot_open_the_index_while_the_service_holds_it(engine, settings):
    from coderag.service.engine import open_client

    with pytest.raises(ServiceError) as error:
        open_client(settings)
    assert code_of(error) == "index_locked"
