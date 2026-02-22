from lobster.security import ExecutionPolicy


def test_terminal_policy_respects_deny_patterns() -> None:
    policy = ExecutionPolicy(unrestricted_in_docker=False)
    assert not policy.is_terminal_allowed("rm -rf /", docker_mode=False)


def test_terminal_policy_unrestricted_docker_allows() -> None:
    policy = ExecutionPolicy(unrestricted_in_docker=True)
    assert policy.is_terminal_allowed("rm -rf /", docker_mode=True)


def test_python_policy_blocks_when_disabled() -> None:
    policy = ExecutionPolicy(allow_python=False)
    assert not policy.is_python_allowed("print('ok')", docker_mode=False)


def test_python_policy_deny_pattern_blocks() -> None:
    policy = ExecutionPolicy(allow_python=True)
    assert not policy.is_python_allowed("import subprocess\nprint('x')", docker_mode=False)


def test_python_policy_allow_pattern_required() -> None:
    policy = ExecutionPolicy(
        allow_python=True,
        python_allow_patterns=[r"print\("],
    )
    assert policy.is_python_allowed("print('ok')", docker_mode=False)
    assert not policy.is_python_allowed("x=1", docker_mode=False)
