"""Exact concept lookup with bounded batches and an optional in-memory LRU cache."""

from collections import OrderedDict
from threading import RLock
from collections.abc import Iterable

from shared.vocabulary.models import Concept
from shared.vocabulary.vocabulary_repository import VocabularyRepository


class ConceptLookup:
    """Provide exact code/ID lookup without materializing vocabulary tables."""

    def __init__(
        self,
        repository: VocabularyRepository,
        *,
        batch_size: int | None = None,
        cache_enabled: bool = True,
        cache_size: int = 10000,
    ) -> None:
        resolved_batch_size = repository.batch_size if batch_size is None else batch_size
        if (
            not isinstance(resolved_batch_size, int)
            or isinstance(resolved_batch_size, bool)
            or resolved_batch_size < 1
        ):
            raise ValueError("batch_size must be a positive integer")
        if not isinstance(cache_size, int) or isinstance(cache_size, bool) or cache_size < 1:
            raise ValueError("cache_size must be a positive integer")
        self.repository = repository
        self.batch_size = resolved_batch_size
        self.cache_enabled = cache_enabled
        self.cache_size = cache_size
        self._by_id: OrderedDict[tuple[str | None, int], Concept | None] = OrderedDict()
        self._by_code: OrderedDict[tuple[str, str], tuple[Concept, ...]] = OrderedDict()
        self._lock = RLock()

    def lookup_by_id(
        self,
        concept_id: int,
        vocabulary_id: str | None = None,
    ) -> Concept | None:
        return self.lookup_by_ids([concept_id], vocabulary_id=vocabulary_id)[concept_id]

    def lookup_by_ids(
        self,
        concept_ids: Iterable[int],
        vocabulary_id: str | None = None,
    ) -> dict[int, Concept | None]:
        ids = list(dict.fromkeys(self.repository._validate_concept_id(value) for value in concept_ids))
        if not ids:
            return {}

        cached: dict[int, Concept | None] = {}
        missing: list[int] = []
        if self.cache_enabled:
            with self._lock:
                for concept_id in ids:
                    key = (vocabulary_id, concept_id)
                    if key in self._by_id:
                        self._by_id.move_to_end(key)
                        cached[concept_id] = self._by_id[key]
                    else:
                        missing.append(concept_id)
        else:
            missing = ids

        found: dict[int, Concept] = {}
        for offset in range(0, len(missing), self.batch_size):
            batch = missing[offset : offset + self.batch_size]
            found.update(self.repository.lookup_concepts_by_ids(batch))

        results = dict(cached)
        for concept_id in missing:
            concept = found.get(concept_id)
            if concept is not None and vocabulary_id is not None:
                if concept.vocabulary_id != vocabulary_id:
                    concept = None
            results[concept_id] = concept
            if self.cache_enabled:
                self._put_id((vocabulary_id, concept_id), concept)
        return results

    def lookup_by_code(
        self,
        vocabulary_id: str,
        concept_code: str,
    ) -> tuple[Concept, ...]:
        return self.lookup_by_codes(vocabulary_id, [concept_code])[concept_code]

    def lookup_by_codes(
        self,
        vocabulary_id: str,
        concept_codes: Iterable[str],
    ) -> dict[str, tuple[Concept, ...]]:
        if not vocabulary_id:
            raise ValueError("vocabulary_id must not be empty")
        codes = list(dict.fromkeys(self.repository._validate_code(value) for value in concept_codes))
        if not codes:
            return {}

        results: dict[str, tuple[Concept, ...]] = {}
        missing: list[str] = []
        if self.cache_enabled:
            with self._lock:
                for code in codes:
                    key = (vocabulary_id, code)
                    if key in self._by_code:
                        self._by_code.move_to_end(key)
                        results[code] = self._by_code[key]
                    else:
                        missing.append(code)
        else:
            missing = codes

        for offset in range(0, len(missing), self.batch_size):
            batch = missing[offset : offset + self.batch_size]
            batch_results = self.repository.lookup_concepts_by_codes(vocabulary_id, batch)
            for code in batch:
                concepts = batch_results[code]
                results[code] = concepts
                if self.cache_enabled:
                    self._put_code((vocabulary_id, code), concepts)
        return results

    def _put_id(self, key: tuple[str | None, int], value: Concept | None) -> None:
        with self._lock:
            self._by_id[key] = value
            self._by_id.move_to_end(key)
            while len(self._by_id) > self.cache_size:
                self._by_id.popitem(last=False)

    def _put_code(self, key: tuple[str, str], value: tuple[Concept, ...]) -> None:
        with self._lock:
            self._by_code[key] = value
            self._by_code.move_to_end(key)
            while len(self._by_code) > self.cache_size:
                self._by_code.popitem(last=False)
