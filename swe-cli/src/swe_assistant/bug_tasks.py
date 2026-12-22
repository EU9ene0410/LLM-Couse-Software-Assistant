"""Ten fixed custom tasks. Reference and hidden checks are evaluator-only data."""


def custom_tasks():
    # (id, function, requirement, buggy implementation, reference, public assertion, hidden assertions)
    cases = [
        ("average", "average", "返回数字列表的算术平均值，空列表返回 0。",
         "def average(values):\n    return sum(values) / len(values)\n",
         "def average(values):\n    return sum(values) / len(values) if values else 0\n",
         "assert average([2, 4]) == 3", "assert average([]) == 0\nassert average([-3, 1]) == -1"),
        ("median", "median", "返回非空数字列表中位数，不改变原列表。偶数长度取中间两数平均；空输入抛出 ValueError。",
         "def median(values):\n    return sorted(values)[len(values) // 2]\n",
         "def median(values):\n    if not values:\n        raise ValueError('empty')\n    s = sorted(values)\n    n = len(s)\n    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2\n",
         "assert median([3, 1, 2]) == 2", "assert median([1, 4]) == 2.5\na = [3, 1, 2]\nmedian(a)\nassert a == [3, 1, 2]\nimport pytest\nwith pytest.raises(ValueError):\n    median([])"),
        ("factorial", "factorial", "计算非负整数阶乘，0! = 1，负整数抛出 ValueError。",
         "def factorial(n):\n    result = n\n    for i in range(1, n):\n        result *= i\n    return result\n",
         "def factorial(n):\n    if n < 0:\n        raise ValueError('negative')\n    result = 1\n    for i in range(2, n + 1):\n        result *= i\n    return result\n",
         "assert factorial(4) == 24", "assert factorial(0) == 1\nassert factorial(1) == 1\nimport pytest\nwith pytest.raises(ValueError):\n    factorial(-1)"),
        ("chunks", "chunks", "将列表按正整数 size 分块，保留末尾不足 size 的块，空输入返回 []；size <= 0 抛出 ValueError。",
         "def chunks(items, size):\n    return [items[i:i+size] for i in range(0, len(items) - size + 1, size)]\n",
         "def chunks(items, size):\n    if size <= 0:\n        raise ValueError('size')\n    return [items[i:i+size] for i in range(0, len(items), size)]\n",
         "assert chunks([1, 2, 3, 4], 2) == [[1, 2], [3, 4]]", "assert chunks([1, 2, 3], 2) == [[1, 2], [3]]\nassert chunks([], 3) == []\nimport pytest\nwith pytest.raises(ValueError):\n    chunks([1], 0)"),
        ("binary_search", "binary_search", "在升序整数列表中二分查找 target，存在返回一个有效索引，不存在返回 -1；支持空列表。",
         "def binary_search(items, target):\n    lo, hi = 0, len(items) - 1\n    while lo < hi:\n        mid = (lo + hi) // 2\n        if items[mid] == target:\n            return mid\n        if items[mid] < target:\n            lo = mid + 1\n        else:\n            hi = mid - 1\n    return -1\n",
         "def binary_search(items, target):\n    lo, hi = 0, len(items) - 1\n    while lo <= hi:\n        mid = (lo + hi) // 2\n        if items[mid] == target:\n            return mid\n        if items[mid] < target:\n            lo = mid + 1\n        else:\n            hi = mid - 1\n    return -1\n",
         "assert binary_search([1, 2, 3], 2) == 1", "assert binary_search([9], 9) == 0\nassert binary_search([1, 2, 3], 3) == 2\nassert binary_search([], 1) == -1\nassert binary_search([1, 3], 2) == -1"),
        ("unique", "unique", "返回首次出现顺序不变的去重列表；元素是可哈希值，保持 Python 相等语义，支持空列表。",
         "def unique(items):\n    return sorted(set(items))\n",
         "def unique(items):\n    return list(dict.fromkeys(items))\n",
         "assert unique([1, 1, 2]) == [1, 2]", "assert unique([3, 1, 3, 2]) == [3, 1, 2]\nassert unique(['b', 'a', 'b']) == ['b', 'a']\nassert unique([]) == []"),
        ("clamp", "clamp", "将 value 限制在含端点区间 [low, high]，low > high 时抛出 ValueError。",
         "def clamp(value, low, high):\n    return max(low, min(high, value))\n",
         "def clamp(value, low, high):\n    if low > high:\n        raise ValueError('bounds')\n    return max(low, min(high, value))\n",
         "assert clamp(5, 1, 3) == 3", "assert clamp(-2, 0, 3) == 0\nassert clamp(2, 2, 2) == 2\nimport pytest\nwith pytest.raises(ValueError):\n    clamp(2, 3, 1)"),
        ("count_items", "count_items", "统计可哈希元素的出现次数，返回字典；支持字符串、数字和空列表。",
         "def count_items(items):\n    result = {}\n    for item in items:\n        result[item] = 1\n    return result\n",
         "def count_items(items):\n    result = {}\n    for item in items:\n        result[item] = result.get(item, 0) + 1\n    return result\n",
         "assert count_items(['a', 'b']) == {'a': 1, 'b': 1}", "assert count_items(['a', 'a', 'b']) == {'a': 2, 'b': 1}\nassert count_items([]) == {}\nassert count_items([1, 1, 2]) == {1: 2, 2: 1}"),
        ("merge_intervals", "merge_intervals", "合并闭区间列表：重叠或端点相接均合并，返回按起点升序的 [start, end] 列表，不改变输入；输入端点满足 start <= end。",
         "def merge_intervals(intervals):\n    out = []\n    for a, b in sorted(intervals):\n        if out and a < out[-1][1]:\n            out[-1][1] = max(b, out[-1][1])\n        else:\n            out.append([a, b])\n    return out\n",
         "def merge_intervals(intervals):\n    out = []\n    for a, b in sorted(intervals):\n        if out and a <= out[-1][1]:\n            out[-1][1] = max(b, out[-1][1])\n        else:\n            out.append([a, b])\n    return out\n",
         "assert merge_intervals([[1, 3], [2, 4]]) == [[1, 4]]", "assert merge_intervals([[1, 2], [2, 3]]) == [[1, 3]]\nassert merge_intervals([]) == []\nx = [[4, 5], [1, 3]]\nassert merge_intervals(x) == [[1, 3], [4, 5]]\nassert x == [[4, 5], [1, 3]]"),
        ("reverse_words", "reverse_words", "将字符串按任意空白拆词，反转词序，并使用单个空格连接；空白输入返回空字符串。",
         "def reverse_words(text):\n    return ' '.join(text.split(' ')[::-1])\n",
         "def reverse_words(text):\n    return ' '.join(text.split()[::-1])\n",
         "assert reverse_words('hello world') == 'world hello'", "assert reverse_words('  a\\tb\\n c  ') == 'c b a'\nassert reverse_words('   ') == ''\nassert reverse_words('') == ''"),
    ]
    rows = []
    for name, function, requirement, buggy, reference, public, hidden in cases:
        indent = lambda text: "\n".join("    " + line for line in text.splitlines())
        rows.append({"task": {"id": "bug/" + name, "kind": "fix", "requirement": requirement,
                              "entry_point": function, "source": "custom-bug-v1",
                              "initial_files": {"solution.py": buggy, "tests/test_public.py": f"from solution import {function}\n\ndef test_public():\n{indent(public)}\n"}},
                     "reference": reference,
                     "hidden": f"from solution import {function}\n\ndef test_hidden():\n{indent(hidden)}\n"})
    return rows


