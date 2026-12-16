"""把识别到的一行行文字排成原来的样子，并把代码和菜单、侧边栏分开。

文字行的格式是 (左, 上, 右, 下, 文字, 可信度)。
"""
import re
import statistics
import unicodedata

WIDE_MARKS = str.maketrans("（）；：，！？【】‘’“”", "();:,!?[]''\"\"")
DUNDER = re.compile(r"(?<!\w)_{1,3}(init|main|name|file|str|repr|len|call|enter|exit|iter|next|new|del|eq|hash|"
                    r"dict|class|getitem|setitem|getattr|setattr|contains|all|version)_{1,3}(?!\w)")
# 数字 1 后面可以跟的字母：1e-3、1f、1px 这些是对的，其他的 1 多半是字母 l
AFTER_ONE = re.compile(r"e\d*|[fFdDlLuUjnxX]|[uU][lL]|[iu]\d+|f\d+|st|px|dp|sp|em|rem|fr|vh|vw|pt|mm|cm|ms|s|m|h|d|[kKmMgG][bB]?")


def columns(text):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def middle(box):
    return (box[1] + box[3]) / 2


def rows_of(boxes):
    rows = []
    for box in sorted(boxes, key=middle):
        if rows:
            last = rows[-1][-1]
            if abs(middle(box) - middle(last)) < 0.5 * min(box[3] - box[1], last[3] - last[1]):
                rows[-1].append(box)
                continue
        rows.append([box])
    return [sorted(row) for row in rows]


def arrange(rows, boxes, code=False):
    """按文字在画面上的位置排版，保留缩进。code：缩进对齐到 2 或 4 的倍数。"""
    long = [b for b in boxes if columns(b[4]) >= 4] or boxes
    left = min(b[0] for b in long)
    unit = statistics.median((b[2] - b[0]) / columns(b[4]) for b in long)

    def place(box):
        # 很短的文字（比如一个花括号）框得偏宽，按中心算更准
        width = columns(box[4])
        start = box[0] if width >= 4 else (box[0] + box[2] - width * unit) / 2
        return max(0, (start - left) / unit)

    starts = [place(row[0]) for row in rows if row]
    tab = 4 if sum(abs(x - 4 * round(x / 4)) < 1 for x in starts) >= 0.85 * len(starts) else 2
    lines = []
    for row in rows:
        line = ""
        for n, box in enumerate(row):
            at = place(box)
            if code and n == 0 and abs(at - tab * round(at / tab)) < 1:
                at = tab * round(at / tab)
            space = round(at) - columns(line)
            line += " " * (space if space > 0 else (1 if line else 0)) + box[4]
        lines.append(line.rstrip())
    return lines


def layout_text(boxes):
    return "\n".join(arrange(rows_of(boxes), boxes)) if boxes else ""


def fix_line(line):
    """改正代码里常见的认错：中文标点、字母 l 认成数字 1、__init__ 少了下划线。"""
    def is_chinese(text):
        return unicodedata.east_asian_width(text) == "W" if text else False

    chars = list(line)
    for i, c in enumerate(chars):
        if c.translate(WIDE_MARKS) != c:
            before, after = line[:i].rstrip()[-1:], line[i + 1:].lstrip()[:1]
            if not is_chinese(before) and not is_chinese(after):
                chars[i] = c.translate(WIDE_MARKS)
    line = DUNDER.sub(r"__\1__", "".join(chars))
    return re.sub(r"(?<!\w)1([A-Za-z_]\w*)",
                  lambda m: m[0] if AFTER_ONE.fullmatch(m[1]) else "l" + m[1], line)


def number_columns(boxes):
    """找出编辑器的行号，返回每一列行号：[(数字, 文字行), …]，从上到下。"""
    found = []
    for box in boxes:
        # 行号有时会和后面的代码认成一行，比如「17 }」
        match = re.fullmatch(r"(\d{1,5})(\s+\S.*)?", box[4])
        if match:
            width = (box[2] - box[0]) / columns(box[4])
            found.append((int(match[1]), box, box[0] + width * len(match[1])))
    result = []
    while found:
        height = statistics.median(b[3] - b[1] for _, b, _ in found)
        best = []
        for _, _, right in found:
            near = sorted((f for f in found if abs(f[2] - right) < height * 0.6), key=lambda f: middle(f[1]))
            chain = []
            for item in near:
                if not chain or item[0] > chain[-1][0] and middle(item[1]) > middle(chain[-1][1]) + height * 0.5:
                    chain.append(item)
            if len(chain) > len(best):
                best = chain
        # 行号应该一行加一；至少 3 行才算，避免把普通数字当成行号
        steps = [b[0] - a[0] for a, b in zip(best, best[1:])]
        if len(best) < 3 or statistics.median(steps) != 1:
            break
        result.append([(number, box) for number, box, _ in best])
        found = [f for f in found if f not in best]
    return sorted(result, key=lambda column: column[0][1][0])


def split_code(boxes):
    """返回 (代码, 其他文字)。靠行号找代码；画面里没有行号时，代码是空的。"""
    boxes = list(boxes)
    codes = []
    numbers = number_columns(boxes)
    starts = [min(box[0] for _, box in column) for column in numbers] + [float("inf")]
    for column, limit in zip(numbers, starts[1:]):
        step = statistics.median((middle(b[1]) - middle(a[1])) / (b[0] - a[0]) for a, b in zip(column, column[1:]))
        pieces = []
        for _, box in column:
            boxes.remove(box)
            digits, _, rest = box[4].partition(" ")
            if rest.strip():
                width = (box[2] - box[0]) / columns(box[4])
                at = box[0] + width * (len(box[4]) - len(rest.lstrip()))
                pieces.append((at, box[1], box[2], box[3], rest.strip(), box[5]))
        edge = max(box[0] + (box[2] - box[0]) * len(str(n)) / columns(box[4]) for n, box in column)
        top, bottom = middle(column[0][1]) - step * 0.6, middle(column[-1][1]) + step * 0.6
        inside = [b for b in boxes if b[0] > edge - step * 0.2 and b[2] <= limit and top < middle(b) < bottom]
        boxes = [b for b in boxes if b not in inside]
        pieces += inside
        if not pieces:
            continue
        # 每个行号一行，没有代码的就是空行；自动换行的部分单独成行
        rows = {number: [] for number, _ in column}
        for piece in pieces:
            number, box = min(column, key=lambda c: abs(middle(c[1]) - middle(piece)))
            away = round((middle(piece) - middle(box)) / step)
            rows.setdefault(number + away * 0.001, []).append(piece)
        lines = []
        for number, line in zip(sorted(rows), arrange([sorted(rows[n]) for n in sorted(rows)], pieces, code=True)):
            line = fix_line(line)
            if re.fullmatch(r"\s*[1Il|]", line):
                line = line[:-1] + "}"  # 单独一行的右花括号常被认成 1
            lines.append(line)
        codes.append("\n".join(lines).strip("\n"))
    others = layout_text(boxes)
    if not codes:
        others = "\n".join(l if any(columns(c) == 2 and c.isalnum() for c in l) else fix_line(l) for l in others.split("\n"))
    return "\n\n".join(codes), others
