import logging

import pytest
from fakes import InMemoryIndex

from kb_service.server import require_keys, warn_if_empty
from kb_service.settings import ConfigError, KnowledgeBase

_HASH = "a" * 64


def _base(name, hashes=(_HASH,)):
    return KnowledgeBase(name, f"{name} org", f"kb_{name}", hashes)


def test_startup_is_refused_when_any_knowledge_base_has_no_key():
    with pytest.raises(ConfigError, match="grad"):
        require_keys([_base("cla"), _base("grad", hashes=())])


def test_startup_goes_ahead_when_every_knowledge_base_has_a_key():
    require_keys([_base("cla"), _base("grad", hashes=("b" * 64,))])


def test_an_empty_knowledge_base_is_warned_about_by_name(caplog):
    full = InMemoryIndex()
    full.replace_document("a.md", "f", ["Some text."], [[1.0, 0.0]])

    with caplog.at_level(logging.WARNING):
        warn_if_empty([(_base("cla"), full), (_base("grad"), InMemoryIndex())])

    assert "grad (table kb_grad) is empty" in caplog.text
    assert "cla" not in caplog.text
