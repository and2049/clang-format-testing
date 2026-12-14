from cfcheck.oracles.namespace_comments import NamespaceCommentOracle, analyze_structure, parse_macros

from fakes import abstentions, context, ok, signatures

ORACLE = NamespaceCommentOracle()


def check(before, after, **config):
    return ORACLE.check(context(before, **config), ok(after))


def closers(text, macros=()):
    structure = analyze_structure(text, parse_macros(list(macros)), set())
    assert structure.abstain_reason is None
    return [(c.name if c.is_namespace else None) for c in structure.closers]


def test_structure_distinguishes_namespaces_from_other_blocks():
    text = "namespace a {\nvoid f() { if (x) { } }\nnamespace { class C { }; }\n}\ninline namespace v1 { }\n"
    assert closers(text) == [None, None, None, "", "a", "v1"]


def test_macro_supplied_braces_are_matched_after_expansion():
    macros = ["NS_BEGIN(n)=namespace n {", "NS_END(n)=}", "CLASS=class C {"]
    assert closers("NS_BEGIN(a)\nint x;\n}\nnamespace b {\nNS_END(b)\n", macros) == ["a"]
    assert closers("CLASS\npublic:\n};\nnamespace b {\n}\n", macros) == [None, "b"]


def test_braces_inside_macro_arguments_stay_literal():
    assert closers("WRAP(n, void f() {})\n", ["WRAP(n, body)=namespace n { body }"]) == [None]


def test_missing_comment_on_long_namespace_is_reported_once_with_count():
    source = "namespace a {\nint x;\nint y;\n}\nnamespace b {\nint x;\nint y;\n}\n"
    assert signatures(check(source, source)) == [("end-comment-missing", 2)]


def test_short_and_empty_namespaces_need_no_comment():
    assert check("namespace a {\nint x;\n}\n", "namespace a {\nint x;\n}\n") == []
    assert check("namespace a {\n}\n", "namespace a {}\n", ShortNamespaceLines=0) == []
    assert signatures(check("namespace a {\nint x;\n}\n", "namespace a {\nint x;\n}\n", ShortNamespaceLines=0)) == [("end-comment-missing", 1)]


def test_function_definition_counts_as_two_lines_but_initializer_as_one():
    function = "namespace a {\nvoid f() {}\n}\n"
    assert signatures(check(function, function)) == [("end-comment-missing", 1)]
    initializer = "namespace a {\nint v[] = {1, 2};\n}\n"
    assert check(initializer, initializer) == []


def test_line_count_is_unknown_when_the_body_contains_a_macro_call():
    source = "namespace a {\nDECL(f)\nDECL(g)\n}\n"
    assert check(source, source, Macros=["DECL(n)=void n() {}"]) == []


def test_comment_added_to_non_namespace_brace_is_reported():
    before = "namespace n {\nvoid g() {\n}\nint x;\n}\n"
    after = "namespace n {\nvoid g() {} // namespace n\nint x;\n} // namespace n\n"
    assert signatures(check(before, after)) == [("end-comment-on-non-namespace-brace", 1)]


def test_existing_stray_comment_in_input_is_not_blamed_on_the_formatter():
    source = "void g() {\n} // namespace bogus\n"
    assert check(source, source) == []


def test_wrong_name_is_reported_when_introduced_or_left_uncorrected():
    assert signatures(check("namespace a {\nint x;\nint y;\n}\n", "namespace a {\nint x;\nint y;\n} // namespace b\n")) == [("end-comment-wrong-name", 1)]
    stale = "namespace a {\nint x;\nint y;\n} // namespace b\n"
    assert signatures(check(stale, stale)) == [("end-comment-not-corrected", 1)]
    assert check(stale, stale, FixNamespaceComments=False) == []


def test_accepted_comment_spellings():
    body = "namespace a {\nint x;\nint y;\n}"
    for comment in ("// namespace a", "/* namespace a */", "// end namespace a", "//namespace a"):
        assert check(body + "\n", f"{body} {comment}\n") == [], comment
    anonymous = "namespace {\nint x;\nint y;\n}"
    for comment in ("// namespace", "// anonymous namespace", "// end anonymous namespace"):
        assert check(anonymous + "\n", f"{anonymous} {comment}\n") == [], comment


def test_macro_opened_namespace_closed_by_literal_brace_is_checked():
    macros = ["NS_BEGIN(n)=namespace n {", "NS_END(n)=}"]
    source = "NS_BEGIN(a)\nint x;\nint y;\n}\nnamespace b {\nint z;\nint w;\nNS_END(b)\n"
    assert signatures(check(source, source, Macros=macros)) == [("end-comment-missing", 1)]
    assert check(source, source.replace("}\nnamespace", "} // namespace a\nnamespace"), Macros=macros) == []


