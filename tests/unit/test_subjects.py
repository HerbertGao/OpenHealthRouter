"""测量者登记：本地 ID 校验与默认值。"""

from custom_components.openhealthrouter.subjects import (
    DEFAULT_SUBJECT,
    registered_subjects,
    validate_subject_ref,
)


def test_valid_local_ids() -> None:
    assert validate_subject_ref("subject_local_1") is None
    assert validate_subject_ref("subject-local.2") is None


def test_names_emails_and_uppercase_are_rejected() -> None:
    assert validate_subject_ref("爸爸") == "subject_invalid"
    assert validate_subject_ref("Subject Local") == "subject_invalid"
    assert validate_subject_ref("subject@example.test") == "subject_invalid"
    assert validate_subject_ref("a") == "subject_invalid"
    assert validate_subject_ref("x" * 65) == "subject_invalid"


def test_phone_like_ids_are_rejected() -> None:
    assert validate_subject_ref("00000000000") == "subject_looks_personal"
    assert validate_subject_ref("1234567890") is None


def test_default_when_nothing_registered() -> None:
    assert registered_subjects({}) == [DEFAULT_SUBJECT]


def test_existing_mappings_seed_registry_when_unregistered() -> None:
    options = {
        "mappings": [
            {"subject_ref": "subject_local_2"},
            {"subject_ref": "subject_local_2"},
            {"subject_ref": "张三"},
        ]
    }
    assert registered_subjects(options) == ["subject_local_2"]


def test_explicit_registry_wins_and_is_cleaned() -> None:
    options = {"subjects": ["subject_local_1", "subject_local_1", "bad name"]}
    assert registered_subjects(options) == ["subject_local_1"]
