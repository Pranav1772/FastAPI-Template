from app.core.security import hash_password, verify_password


def test_hash_password_does_not_return_plaintext() -> None:
    hashed = hash_password("S3cure-password!")

    assert hashed != "S3cure-password!"
    assert hashed.startswith("$argon2")


def test_verify_password_correct_password_returns_true() -> None:
    assert verify_password("S3cure-password!", hash_password("S3cure-password!"))


def test_verify_password_wrong_password_returns_false() -> None:
    assert not verify_password("wrong-password", hash_password("S3cure-password!"))


def test_hash_password_same_input_produces_different_hashes() -> None:
    assert hash_password("S3cure-password!") != hash_password("S3cure-password!")