def test_compacted_closers_use_joined_name_on_the_last_brace():
    before = "namespace a {\nnamespace b {\nint x;\nint y;\n}\n}\n"
    good = "namespace a { namespace b {\nint x;\nint y;\n}} // namespace a::b\n"
    bad = "namespace a { namespace b {\nint x;\nint y;\n}} // namespace b\n"
    assert check(before, good, CompactNamespaces=True) == []
    assert signatures(check(before, bad, CompactNamespaces=True)) == [("end-comment-wrong-name", 1)]


def test_namespace_macro_comment():
    source = "TESTSUITE(A) {\nint x;\nint y;\n}"
    assert check(source + "\n", source + " // TESTSUITE(A)\n", NamespaceMacros=["TESTSUITE"]) == []
    assert signatures(check(source + "\n", source + " // TESTSUITE(B)\n", NamespaceMacros=["TESTSUITE"])) == [("end-comment-wrong-name", 1)]


def test_disabled_region_is_exempt():
    source = "// clang-format off\nnamespace a {\nint x;\nint y;\n}\n// clang-format on\n"
    assert check(source, source) == []


def test_abstains_instead_of_guessing():
    unbalanced = "namespace a {\nint x;\n"
    assert abstentions(check(unbalanced, unbalanced)) == ["unbalanced-braces"]
    split = "#if A\nnamespace a {\n#else\nnamespace b {\n#endif\nint x;\n}\n"
    assert abstentions(check(split, split)) == ["conditional-branch-braces-unbalanced"]
    assert abstentions(check("if (a) b();", "if (a) {\n  b();\n}", InsertBraces=True)) == ["style-edits-braces"]
    assert abstentions(check("void f() {}", "void f() {{}}")) == ["brace-count-mismatch"]


def test_balanced_conditional_branches_are_analyzed():
    source = "#if A\nnamespace a {\nint x;\nint y;\n}\n#else\nnamespace b {\nint x;\nint y;\n}\n#endif\n"
    assert signatures(check(source, source)) == [("end-comment-missing", 2)]


def test_end_comment_wrapped_onto_an_aligned_next_line_is_read_whole():
    before = "namespace long_name {\nint x;\nint y;\n}\n"
    wrapped = "namespace long_name {\nint x;\nint y;\n} // namespace\n  // long_name\n"
    assert check(before, wrapped) == []
    unrelated = "namespace long_name {\nint x;\nint y;\n} // namespace\n// long_name\n"
    assert signatures(check(before, unrelated)) == [("end-comment-wrong-name", 1)]


def test_macro_before_the_namespace_keyword_does_not_hide_the_namespace():
    assert closers("CHECK_MACROS\nnamespace a {\nnamespace b {\n} }\n") == ["b", "a"]
    assert closers("EXPORT namespace a {\n}\n") == ["a"]


def test_using_directive_before_a_block_is_not_a_namespace():
    assert closers("void f() { using namespace std; { } }\n") == [None, None]


def test_trailing_period_in_end_comment_is_accepted():
    body = "namespace a {\nint x;\nint y;\n}"
    assert check(body + " // end namespace a.\n", body + " // end namespace a.\n") == []


def test_namespace_as_a_macro_argument_is_not_a_namespace():
    assert closers("TEST(module_test, namespace) {\n  using namespace fmt;\n}\n") == [None]


def test_two_namespace_keywords_from_preprocessor_branches_make_the_name_ambiguous():
    source = "#ifdef A\ninline namespace x\n#else\nnamespace\n#endif\n{\nint a;\nint b;\n}"
    assert check(source + "\n", source + " // namespace x\n") == []
    assert check(source + "\n", source + " // namespace\n") == []


def test_compacted_closers_missing_or_uncorrected_comment():
    before = "namespace a {\nnamespace b {\nint x;\nint y;\n}\n}\n"
    missing = "namespace a { namespace b {\nint x;\nint y;\n}}\n"
    assert signatures(check(before, missing, CompactNamespaces=True)) == [("end-comment-missing", 1)]
    assert check(before, missing, CompactNamespaces=True, FixNamespaceComments=False) == []
    assert check(before, missing, CompactNamespaces=True, ShortNamespaceLines=5) == []
    stale = "namespace a { namespace b {\nint x;\nint y;\n}} // namespace b\n"
    assert signatures(check(stale, stale, CompactNamespaces=True)) == [("end-comment-not-corrected", 1)]
    assert check(stale, stale, CompactNamespaces=True, FixNamespaceComments=False) == []


def test_macros_overloaded_by_argument_count_make_the_oracle_abstain():
    source = "namespace a {\nint x;\nint y;\n}\n"
    assert abstentions(check(source, source, Macros=["A=x", "A(a)=a"])) == ["macros-overloaded-by-arity"]


def test_compacted_empty_namespaces_need_no_comment_but_one_statement_does():
    empty = "namespace a { namespace b {\n}}\n"
    assert check(empty, empty, CompactNamespaces=True) == []
    one = "namespace a { namespace b {\nint x;\n}}\n"
    assert signatures(check(one, one, CompactNamespaces=True)) == [("end-comment-missing", 1)]
