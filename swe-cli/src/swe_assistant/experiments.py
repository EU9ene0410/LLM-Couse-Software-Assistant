"""Fixed ablation arms and optional test-first development for repair tasks."""
from dataclasses import dataclass
import hashlib
import json

from .tools import added_tests, changed_sources, file_map, is_test, is_test_module


@dataclass(frozen=True)
class Arm:
    tools: bool
    feedback: bool
    reflection: bool


ARMS = {
    "baseline": Arm(False, False, False),
    "tools": Arm(True, False, False),
    "feedback": Arm(True, True, False),
    "agent": Arm(True, True, True),
}


def select_arm(mode, tdd=False):
    if mode not in ARMS:
        raise ValueError("模式必须为 " + "、".join(ARMS))
    arm = ARMS[mode]
    if tdd and not arm.feedback:
        raise ValueError("测试驱动修复需要 feedback 或 agent 模式")
    return arm


class RegressionGate:
    """Require a newly added failing test on the original tree, then freeze that suite."""

    def __init__(self, initial):
        self.initial = initial
        self.evidence = {"state": "awaiting_failure", "failed_ids": [], "test_files": []}

    @property
    def reproduced(self):
        return bool(self.evidence["failed_ids"])

    def block_reason(self, path, turn):
        if not isinstance(path, str):
            return "缺少有效路径"
        if not self.reproduced:
            if not is_test_module(path):
                return "请先新增回归测试并在原始实现上运行，确认新增用例失败后再修改实现。"
        elif is_test(path) or not path.endswith(".py"):
            return "回归测试已冻结，仅允许修改 Python 实现。"
        elif turn == self.evidence["red_turn"]:
            return "请先查看本轮失败反馈，下一轮再修改实现。"
        return ""

    def observe(self, tools, outcome, turn):
        files = file_map(tools.root)
        tests = added_tests(self.initial, files)
        digest = hashlib.sha256(json.dumps(tests, sort_keys=True).encode()).hexdigest()
        if not self.reproduced:
            if (outcome.ok or outcome.error_kind != "failed_tests" or outcome.timed_out
                    or outcome.exit_code != 1 or not outcome.collected):
                return
            failed = [node for node in outcome.failed_ids if node.partition("::")[0] in tests]
            if not failed or any(files.get(path) != source for path, source in self.initial.items()):
                return
            tools.protect_tests(tests)
            self.evidence.update(state="reproduced", failed_ids=failed, test_files=sorted(tests),
                                 test_sha256=digest, red_turn=turn, collected=outcome.collected)
        else:
            passed = (outcome.ok and outcome.passed == outcome.collected == self.evidence["collected"]
                      and set(self.evidence["failed_ids"]).issubset(outcome.passed_ids))
            same = digest == self.evidence["test_sha256"]
            verified = passed and same and changed_sources(self.initial, files)
            self.evidence["state"] = "verified" if verified else "reproduced"
