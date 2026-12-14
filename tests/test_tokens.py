from cfcheck.oracles.tokens import TokenPreservationOracle

from fakes import abstentions, context, ok, signatures

ORACLE = TokenPreservationOracle()


def check(before, after, **config):
    return ORACLE.check(context(before, **config), ok(after))


def test_whitespace_only_changes_pass():
    assert check("int  a=b ;\nvoid f( ){return;}", "int a = b;\nvoid f() { return; }\n") == []


def test_changed_identifier_is_reported():
    assert signatures(check("int ab;", "int a b;")) == [("code-tokens:word->word", 1)]


def test_dropped_token_is_reported():
    assert signatures(check("f(a, b);", "f(a b);")) == [("code-tokens:,->word", 1)]


def test_split_string_literal_equals_original():
    assert check('s = "abc def";', 's = "abc "\n    "def";') == []


def test_string_content_change_is_reported():
    assert signatures(check('s = "abc def";', 's = "abc "\n    "de";')) == [("code-tokens:literal->literal", 1)]


def test_raw_strings_are_not_merged_with_neighbours():
    assert signatures(check('s = R"(a)" "b";', 's = R"(ab)";')) != []


def test_sorted_includes_pass_but_lost_include_is_reported():
    assert check('#include "b.h"\n#include "a.h"\nint x;', '#include "a.h"\n#include "b.h"\nint x;') == []
    assert signatures(check('#include "b.h"\n#include "a.h"\n', '#include "a.h"\n')) == [("include-directives", 1)]


def test_include_reordering_is_reported_when_sorting_is_off():
    findings = check('#include "b.h"\n#include "a.h"\n', '#include "a.h"\n#include "b.h"\n', SortIncludes={"Enabled": False})
    assert [s for s, _ in signatures(findings)] == ["code-tokens:literal->literal"]


def test_using_declarations_may_be_reordered_only_when_enabled():
    before, after = "using b::x;\nusing a::y;\nint z;", "using a::y;\nusing b::x;\nint z;"
    assert check(before, after) == []
    assert signatures(check(before, after, SortUsingDeclarations="Never")) != []


def test_using_namespace_and_aliases_are_not_reordered():
    assert signatures(check("using namespace b;\nusing namespace a;", "using namespace a;\nusing namespace b;")) != []
    assert signatures(check("using B = int;\nusing A = int;", "using A = int;\nusing B = int;")) != []


def test_namespace_end_comment_may_be_added_replaced_or_removed():
    assert check("namespace a {\nint x;\n}", "namespace a {\nint x;\n} // namespace a") == []
    assert check("namespace a {\nint x;\n} // wrong", "namespace a {\nint x;\n} // namespace a") == []
    assert check("namespace a {\nint x;\n}; // old", "namespace a {\nint x;\n};") == []


def test_other_comment_loss_is_reported():
    assert signatures(check("int x; // keep me", "int x;")) == [("comment-text", 1)]
    lost = check("namespace a {\n} // note", "namespace a {\n}", FixNamespaceComments=False)
    assert signatures(lost) == [("comment-text", 1)]


def test_reflowed_comment_passes():
    assert check("// one two\n// three\nint x;", "// one\n// two three\nint x;") == []
    assert check("/* one\n * two */", "/* one two */") == []


def test_inserted_braces_need_the_option():
    before, after = "if (a) b();", "if (a) {\n  b();\n}"
    assert signatures(check(before, after)) != []
    assert check(before, after, InsertBraces=True) == []


def test_unsupported_styles_abstain():
    assert abstentions(check("const int x;", "int const x;", QualifierAlignment="Right")) == ["qualifier-alignment"]
    assert abstentions(check("x", "x", Language="Java")) == ["language-not-cpp"]


def test_disable_format_requires_identity():
    assert check("int  x;", "int  x;", DisableFormat=True) == []
    assert signatures(check("int  x;", "int x;", DisableFormat=True)) == [("disable-format-changed-output", 1)]


def test_wrapped_namespace_end_comment_is_ignored_but_unrelated_next_comment_is_not():
    before = "namespace long_name {\nint x;\n}\n"
    assert check(before, "namespace long_name {\nint x;\n} // namespace\n  // long_name\n") == []
    assert signatures(check(before, "namespace long_name {\nint x;\n} // namespace long_name\n// stray\n")) == [("comment-text", 1)]


def test_doxygen_prefixes_do_not_count_as_comment_text():
    assert check("//! one two\n//! three\nint x;", "//! one\n//! two three\nint x;") == []
    assert check("int x; ///< one two three", "int x; ///< one\n       ///< two three") == []
    assert signatures(check("//! one two\nint x;", "//! one\nint x;")) == [("comment-text", 1)]


def test_duplicate_include_may_be_dropped_when_sorting_but_not_added():
    assert check('#include "a.h"\n#include "a.h"\n#include "b.h"\n', '#include "a.h"\n#include "b.h"\n') == []
    assert signatures(check('#include "a.h"\n', '#include "a.h"\n#include "a.h"\n')) == [("include-directives", 1)]
    kept = check('#include "a.h"\n#include "a.h"\n', '#include "a.h"\n', SortIncludes={"Enabled": False})
    assert signatures(kept) != []


def test_objective_c_string_split_adds_at_signs():
    assert check('x = @"abc def";', 'x = @"abc "\n    @"def";') == []
    assert signatures(check('x = @"abc def";', 'x = @"abc "\n    @"de";')) != []


def test_wrapped_end_comment_remainder_need_not_be_aligned():
    before = "void f() {\n  if (a) {\n  } // namespace bogus\n}\n"
    after = "void f() {\n    if (a) {\n    }  // namespace\n           // bogus\n}\n"
    assert check(before, after) == []


def test_comment_on_its_own_line_after_an_end_comment_is_still_compared():
    before = "namespace a {\nint x;\n} // namespace a\n// section\nint y;\n"
    assert check(before, before) == []
    assert signatures(check(before, before.replace("// section", "// other"))) == [("comment-text", 1)]
