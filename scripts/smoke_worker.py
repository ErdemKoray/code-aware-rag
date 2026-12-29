"""Stands in for `rag worker` in the smoke test (S24): the same worker with the fake embedder, so
jobs run with no key and nothing is sent. Run inside a container of the stack:

    python /app/smoke/smoke_worker.py meet|hang|drain

- meet: three jobs must be embedding at the same time before any of them goes on.
- hang: the second group of chunks never returns, so the container can be killed in mid-job.
- drain: run what is waiting, the job of a dead holder included.

It ends when no job is queued or running. It writes made-up vectors, so it refuses to run unless
VOYAGE_MODEL is `smoke`, the name the smoke test's collections are made with.
"""

import sys
import threading
import time

from coderag.config import Settings
from coderag.embed.fake import FakeEmbedder
from coderag.service.queue import Queue
from coderag.service.worker import Worker

LEASE_SECONDS = 5.0  # short, so the test need not wait a minute for a dead holder
LIMIT_SECONDS = 300


def main(mode: str) -> int:
    settings = Settings()
    if settings.voyage_model != "smoke":
        print("made-up vectors only go into a smoke index (VOYAGE_MODEL=smoke)", file=sys.stderr)
        return 2
    meeting = threading.Barrier(3, timeout=60)

    class Fake(FakeEmbedder):
        calls_made = 0

        def embed_documents(self, texts):
            self.calls_made += 1
            if mode == "meet" and self.calls_made == 1:
                meeting.wait()
            if mode == "hang" and self.calls_made == 2:
                threading.Event().wait()
            return super().embed_documents(texts)

    queue = Queue.from_settings(settings, lease_seconds=LEASE_SECONDS)
    worker = Worker(
        settings,
        lambda of: Fake(of.embedding_dim, of.voyage_model),
        queue=queue,
        heartbeat_seconds=1.0,
    )
    stop = threading.Event()
    running = threading.Thread(target=worker.run, args=(stop,), daemon=True)
    running.start()
    deadline = time.monotonic() + LIMIT_SECONDS
    while time.monotonic() < deadline:
        time.sleep(1)
        if not any(job.state in ("queued", "running") for job in queue.listed(limit=100)):
            stop.set()
            running.join(timeout=60)
            return 0
    print("jobs are still waiting", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
