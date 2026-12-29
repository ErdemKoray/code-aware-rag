"""A worker as a process of its own, to be killed by a test (S24). Run as
`python tests/worker_process.py <log>`: its embedder writes how many texts each call had into the
log, and the second call never returns."""

import sys
import time
from pathlib import Path

from job_helpers import Counting

from coderag.config import Settings
from coderag.service.queue import Queue
from coderag.service.worker import Worker


class Hanging(Counting):
    def __init__(self, log: Path) -> None:
        super().__init__()
        self.log = log
        self.calls_made = 0

    def embed_documents(self, texts):
        self.calls_made += 1
        if self.calls_made > 1:
            with self.log.open("a", encoding="utf-8") as file:
                file.write("hanging\n")
            time.sleep(120)
        with self.log.open("a", encoding="utf-8") as file:
            file.write(f"{len(texts)}\n")
        return super().embed_documents(texts)


if __name__ == "__main__":
    settings = Settings(_env_file=None)
    embedder = Hanging(Path(sys.argv[1]))
    queue = Queue.from_settings(settings, lease_seconds=2.0)
    Worker(settings, lambda _: embedder, queue=queue, heartbeat_seconds=0.2).run_one()