def multifile_tasks():
    """Four cross-module Python package bug-fix tasks requiring multi-file inspection and patching."""
    return [
        {
            "task": {
                "id": "pkg_bug/order_pricing",
                "kind": "fix",
                "requirement": (
                    "修复 billing 包的跨模块结算缺陷：billing.checkout_total(items, coupon=None, tax_rate=0.0) 计算订单应付总额（保留 2 位小数）。"
                    "items 为 {'price': float, 'qty': int} 列表（空列表返回 0.0；任一 price < 0 或 qty <= 0 抛出 ValueError）。"
                    "coupon 支持 None、{'kind': 'percent', 'value': 20}（表示减免 20%，value 须在 0~100 之间，否则抛出 ValueError）"
                    "或 {'kind': 'fixed', 'value': 15.0}（满减金额 value >= 0，否则抛出 ValueError；折后小计最低为 0.0，不得出现负数；未知 kind 抛出 ValueError）。"
                    "税费必须基于【折后小计】按 tax_rate（tax_rate >= 0，否则抛出 ValueError）计算，返回 round(discounted + tax, 2)。"
                ),
                "entry_point": "checkout_total",
                "source": "custom-multifile-v1",
                "initial_files": {
                    "billing/__init__.py": "from .checkout import checkout_total\n\n__all__ = ['checkout_total']\n",
                    "billing/coupon.py": (
                        "def apply_coupon(subtotal: float, coupon: dict | None) -> float:\n"
                        "    if coupon is None:\n"
                        "        return subtotal\n"
                        "    kind = coupon.get('kind')\n"
                        "    value = coupon.get('value', 0)\n"
                        "    if kind == 'percent':\n"
                        "        return subtotal * (1 - value)\n"
                        "    if kind == 'fixed':\n"
                        "        return subtotal - value\n"
                        "    raise ValueError('unknown coupon kind')\n"
                    ),
                    "billing/tax.py": (
                        "def compute_tax(amount: float, tax_rate: float) -> float:\n"
                        "    if tax_rate < 0:\n"
                        "        raise ValueError('negative tax_rate')\n"
                        "    return amount * tax_rate\n"
                    ),
                    "billing/checkout.py": (
                        "from .coupon import apply_coupon\n"
                        "from .tax import compute_tax\n\n"
                        "def checkout_total(items: list[dict], coupon: dict | None = None, tax_rate: float = 0.0) -> float:\n"
                        "    subtotal = 0.0\n"
                        "    for item in items:\n"
                        "        subtotal += item['price'] * item['qty']\n"
                        "    tax = compute_tax(subtotal, tax_rate)\n"
                        "    discounted = apply_coupon(subtotal, coupon)\n"
                        "    return round(discounted + tax, 2)\n"
                    ),
                    "tests/test_public.py": (
                        "from billing import checkout_total\n\n"
                        "def test_basic_no_coupon():\n"
                        "    assert checkout_total([{'price': 10.0, 'qty': 2}], tax_rate=0.1) == 22.0\n"
                    ),
                },
            },
            "reference_files": {
                "billing/__init__.py": "from .checkout import checkout_total\n\n__all__ = ['checkout_total']\n",
                "billing/coupon.py": (
                    "def apply_coupon(subtotal: float, coupon: dict | None) -> float:\n"
                    "    if coupon is None:\n"
                    "        return subtotal\n"
                    "    kind = coupon.get('kind')\n"
                    "    value = coupon.get('value')\n"
                    "    if value is None:\n"
                    "        raise ValueError('missing coupon value')\n"
                    "    if kind == 'percent':\n"
                    "        if not (0 <= value <= 100):\n"
                    "            raise ValueError('invalid percent')\n"
                    "        return subtotal * (1.0 - value / 100.0)\n"
                    "    if kind == 'fixed':\n"
                    "        if value < 0:\n"
                    "            raise ValueError('negative fixed coupon')\n"
                    "        return max(0.0, subtotal - value)\n"
                    "    raise ValueError('unknown coupon kind')\n"
                ),
                "billing/tax.py": (
                    "def compute_tax(amount: float, tax_rate: float) -> float:\n"
                    "    if tax_rate < 0:\n"
                    "        raise ValueError('negative tax_rate')\n"
                    "    return amount * tax_rate\n"
                ),
                "billing/checkout.py": (
                    "from .coupon import apply_coupon\n"
                    "from .tax import compute_tax\n\n"
                    "def checkout_total(items: list[dict], coupon: dict | None = None, tax_rate: float = 0.0) -> float:\n"
                    "    if tax_rate < 0:\n"
                    "        raise ValueError('negative tax_rate')\n"
                    "    if not items:\n"
                    "        if coupon is not None:\n"
                    "            apply_coupon(0.0, coupon)\n"
                    "        return 0.0\n"
                    "    subtotal = 0.0\n"
                    "    for item in items:\n"
                    "        price, qty = item['price'], item['qty']\n"
                    "        if price < 0 or qty <= 0:\n"
                    "            raise ValueError('invalid item')\n"
                    "        subtotal += price * qty\n"
                    "    discounted = apply_coupon(subtotal, coupon)\n"
                    "    tax = compute_tax(discounted, tax_rate)\n"
                    "    return round(discounted + tax, 2)\n"
                ),
            },
            "hidden": (
                "import pytest\n"
                "from billing import checkout_total\n\n"
                "def test_hidden_pricing():\n"
                "    assert checkout_total([]) == 0.0\n"
                "    assert checkout_total([{'price': 50.0, 'qty': 2}], coupon={'kind': 'percent', 'value': 20}, tax_rate=0.1) == 88.0\n"
                "    assert checkout_total([{'price': 10.0, 'qty': 1}], coupon={'kind': 'fixed', 'value': 25.0}, tax_rate=0.2) == 0.0\n"
                "    with pytest.raises(ValueError):\n"
                "        checkout_total([{'price': -1.0, 'qty': 1}])\n"
                "    with pytest.raises(ValueError):\n"
                "        checkout_total([{'price': 5.0, 'qty': 0}])\n"
                "    with pytest.raises(ValueError):\n"
                "        checkout_total([{'price': 5.0, 'qty': 1}], coupon={'kind': 'percent', 'value': 120})\n"
                "    with pytest.raises(ValueError):\n"
                "        checkout_total([{'price': 5.0, 'qty': 1}], tax_rate=-0.05)\n"
            ),
        },
        {
            "task": {
                "id": "pkg_bug/task_scheduler",
                "kind": "fix",
                "requirement": (
                    "修复 scheduler 包的跨模块拓扑调度缺陷：scheduler.build_execution_plan(deps) 接收依赖字典 {task: [前置依赖任务列表]}。"
                    "所有被引用的前置任务即使未作为顶层 key 出现也必须包含在执行计划中，且不得修改调用方传入的 deps 字典或其内部列表。"
                    "返回满足所有前置任务先于依赖方执行的任务列表；同一时刻有多个就绪任务时必须按任务名字典序升序输出；"
                    "若存在环依赖（含自环）则抛出 ValueError。"
                ),
                "entry_point": "build_execution_plan",
                "source": "custom-multifile-v1",
                "initial_files": {
                    "scheduler/__init__.py": "from .planner import build_execution_plan\n\n__all__ = ['build_execution_plan']\n",
                    "scheduler/graph.py": (
                        "def normalize_graph(deps: dict[str, list[str]]) -> dict[str, list[str]]:\n"
                        "    for task, reqs in deps.items():\n"
                        "        reqs.sort()\n"
                        "    return deps\n"
                    ),
                    "scheduler/planner.py": (
                        "from .graph import normalize_graph\n\n"
                        "def build_execution_plan(deps: dict[str, list[str]]) -> list[str]:\n"
                        "    graph = normalize_graph(deps)\n"
                        "    indegree = {node: 0 for node in graph}\n"
                        "    outgoing = {node: [] for node in graph}\n"
                        "    for task, reqs in graph.items():\n"
                        "        for req in reqs:\n"
                        "            if req in outgoing:\n"
                        "                outgoing[task].append(req)\n"
                        "                indegree[req] += 1\n"
                        "    ready = [n for n, d in indegree.items() if d == 0]\n"
                        "    order = []\n"
                        "    while ready:\n"
                        "        cur = ready.pop()\n"
                        "        order.append(cur)\n"
                        "        for nxt in outgoing[cur]:\n"
                        "            indegree[nxt] -= 1\n"
                        "            if indegree[nxt] == 0:\n"
                        "                ready.append(nxt)\n"
                        "    return order\n"
                    ),
                    "tests/test_public.py": (
                        "from scheduler import build_execution_plan\n\n"
                        "def test_single_node():\n"
                        "    assert build_execution_plan({'build': []}) == ['build']\n"
                    ),
                },
            },
            "reference_files": {
                "scheduler/__init__.py": "from .planner import build_execution_plan\n\n__all__ = ['build_execution_plan']\n",
                "scheduler/graph.py": (
                    "def normalize_graph(deps: dict[str, list[str]]) -> dict[str, set[str]]:\n"
                    "    graph: dict[str, set[str]] = {}\n"
                    "    for task, reqs in deps.items():\n"
                    "        graph.setdefault(task, set()).update(reqs)\n"
                    "        for req in reqs:\n"
                    "            graph.setdefault(req, set())\n"
                    "    return graph\n"
                ),
                "scheduler/planner.py": (
                    "import heapq\n"
                    "from .graph import normalize_graph\n\n"
                    "def build_execution_plan(deps: dict[str, list[str]]) -> list[str]:\n"
                    "    graph = normalize_graph(deps)\n"
                    "    indegree = {node: len(reqs) for node, reqs in graph.items()}\n"
                    "    dependents: dict[str, list[str]] = {node: [] for node in graph}\n"
                    "    for task, reqs in graph.items():\n"
                    "        for req in reqs:\n"
                    "            dependents[req].append(task)\n"
                    "    ready = sorted(n for n, d in indegree.items() if d == 0)\n"
                    "    heapq.heapify(ready)\n"
                    "    order = []\n"
                    "    while ready:\n"
                    "        cur = heapq.heappop(ready)\n"
                    "        order.append(cur)\n"
                    "        for nxt in dependents[cur]:\n"
                    "            indegree[nxt] -= 1\n"
                    "            if indegree[nxt] == 0:\n"
                    "                heapq.heappush(ready, nxt)\n"
                    "    if len(order) != len(graph):\n"
                    "        raise ValueError('cyclic dependency detected')\n"
                    "    return order\n"
                ),
            },
            "hidden": (
                "import pytest\n"
                "from scheduler import build_execution_plan\n\n"
                "def test_hidden_scheduler():\n"
                "    raw = {'deploy': ['test', 'lint'], 'test': ['compile']}\n"
                "    snapshot = {'deploy': ['test', 'lint'], 'test': ['compile']}\n"
                "    assert build_execution_plan(raw) == ['compile', 'lint', 'test', 'deploy']\n"
                "    assert raw == snapshot\n"
                "    assert build_execution_plan({}) == []\n"
                "    with pytest.raises(ValueError):\n"
                "        build_execution_plan({'a': ['b'], 'b': ['a']})\n"
                "    with pytest.raises(ValueError):\n"
                "        build_execution_plan({'self': ['self']})\n"
            ),
        },
        {
            "task": {
                "id": "pkg_bug/log_analytics",
                "kind": "fix",
                "requirement": (
                    "修复 logstats 包的日志解析与路由聚合缺陷：logstats.summarize_routes(lines) 解析形如 "
                    "'METHOD /path status=200 latency_ms=12' 的日志行列表（忽略空行或纯空白行；格式不合法、status 或 latency_ms 非整数、或 latency_ms < 0 时抛出 ValueError）。"
                    "按 'METHOD /path' 聚合返回新字典，每项为 {'count': int, 'errors': int, 'avg_ms': float, 'max_ms': int}："
                    "status >= 500 计入 errors，avg_ms 保留 2 位小数，latency_ms=0 的零延迟记录必须正常统计，多次调用之间不得共享可变状态。"
                ),
                "entry_point": "summarize_routes",
                "source": "custom-multifile-v1",
                "initial_files": {
                    "logstats/__init__.py": "from .aggregator import summarize_routes\n\n__all__ = ['summarize_routes']\n",
                    "logstats/parser.py": (
                        "def parse_line(line: str) -> tuple[str, int, int]:\n"
                        "    parts = line.split()\n"
                        "    if len(parts) != 4:\n"
                        "        raise ValueError('bad format')\n"
                        "    method, path, st_part, lat_part = parts\n"
                        "    if not st_part.startswith('status=') or not lat_part.startswith('latency_ms='):\n"
                        "        raise ValueError('missing fields')\n"
                        "    status = int(st_part.split('=', 1)[1])\n"
                        "    latency = int(lat_part.split('=', 1)[1])\n"
                        "    if not latency or latency < 0:\n"
                        "        raise ValueError('invalid latency')\n"
                        "    return f'{method} {path}', status, latency\n"
                    ),
                    "logstats/aggregator.py": (
                        "from .parser import parse_line\n\n"
                        "def summarize_routes(lines: list[str], _acc={}) -> dict[str, dict]:\n"
                        "    for line in lines:\n"
                        "        route, status, latency = parse_line(line)\n"
                        "        bucket = _acc.setdefault(route, {'count': 0, 'errors': 0, 'total_ms': 0, 'max_ms': 0})\n"
                        "        bucket['count'] += 1\n"
                        "        if status > 500:\n"
                        "            bucket['errors'] += 1\n"
                        "        bucket['total_ms'] += latency\n"
                        "        bucket['max_ms'] = max(bucket['max_ms'], latency)\n"
                        "    return {r: {'count': b['count'], 'errors': b['errors'], 'avg_ms': b['total_ms'] // b['count'], 'max_ms': b['max_ms']}\n"
                        "            for r, b in _acc.items()}\n"
                    ),
                    "tests/test_public.py": (
                        "from logstats import summarize_routes\n\n"
                        "def test_single_line():\n"
                        "    res = summarize_routes(['GET /health status=200 latency_ms=10'])\n"
                        "    assert res['GET /health']['count'] == 1\n"
                    ),
                },
            },
            "reference_files": {
                "logstats/__init__.py": "from .aggregator import summarize_routes\n\n__all__ = ['summarize_routes']\n",
                "logstats/parser.py": (
                    "def parse_line(line: str) -> tuple[str, int, int]:\n"
                    "    parts = line.strip().split()\n"
                    "    if len(parts) != 4:\n"
                    "        raise ValueError('bad format')\n"
                    "    method, path, st_part, lat_part = parts\n"
                    "    if not st_part.startswith('status=') or not lat_part.startswith('latency_ms='):\n"
                    "        raise ValueError('missing fields')\n"
                    "    status = int(st_part.split('=', 1)[1])\n"
                    "    latency = int(lat_part.split('=', 1)[1])\n"
                    "    if latency < 0:\n"
                    "        raise ValueError('negative latency')\n"
                    "    return f'{method} {path}', status, latency\n"
                ),
                "logstats/aggregator.py": (
                    "from .parser import parse_line\n\n"
                    "def summarize_routes(lines: list[str]) -> dict[str, dict]:\n"
                    "    acc: dict[str, dict] = {}\n"
                    "    for raw in lines:\n"
                    "        if not raw or not raw.strip():\n"
                    "            continue\n"
                    "        route, status, latency = parse_line(raw)\n"
                    "        bucket = acc.setdefault(route, {'count': 0, 'errors': 0, 'total_ms': 0, 'max_ms': 0})\n"
                    "        bucket['count'] += 1\n"
                    "        if status >= 500:\n"
                    "            bucket['errors'] += 1\n"
                    "        bucket['total_ms'] += latency\n"
                    "        bucket['max_ms'] = max(bucket['max_ms'], latency)\n"
                    "    return {\n"
                    "        r: {\n"
                    "            'count': b['count'],\n"
                    "            'errors': b['errors'],\n"
                    "            'avg_ms': round(b['total_ms'] / b['count'], 2),\n"
                    "            'max_ms': b['max_ms'],\n"
                    "        }\n"
                    "        for r, b in acc.items()\n"
                    "    }\n"
                ),
            },
            "hidden": (
                "import pytest\n"
                "from logstats import summarize_routes\n\n"
                "def test_hidden_logstats():\n"
                "    out = summarize_routes([\n"
                "        '  ',\n"
                "        'GET /api status=200 latency_ms=0',\n"
                "        'GET /api status=500 latency_ms=5',\n"
                "        'GET /api status=503 latency_ms=2',\n"
                "    ])\n"
                "    assert out == {'GET /api': {'count': 3, 'errors': 2, 'avg_ms': 2.33, 'max_ms': 5}}\n"
                "    assert summarize_routes([]) == {}\n"
                "    with pytest.raises(ValueError):\n"
                "        summarize_routes(['GET /api status=200 latency_ms=-1'])\n"
                "    with pytest.raises(ValueError):\n"
                "        summarize_routes(['BROKEN LINE'])\n"
            ),
        },
        {
            "task": {
                "id": "pkg_bug/config_merger",
                "kind": "fix",
                "requirement": (
                    "修复 confkit 包的多层配置深合并与必填路径校验缺陷：confkit.resolve_config(defaults, *overrides, required_keys=()) "
                    "将 defaults 与各层 overrides 字典按顺序递归深合并，不得修改任何输入字典或其嵌套结构。"
                    "当同键的新旧值均为 dict 时递归合并；否则新值（包括 False、0、''、空列表 [] 及 None）必须直接覆盖旧值。"
                    "合并后校验 required_keys（支持点号嵌套路径如 'db.host'）：若任一路径缺失或中间节点不是 dict，抛出 KeyError。"
                ),
                "entry_point": "resolve_config",
                "source": "custom-multifile-v1",
                "initial_files": {
                    "confkit/__init__.py": "from .loader import resolve_config\n\n__all__ = ['resolve_config']\n",
                    "confkit/merge.py": (
                        "def deep_merge(base: dict, override: dict) -> dict:\n"
                        "    merged = dict(base)\n"
                        "    for key, val in override.items():\n"
                        "        if isinstance(merged.get(key), dict) and isinstance(val, dict):\n"
                        "            merged[key].update(val)\n"
                        "        elif val:\n"
                        "            merged[key] = val\n"
                        "    return merged\n"
                    ),
                    "confkit/loader.py": (
                        "from .merge import deep_merge\n\n"
                        "def check_required(config: dict, required_keys) -> None:\n"
                        "    for key in required_keys:\n"
                        "        if key not in config:\n"
                        "            raise KeyError(key)\n\n"
                        "def resolve_config(defaults: dict, *overrides: dict, required_keys=()) -> dict:\n"
                        "    current = defaults\n"
                        "    for layer in overrides:\n"
                        "        current = deep_merge(current, layer)\n"
                        "    check_required(current, required_keys)\n"
                        "    return current\n"
                    ),
                    "tests/test_public.py": (
                        "from confkit import resolve_config\n\n"
                        "def test_basic_merge():\n"
                        "    assert resolve_config({'a': 1}, {'b': 2}) == {'a': 1, 'b': 2}\n"
                    ),
                },
            },
            "reference_files": {
                "confkit/__init__.py": "from .loader import resolve_config\n\n__all__ = ['resolve_config']\n",
                "confkit/merge.py": (
                    "import copy\n\n"
                    "def deep_merge(base: dict, override: dict) -> dict:\n"
                    "    merged = copy.deepcopy(base)\n"
                    "    for key, val in override.items():\n"
                    "        if isinstance(merged.get(key), dict) and isinstance(val, dict):\n"
                    "            merged[key] = deep_merge(merged[key], val)\n"
                    "        else:\n"
                    "            merged[key] = copy.deepcopy(val)\n"
                    "    return merged\n"
                ),
                "confkit/loader.py": (
                    "import copy\n"
                    "from .merge import deep_merge\n\n"
                    "def check_required(config: dict, required_keys) -> None:\n"
                    "    for dotted in required_keys:\n"
                    "        cursor = config\n"
                    "        for part in dotted.split('.'):\n"
                    "            if not isinstance(cursor, dict) or part not in cursor:\n"
                    "                raise KeyError(dotted)\n"
                    "            cursor = cursor[part]\n\n"
                    "def resolve_config(defaults: dict, *overrides: dict, required_keys=()) -> dict:\n"
                    "    current = copy.deepcopy(defaults)\n"
                    "    for layer in overrides:\n"
                    "        current = deep_merge(current, layer)\n"
                    "    check_required(current, required_keys)\n"
                    "    return current\n"
                ),
            },
            "hidden": (
                "import pytest\n"
                "from confkit import resolve_config\n\n"
                "def test_hidden_confkit():\n"
                "    base = {'db': {'host': 'localhost', 'port': 5432, 'ssl': True}, 'retries': 3, 'tags': ['v1']}\n"
                "    ov1 = {'db': {'ssl': False, 'pool': {'min': 1, 'max': 5}}, 'retries': 0}\n"
                "    ov2 = {'db': {'pool': {'min': 2}}, 'tags': []}\n"
                "    out = resolve_config(base, ov1, ov2, required_keys=('db.host', 'db.ssl', 'db.pool.max'))\n"
                "    assert out == {'db': {'host': 'localhost', 'port': 5432, 'ssl': False, 'pool': {'min': 2, 'max': 5}}, 'retries': 0, 'tags': []}\n"
                "    assert base == {'db': {'host': 'localhost', 'port': 5432, 'ssl': True}, 'retries': 3, 'tags': ['v1']}\n"
                "    with pytest.raises(KeyError):\n"
                "        resolve_config(base, required_keys=('db.missing',))\n"
                "    with pytest.raises(KeyError):\n"
                "        resolve_config({'db': 'not-a-dict'}, required_keys=('db.host',))\n"
            ),
        },
    ]
