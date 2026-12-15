from tkstudio.model.ids import is_uid, new_uid, uid_timestamp_ms


def test_uid_format_and_uniqueness():
    ids = [new_uid() for _ in range(5000)]
    assert len(set(ids)) == len(ids)
    assert all(is_uid(i) and len(i) == 26 for i in ids)


def test_uids_are_monotonic():
    ids = [new_uid() for _ in range(5000)]
    assert ids == sorted(ids)


def test_timestamp_roundtrip():
    import time

    before = time.time_ns() // 1_000_000
    uid = new_uid()
    after = time.time_ns() // 1_000_000
    assert before <= uid_timestamp_ms(uid) <= after + 1


def test_is_uid_rejects_bad_values():
    assert not is_uid("")
    assert not is_uid(123)
    assert not is_uid("01JF3W" + "I" * 20)  # I is not Crockford
    assert not is_uid("8" + "0" * 25)  # overflows 128 bits
    assert not is_uid(new_uid().lower())
