"""Sealed-plan validation visible to the in-process mutation self-check."""

# Import shard inside examples/helpers, not during collection: an import-time
# guard mutant must reach the call-phase contract, not abort the selected suite.

import pytest


def plan_data():
    return {
        "schema": 2, "nonce": "test-nonce", "fingerprint": "test-fingerprint",
        "count": 1, "runnable": 1,
        "occurrences": [[0, "subject.py", "subject", 2, 4, "Add", "Sub"]],
        "members": [[0]], "times": {"test_subject.py::test_value": 0.0},
        "fail_on_error": True,
    }


def load(tmp_path, data, seal=None):
    from pytest_leela.shard import _digest, _load_plan, _write_object

    path = tmp_path / "plan.json"
    _write_object(path, {**data, "seal": _digest(data) if seal is None else seal})
    return _load_plan(path)


def describe_finite_time_accepts_nonnegative_numbers():
    @pytest.mark.parametrize("value", [0, 0.0, 1, 0.25])
    def it_finite_time_accepts_nonnegative_numbers(value):
        from pytest_leela.shard import _finite_time

        assert _finite_time(value) is True


def describe_finite_time_rejects_non_times():
    @pytest.mark.parametrize("value", [True, False, None, "0", -1, -0.5,
                                       float("inf"), float("-inf"), float("nan"), 10**400])
    def it_finite_time_rejects_non_times(value):
        from pytest_leela.shard import _finite_time

        assert _finite_time(value) is False


def describe_load_valid_plan_at_one_occurrence_boundary():
    def it_load_valid_plan_at_one_occurrence_boundary(tmp_path):
        from pytest_leela.shard import _digest

        data = plan_data()
        plan = load(tmp_path, data)
        assert plan.seal == _digest(data)
        assert plan.count == 1
        assert plan.occurrences == data["occurrences"]
        assert plan.members == [[0]]
        assert plan.times == data["times"]
        assert plan.fingerprint == "test-fingerprint"
        assert plan.fail_on_error is True


def describe_load_rejects_incorrect_string_seal():
    def it_load_rejects_incorrect_string_seal(tmp_path):
        from pytest_leela.shard import ShardError

        with pytest.raises(ShardError, match="checksum mismatch"):
            load(tmp_path, plan_data(), seal="not-the-digest")


def describe_load_rejects_resealed_invalid_shape():
    @pytest.mark.parametrize(("key", "value"), [
        ("schema", True), ("schema", 1), ("nonce", 0),
        ("count", True), ("count", 0), ("count", 2),
        ("runnable", True), ("runnable", 2),
        ("occurrences", {}), ("members", {}),
        ("fingerprint", 1), ("fail_on_error", 1),
        ("times", []), ("times", {"test": -1}), ("times", {"test": True}),
    ])
    def it_load_rejects_resealed_invalid_shape(tmp_path, key, value):
        from pytest_leela.shard import ShardError

        data = plan_data()
        data[key] = value
        with pytest.raises(ShardError, match="invalid shared mutation plan shape"):
            load(tmp_path, data)


def describe_load_rejects_resealed_invalid_occurrence():
    @pytest.mark.parametrize("row", [
        "not-a-row", [], [0, "subject.py", "subject", 2, 4, "Add"],
        [True, "subject.py", "subject", 2, 4, "Add", "Sub"],
        [1, "subject.py", "subject", 2, 4, "Add", "Sub"],
        *[[0, "subject.py", "subject", 2, 4, "Add", "Sub"][:i]
          + [None] + [0, "subject.py", "subject", 2, 4, "Add", "Sub"][i + 1:]
          for i in range(1, 7)],
    ])
    def it_load_rejects_resealed_invalid_occurrence(tmp_path, row):
        from pytest_leela.shard import ShardError

        data = plan_data()
        data["occurrences"] = [row]
        with pytest.raises(ShardError, match="invalid shared mutation occurrence"):
            load(tmp_path, data)


def describe_load_rejects_resealed_invalid_membership():
    @pytest.mark.parametrize("members", [["0"], [[True]], [[1]], [], [[0], []]])
    def it_load_rejects_resealed_invalid_membership(tmp_path, members):
        from pytest_leela.shard import ShardError

        data = plan_data()
        data["members"] = members
        with pytest.raises(ShardError, match="invalid shared mutation shard membership"):
            load(tmp_path, data)


def describe_load_rejects_bool_member_even_when_it_compares_equal_to_zero():
    def it_load_rejects_bool_member_even_when_it_compares_equal_to_zero(tmp_path):
        from pytest_leela.shard import ShardError

        data = plan_data()
        data["members"] = [[False]]
        with pytest.raises(ShardError, match="invalid shared mutation shard membership"):
            load(tmp_path, data)


def describe_verify_rejects_invalid_receipt_index_before_reading_jsonl():
    @pytest.mark.parametrize("index", [None, True, -1, 1, 2, "0"])
    def it_verify_rejects_invalid_receipt_index_before_reading_jsonl(tmp_path, index):
        from pytest_leela.shard import ShardError, _write_object

        from pytest_leela.shard import Plan, receipt_path, verify_results

        plan = Plan("seal", 1, [[0, "subject.py", "subject", 2, 4, "Add", "Sub"]],
                    [[0]], {}, "fingerprint", True)
        output = tmp_path / "absent.jsonl"
        _write_object(receipt_path(output), {"index": index})
        with pytest.raises(ShardError, match="unexpected or duplicate shard index"):
            verify_results(plan, [output])
