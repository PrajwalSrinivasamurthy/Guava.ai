import stat

from kb_service.auth import ApiKeyVerifier, hash_key
from kb_service.keys import main


def test_a_key_identifies_its_knowledge_base_and_others_are_refused():
    verifier = ApiKeyVerifier({"cla": (hash_key("secret-one"),), "grad": (hash_key("secret-two"),)})

    assert verifier.identify("secret-one") == "cla"
    assert verifier.identify("secret-two") == "grad"
    assert verifier.identify("secret-three") is None
    assert verifier.identify("") is None
    assert verifier.identify(None) is None


def test_any_of_several_active_keys_is_accepted_for_rotation():
    verifier = ApiKeyVerifier({"cla": (hash_key("old"), hash_key("new"))})

    assert verifier.identify("old") == verifier.identify("new") == "cla"
    assert verifier.identify("older") is None


def test_no_configured_keys_accepts_nothing():
    assert ApiKeyVerifier({}).identify("anything") is None
    assert ApiKeyVerifier({"cla": ()}).identify("anything") is None


def test_the_key_command_writes_the_key_privately_and_prints_only_its_hash(tmp_path, capsys):
    key_file = tmp_path / "key.txt"

    assert main(["--key-file", str(key_file)]) == 0

    key = key_file.read_text().strip()
    output = capsys.readouterr().out
    assert key not in output
    assert hash_key(key) in output
    assert stat.S_IMODE(key_file.stat().st_mode) == 0o600


def test_the_key_command_never_overwrites_an_existing_file(tmp_path, capsys):
    key_file = tmp_path / "key.txt"
    key_file.write_text("keep me")

    assert main(["--key-file", str(key_file)]) == 1
    assert key_file.read_text() == "keep me"


def test_the_key_command_names_the_setting_for_a_knowledge_base(tmp_path, capsys):
    assert main(["--key-file", str(tmp_path / "key.txt"), "--kb", "grad"]) == 0

    assert "KB_GRAD_KEY_HASHES entry:" in capsys.readouterr().out
