import pytest

from slipbot.ledger import insert_outcome

# Postgres error 23505 = unique_violation; the message names the constraint that was hit.
PK = 'duplicate key value violates unique constraint "transactions_pkey"'
REF = 'duplicate key value violates unique constraint "transactions_ref_no_unique"'


def test_retry_that_hits_the_primary_key_was_already_saved():
    assert insert_outcome("23505", PK) == "saved"


def test_ref_no_already_recorded_is_a_duplicate():
    assert insert_outcome("23505", REF) == "duplicate"


def test_any_other_database_error_is_not_swallowed():
    assert insert_outcome("42501", "permission denied for table transactions") is None
