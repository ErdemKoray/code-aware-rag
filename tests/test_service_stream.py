import threading

from coderag.service.errors import ServiceError
from coderag.service.stream import AnswerStream, Delta, Failed, Started, Traced
from coderag.service.trace import Trace

START = Started("m", "q", 1, 1, 10)


def test_the_events_come_in_the_order_they_were_handed_over():
    def work(emit):
        emit(START)
        emit(Delta("a"))
        emit(Delta("b"))
        raise ServiceError("generation_failed", "boom")

    stream = AnswerStream(work)

    events = list(stream)
    assert events[:3] == [START, Delta("a"), Delta("b")]
    assert isinstance(events[3], Failed) and events[3].error.code == "generation_failed"


def test_prime_reads_past_the_start_and_leaves_the_events_for_the_reader():
    def work(emit):
        emit(START)
        emit(Delta("a"))
        raise ServiceError("spend_limit", "no")

    stream = AnswerStream(work)

    assert stream.prime() is None  # the first word came
    assert [type(event) for event in stream] == [Started, Delta, Failed]


def test_prime_reads_past_the_trace_too():
    def work(emit):
        emit(START)
        emit(Traced(Trace((), 10, 1, 1, 0, 0, 0)))
        raise ServiceError("spend_limit", "no")

    failure = AnswerStream(work).prime()

    assert isinstance(failure, Failed) and failure.error.code == "spend_limit"


def test_prime_returns_a_failure_that_came_before_the_first_word():
    def work(emit):
        emit(START)
        raise ServiceError("spend_limit", "no")

    failure = AnswerStream(work).prime()

    assert isinstance(failure, Failed) and failure.error.code == "spend_limit"


def test_an_unexpected_error_is_named_and_not_explained():
    def work(emit):
        raise RuntimeError("secret detail sk-ant-123")

    (event,) = list(AnswerStream(work))

    assert isinstance(event, Failed) and event.error.code == "internal"
    assert "sk-ant" not in event.error.detail and "secret" not in event.error.detail


def test_a_cancelled_stream_stops_the_worker_at_the_next_piece():
    stopped = threading.Event()
    first = threading.Event()
    resume = threading.Event()

    def work(emit):
        try:
            emit(START)
            first.set()
            resume.wait(5)
            emit(Delta("never taken"))
        finally:
            stopped.set()

    stream = AnswerStream(work)
    first.wait(5)
    stream.cancel()
    resume.set()

    assert stopped.wait(5)
