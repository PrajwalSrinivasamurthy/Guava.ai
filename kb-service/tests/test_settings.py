import pytest

from kb_service.settings import ConfigError, Settings

_REQUIRED = {"OPENAI_API_KEY": "sk-secret", "DATABASE_URL": "postgresql://user:pw@localhost/kb"}


def test_defaults_apply_when_only_required_values_are_set():
    settings = Settings.from_env(_REQUIRED)

    assert settings.chat_model == "gpt-4o-mini"
    assert settings.chunk_size == 1200
    assert settings.retrieval_limit == 4


def test_every_missing_required_value_is_reported_at_once():
    with pytest.raises(ConfigError) as error:
        Settings.from_env({})

    assert "OPENAI_API_KEY" in str(error.value)
    assert "DATABASE_URL" in str(error.value)


def test_blank_values_count_as_missing():
    with pytest.raises(ConfigError, match="OPENAI_API_KEY"):
        Settings.from_env({**_REQUIRED, "OPENAI_API_KEY": "   "})


def test_overrides_are_parsed():
    settings = Settings.from_env({
        **_REQUIRED,
        "OPENAI_CHAT_MODEL": "gpt-4o",
        "KB_CHUNK_SIZE": "800",
        "KB_CHUNK_OVERLAP": "100",
        "KB_RETRIEVAL_LIMIT": "6",
        "OPENAI_TIMEOUT_SECONDS": "5.5",
    })

    assert settings.chat_model == "gpt-4o"
    assert (settings.chunk_size, settings.chunk_overlap) == (800, 100)
    assert settings.retrieval_limit == 6
    assert settings.openai_timeout_seconds == 5.5


@pytest.mark.parametrize("raw", ["many", "0", "-3"])
def test_invalid_numbers_name_the_variable(raw):
    with pytest.raises(ConfigError, match="KB_RETRIEVAL_LIMIT"):
        Settings.from_env({**_REQUIRED, "KB_RETRIEVAL_LIMIT": raw})


def test_overlap_must_be_smaller_than_the_chunk_size():
    with pytest.raises(ConfigError, match="KB_CHUNK_OVERLAP"):
        Settings.from_env({**_REQUIRED, "KB_CHUNK_SIZE": "100", "KB_CHUNK_OVERLAP": "100"})


def test_embedding_dimensions_default_and_limit():
    assert Settings.from_env(_REQUIRED).embedding_dimensions == 1536

    with pytest.raises(ConfigError, match="OPENAI_EMBEDDING_DIMENSIONS"):
        Settings.from_env({**_REQUIRED, "OPENAI_EMBEDDING_DIMENSIONS": "3072"})


def test_without_kb_names_there_is_one_knowledge_base_set_up_as_before():
    one, two = "a" * 64, "B" * 64

    base = Settings.from_env({**_REQUIRED, "KB_API_KEY_HASHES": f" {one} , {two} "}).knowledge_base()

    assert (base.organization, base.table) == ("Career Learning Academy", "kb_chunks")
    assert base.key_hashes == (one, "b" * 64)
    assert Settings.from_env(_REQUIRED).knowledge_base().key_hashes == ()
    assert Settings.from_env({**_REQUIRED, "ORGANIZATION_NAME": "Other"}).knowledge_base().organization == "Other"


def test_a_malformed_api_key_hash_is_rejected_without_echoing_it():
    with pytest.raises(ConfigError) as error:
        Settings.from_env({**_REQUIRED, "KB_API_KEY_HASHES": "not-a-hash"})

    assert "KB_API_KEY_HASHES" in str(error.value)
    assert "not-a-hash" not in str(error.value)


_SEVERAL = {
    **_REQUIRED,
    "KB_NAMES": "cla, grad",
    "KB_CLA_ORGANIZATION": "Career Learning Academy",
    "KB_CLA_TABLE": "kb_chunks",
    "KB_CLA_KEY_HASHES": "a" * 64,
    "KB_GRAD_ORGANIZATION": "Texas Tech Graduate School",
    "KB_GRAD_KEY_HASHES": "b" * 64,
}


def test_several_knowledge_bases_are_read_from_kb_names():
    settings = Settings.from_env(_SEVERAL)
    grad = settings.knowledge_base("grad")

    assert [base.name for base in settings.knowledge_bases] == ["cla", "grad"]
    assert settings.knowledge_base("cla").table == "kb_chunks"
    assert (grad.organization, grad.table, grad.key_hashes) == ("Texas Tech Graduate School", "kb_grad", ("b" * 64,))


def test_with_several_knowledge_bases_one_must_be_named():
    settings = Settings.from_env(_SEVERAL)

    with pytest.raises(ConfigError, match="name one"):
        settings.knowledge_base()
    with pytest.raises(ConfigError, match="no knowledge base named 'k12'"):
        settings.knowledge_base("k12")


@pytest.mark.parametrize("change, message", [
    ({"KB_GRAD_ORGANIZATION": ""}, "KB_GRAD_ORGANIZATION is not set"),
    ({"KB_GRAD_TABLE": "kb-grad; drop"}, "KB_GRAD_TABLE must be a plain table name"),
    ({"KB_GRAD_TABLE": "kb_chunks"}, "share a table"),
    ({"KB_GRAD_KEY_HASHES": "a" * 64}, "more than one knowledge base"),
    ({"KB_NAMES": "cla, cla"}, "more than once"),
    ({"KB_NAMES": "cla, grad-school"}, "letters, digits and underscores"),
])
def test_bad_knowledge_base_settings_are_reported(change, message):
    with pytest.raises(ConfigError, match=message):
        Settings.from_env({**_SEVERAL, **change})


def test_service_defaults():
    settings = Settings.from_env(_REQUIRED)

    assert (settings.max_question_chars, settings.rate_limit_per_minute) == (500, 60)


def test_the_warm_up_interval_defaults_to_30_seconds_and_must_be_positive():
    assert Settings.from_env(_REQUIRED).warm_interval_seconds == 30.0

    with pytest.raises(ConfigError, match="KB_WARM_INTERVAL_SECONDS"):
        Settings.from_env({**_REQUIRED, "KB_WARM_INTERVAL_SECONDS": "0"})


def test_secrets_never_appear_in_repr():
    shown = repr(Settings.from_env(_REQUIRED))

    assert "sk-secret" not in shown
    assert "pw@localhost" not in shown
