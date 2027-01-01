from calc import choose


def describe_choose():
    def describe_keyword():
        def it_accepts_true():
            assert choose(True) == "yes"

        def it_accepts_false():
            assert choose(False) == "no"
