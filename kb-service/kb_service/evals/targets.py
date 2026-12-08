"""Where the evals send questions: the running service over HTTP, or an answerer built here.

Both are callables from a question to an Observation, so the runner and the scoring don't
care which one is used.
"""

import json
import time
import urllib.error
import urllib.request
from typing import Callable

from kb_service.evals.scoring import AGENT_WAIT_SECONDS, Observation
from kb_service.interfaces import Answerer, ScoredVectorIndex

Target = Callable[[str], Observation]


class HttpTarget:
    """Asks the deployed service, the same way the voice agent does. It can't see distances."""

    def __init__(self, base_url: str, api_key: str, timeout: float = AGENT_WAIT_SECONDS + 5):
        self._url = base_url.rstrip("/") + "/answer"
        self._api_key = api_key
        self._timeout = timeout

    def __call__(self, question: str) -> Observation:
        request = urllib.request.Request(
            self._url,
            data=json.dumps({"question": question}).encode(),
            headers={"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        started = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                body = json.load(response)
        except urllib.error.HTTPError as error:
            return Observation(False, "", time.monotonic() - started, error=f"HTTP {error.code}")
        except (urllib.error.URLError, TimeoutError) as error:
            return Observation(False, "", time.monotonic() - started, error=type(error).__name__)
        return Observation(bool(body["found"]), body.get("text", ""), time.monotonic() - started)


class RecordingIndex:
    """Passes everything through to the index, keeping the distances of the last search."""

    def __init__(self, index: ScoredVectorIndex):
        self._index = index
        self.last_distances: tuple[float, ...] = ()

    def fingerprints(self) -> dict[str, str]:
        return self._index.fingerprints()

    def replace_document(self, document_id, fingerprint, chunks, vectors) -> None:
        self._index.replace_document(document_id, fingerprint, chunks, vectors)

    def delete_documents(self, document_ids) -> None:
        self._index.delete_documents(document_ids)

    def search(self, vector: list[float], limit: int) -> list[str]:
        results = self._index.search_with_distances(vector, limit)
        self.last_distances = tuple(distance for _, distance in results)
        return [content for content, _ in results]


class DirectTarget:
    """Asks an answerer in this process, whose index is wrapped in a RecordingIndex."""

    def __init__(self, answerer: Answerer, index: RecordingIndex):
        self._answerer = answerer
        self._index = index

    def __call__(self, question: str) -> Observation:
        self._index.last_distances = ()
        started = time.monotonic()
        try:
            answer = self._answerer.answer(question)
        except Exception as error:
            return Observation(False, "", time.monotonic() - started, self._index.last_distances, type(error).__name__)
        return Observation(answer.found, answer.text, time.monotonic() - started, self._index.last_distances)
