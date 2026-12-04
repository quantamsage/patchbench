from slug import slugify


def test_spaces_become_dashes():
    assert slugify("hello world") == "hello-world"


def test_runs_of_punctuation_collapse():
    assert slugify("a, b & c") == "a-b-c"
