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
