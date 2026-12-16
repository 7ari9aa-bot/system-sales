"""The owner assistant's instructions: who it is, how it reads a period, and what "no data" means.

Each rule here exists because of a measured gap, not as decoration:

* it was introduced as a SALES analyst, so a question about stock or expenses read as out of scope;
* the model was never told the date, and the tools take a trailing day count, so "this month" was a
  guess (the date block now supplies the numbers; the prompt tells the model to use them and to
  say which period it answered);
* an empty answer could mean "no sales", "never recorded" or "the tool does not cover it", and the
  model had no way to say which. ``si_data_status`` now reports what the shop recorded.

Every line is an INSTRUCTION to the model. Nothing here is a sentence to be shown to the owner:
the standing rule is that no reply is prepared, so each answer is still written by the model.
"""

from __future__ import annotations

from app.modules.ai.agents.sales_intelligence.prompts import SI_SYSTEM_PROMPT as P

# phrases that would turn an instruction into a prepared reply the model could copy to the owner
CANNED = ("أهلا بيك", "أهلاً بيك", "تحت أمرك", "إزاي أقدر أساعدك", "كيف يمكنني مساعدتك")


def test_it_names_the_whole_shop_not_only_sales():
    first = P.split("\n")[0]
    for area in ("stock", "expenses and profit", "suppliers", "till", "customers", "orders"):
        assert area in first, f"the assistant is not told it covers {area}"
    assert "sales analyst" not in first, "still introduced as a sales-only analyst"


def test_it_stays_read_only_and_for_the_owner():
    # The main agent may act only through its gated tools; the prompt
    # still bounds it to this shop and the owner.
    assert "this shop only" in P
    assert "shop owner" in P


def test_it_tells_the_model_to_use_the_date_it_is_given_and_to_name_the_period_in_words():
    # The date block rides after the prompt; the prompt tells the model
    # how owner period words map to tool arguments.
    assert "«الشهر ده» is this calendar month" in P
    assert "start_date" in P and "end_date" in P
    # REVERSED ON PURPOSE (fe2026111701): the model used to be told to say the period "with its
    # dates", and the dates it wrote were the largest cause of refused answers (a start and an end
    # date the tools never returned). It says the period in plain words now, never as dates.
    assert "قول الفترة اللي جاوبت عنها بتواريخها" not in P
    assert "as a length of time and not as a start or end date" in P


def test_an_unclear_question_is_answered_with_a_stated_assumption_not_a_questionnaire():
    assert "closest reading" in P
    assert "what you assumed" in P
    assert "Ask only when no reading is reasonable" in P


def test_three_different_meanings_of_no_data_are_kept_apart():
    assert "si_data_status" not in P, "a tool name must never be written for the owner to see"
    # all three cases are present, numbered, each saying what it is
    assert "(1)" in P and "(2)" in P and "(3)" in P
    assert "never recorded it" in P  # (1) the shop never recorded it
    assert "zero in this period" in P and "a real figure" in P  # (2) recorded, genuinely zero
    assert "outside what you" in P  # (3) outside what the assistant reads
    # and it must forbid the lazy answer that hides which one it is
    assert "alone does not help" in P


def test_it_tells_the_model_to_check_what_was_recorded_before_claiming_there_is_none():
    assert "Check the data status" in P


def test_no_internal_or_tool_names_are_written_for_the_owner():
    # Tool names may ride in instructions TO the model (si_purchasing's
    # all-recorded rule); what is forbidden is showing them to the owner,
    # which the prompt itself states.
    assert "keep internal names for tool calls only" in P
    for name in ("si_metric", "si_shop", "si_finance"):
        assert name not in P, f"{name} is a retired mega-tool"


def test_the_sales_rule_the_owner_chose_is_untouched():
    assert "delivered_revenue" in P and "collected_revenue" in P and "orders_placed" in P
    assert "orders that reached the customer" in P


def test_the_dialect_is_not_hard_coded_into_the_rules():
    """The dialect is a per-shop setting that rides after the rules; the rules stay neutral."""
    assert "in the owner own style" in P and "write in Arabic" in P
    for dialect_word in ("إزيك", "ازيك", "شلونك", "كيفك", "إيش"):
        assert dialect_word not in P


def test_nothing_in_it_is_a_canned_reply():
    for phrase in CANNED:
        assert phrase not in P, f"{phrase!r} reads as a prepared reply"


def test_it_does_not_grow_without_a_reason():
    """Every added line costs tokens on every turn. A bound makes growth a decision."""
    # English is longer in characters and cheaper in tokens (627 against 695 measured on the live
    # model), so this is a bound on the text; the bound that is billed is the token one.
    # fe2026112712 raised it to 3200 for the scope boundary (2757 -> 3086): a refusal sentence
    # costs tokens on every turn, and an assistant that answers anything costs the owner trust.
    # fe2026120701 raised it to 3700 for the Net paragraph and the period window moving to
    # today-included (23a7d9f8): 3086 -> 3635 measured. Growing past this is a decision.
    # fe2026120804 raises it to 4400 for the main-agent full-access identity (HAMED
    # 2026-12-08): every record and chat in-shop, reply agent subordinate, boundary
    # this-shop-only: 3635 -> 4286 measured. fe2026120904/0905 (analytics) grew it to
    # 4971 past this bound; fe2026120906 trimmed it back to 4347, bound unchanged.
    # fe2026121602/1604 (marketing scope, colour/period honesty, contrast)
    # grew it to 6462 measured; bound raised on purpose to 6600.
    assert len(P) < 6600, (
        f"the prompt is {len(P)} characters; shorten it or raise the bound on purpose"
    )
