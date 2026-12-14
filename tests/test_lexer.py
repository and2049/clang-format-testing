from cfcheck.lexer import Kind, code_tokens, directives, lex, strip_directives


def texts(source):
    return [t.text for t in lex(source)]


def test_punctuation_is_split_so_spacing_does_not_matter():
    assert texts("a<b<c>> x;") == texts("a < b < c > > x ;")


def test_identifiers_are_not_merged_or_split():
    assert texts("int ab;") != texts("int a b;")


def test_raw_string_is_one_token_even_with_quotes_and_newlines():
    tokens = lex('auto s = R"x(a "quoted"\n) still)x"; int y;')
    strings = [t for t in tokens if t.kind is Kind.STRING]
    assert len(strings) == 1
    assert strings[0].text.endswith(')x"')
    assert tokens[-2].text == "y"


def test_unterminated_raw_string_consumes_rest_of_input():
    tokens = lex('R"(abc')
    assert [t.kind for t in tokens] == [Kind.STRING]


def test_line_continuation_is_whitespace_and_keeps_directive_open():
    tokens = lex("#define A(x) \\\n  x + \\\r\n  1\nint y;")
    kinds = [t.kind for t in tokens]
    assert kinds.count(Kind.PP_BEGIN) == 1 and kinds.count(Kind.PP_END) == 1
    assert [t.text for t in directives(tokens)[0]] == ["define", "A", "(", "x", ")", "x", "+", "1"]
    assert [t.text for t in strip_directives(tokens)] == ["int", "y", ";"]


def test_hash_only_starts_a_directive_at_line_start():
    tokens = lex("int a = b # c;\n")
    assert all(t.kind is not Kind.PP_BEGIN for t in tokens)


def test_directive_at_end_of_input_is_closed():
    assert lex("#endif")[-1].kind is Kind.PP_END


def test_crlf_is_not_part_of_a_line_comment():
    tokens = lex("} // namespace a\r\nint x;\r\n")
    assert tokens[1].text == "// namespace a"
    assert tokens[2].line == 2


def test_comments_are_excluded_from_code_tokens():
    assert [t.text for t in code_tokens(lex("a /* b */ c // d\n"))] == ["a", "c"]


def test_digit_separators_and_suffixes_stay_in_one_number():
    assert texts("1'000'000u 0x1p-3 1e+5")[:3] == ["1'000'000u", "0x1p-3", "1e+5"]


def test_char_literal_containing_quote_or_brace():
    assert texts("'{' '\\'' x") == ["'{'", "'\\''", "x"]


def test_string_with_crlf_line_continuation_is_one_token():
    from cfcheck.lexer import Kind, lex

    tokens = [t for t in lex('x = "ab\\\r\ncd";\r\n') if t.kind is Kind.STRING]
    assert [t.text for t in tokens] == ['"ab\\\r\ncd"']
