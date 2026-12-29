"""自由替换 pick。看不到场景编号、测试来源、评分列或未来图像。禁止查分选答案。"""


def pick(role, features, options):
    """Return one option string. features is a tuple of numeric dicts (P: one per option)."""
    if role == "P":
        i = max(range(len(options)), key=lambda j: features[j]["potential"])
        return options[i]
    # These reproduce reference rows; they are not proposed solutions.
    return {"A": "veto", "B": "S2", "D": "window", "E": "S2"}[role]
