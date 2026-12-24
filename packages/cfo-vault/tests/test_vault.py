import stat

import pytest
from cfo.vault import NarrationVault, generate_key, load_vault
from cryptography.fernet import Fernet


def test_round_trip_and_ciphertext_hides_the_text() -> None:
    v = NarrationVault(generate_key())
    blob = v.seal("UPI-VIKRAM KAPOOR-vikram@okhdfcbank-RENT")
    assert b"VIKRAM" not in blob and v.open(blob) == "UPI-VIKRAM KAPOOR-vikram@okhdfcbank-RENT"


def test_wrong_key_opens_nothing_and_does_not_raise() -> None:
    blob = NarrationVault(generate_key()).seal("secret")
    assert NarrationVault(generate_key()).open(blob) is None
    assert NarrationVault(generate_key()).open(b"not a token") is None


def test_invalid_key_is_refused_with_a_clear_error() -> None:
    with pytest.raises(ValueError, match="narration key"):
        NarrationVault("short")


def test_no_configuration_means_no_vault() -> None:
    assert load_vault({}) is None


def test_key_from_env_wins_over_file(tmp_path) -> None:  # type: ignore[no-untyped-def]
    key = generate_key()
    v = load_vault({"NARRATION_KEY": key, "NARRATION_KEY_FILE": str(tmp_path / "k")})
    assert v is not None and not (tmp_path / "k").exists()
    assert NarrationVault(key).open(v.seal("x")) == "x"


def test_key_file_is_created_private_and_then_reused(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "keys" / "narration.key"
    first = load_vault({"NARRATION_KEY_FILE": str(path)})
    assert first is not None and stat.S_IMODE(path.stat().st_mode) == 0o600
    blob = first.seal("again")
    second = load_vault({"NARRATION_KEY_FILE": str(path)})
    assert second is not None and second.open(blob) == "again"


def test_text_sealed_by_an_older_version_still_opens() -> None:
    key = generate_key()
    old = Fernet(key).encrypt(b"UPI-TEST CAFE")  # what versions before AES-256 stored
    assert NarrationVault(key).open(old) == "UPI-TEST CAFE"


def test_new_text_names_its_format_and_is_not_fernet() -> None:
    blob = NarrationVault(generate_key()).seal("UPI-TEST CAFE")
    assert blob.startswith(b"v2:")


def test_the_same_text_never_seals_to_the_same_bytes() -> None:
    v = NarrationVault(generate_key())
    assert v.seal("x") != v.seal("x")


@pytest.mark.parametrize("position", [0, 5, -1])  # the format name, the nonce, the tag
def test_a_changed_byte_opens_nothing(position: int) -> None:
    v = NarrationVault(generate_key())
    blob = bytearray(v.seal("UPI-TEST CAFE"))
    blob[position] ^= 1
    assert v.open(bytes(blob)) is None


@pytest.mark.parametrize("blob", [b"", b"v2:", b"v2:short"])
def test_a_cut_off_blob_opens_nothing(blob: bytes) -> None:
    assert NarrationVault(generate_key()).open(blob) is None
