"""确定性出题模板：覆盖跨学段代表知识点，答案由公式直接推导。"""
from __future__ import annotations

import random
from collections.abc import Callable
from fractions import Fraction

from ..domain.models import ExerciseKind, KnowledgeCard
from .models import (
    DIFFICULTIES,
    KIND_FOR_UI,
    UI_TYPES,
    GeneratedQuestion,
)

_TRIPLES: tuple[tuple[int, int, int, int], ...] = (
    (3, 5, 4, 5),
    (5, 13, 12, 13),
    (8, 17, 15, 17),
    (7, 25, 24, 25),
)


def _fraction_text(value: Fraction) -> str:
    if value.denominator == 1:
        return str(value.numerator)
    return f"{value.numerator}/{value.denominator}"


def _number_distractors(answer: int, rng: random.Random) -> list[str]:
    candidates = [
        answer + 1,
        answer - 1,
        answer + 2,
        answer * 2,
        answer + 3,
    ]
    result: list[str] = []
    for item in candidates:
        text = str(item)
        if text != str(answer) and text not in result:
            result.append(text)
        if len(result) >= 3:
            break
    while len(result) < 3:
        extra = answer + len(result) + 4
        if str(extra) not in result and extra != answer:
            result.append(str(extra))
    return result[:3]


def _fraction_distractors(
    answer: str, numerator: int, denominator: int
) -> list[str]:
    candidates = [
        f"{denominator}/{numerator}" if numerator != denominator else "0",
        f"-{numerator}/{denominator}",
        f"{numerator}/{denominator + 1}",
        f"{numerator + 1}/{denominator}",
        f"{max(1, numerator - 1)}/{denominator}",
    ]
    result: list[str] = []
    for item in candidates:
        if item != answer and item not in result:
            result.append(item)
        if len(result) >= 3:
            break
    return result[:3]


def _options(answer: str, distractors: list[str], rng: random.Random) -> tuple[str, ...]:
    unique: list[str] = []
    for item in [answer, *distractors]:
        if item not in unique:
            unique.append(item)
    index = 1
    while len(unique) < 4:
        extra = f"{answer}+{index}" if index > 1 else f"其他（{index}）"
        if extra not in unique:
            unique.append(extra)
        index += 1
    rng.shuffle(unique)
    return tuple(unique)


def _build(
    *,
    card: KnowledgeCard,
    ui_type: str,
    difficulty: str,
    stem: str,
    answer: str,
    steps: tuple[str, ...],
    distractors: list[str],
    rng: random.Random,
    template_id: str,
    accepted: tuple[str, ...] = (),
) -> GeneratedQuestion:
    kind = KIND_FOR_UI[ui_type]
    options = (
        _options(answer, distractors, rng) if kind is ExerciseKind.CHOICE else ()
    )
    outline = " ".join(steps)
    error = (
        f"错因提示：请先回看「{card.name}」的定义与关键步骤，"
        f"再对照分步解析检查出错位置。"
    )
    return GeneratedQuestion(
        question_id="",
        exercise_id="",
        card_id=card.id,
        kc_name=card.name,
        ui_type=ui_type,
        kind=kind,
        difficulty=difficulty,
        stem=stem,
        options=options,
        answer=answer,
        accepted=accepted if kind is ExerciseKind.FILL else (),
        solution_steps=steps,
        solution_outline=outline,
        error_analysis=error,
        template_id=template_id,
        source="template",
        verified=True,
    )


def _line_question(card, ui_type, difficulty, rng):
    if difficulty == "基础":
        k = rng.randint(1, 5)
        b = rng.randint(1, 6)
    elif difficulty == "进阶":
        k = rng.choice([-3, -2, 2, 3, 4])
        b = rng.randint(-6, 6)
    else:
        k = rng.choice([-5, -4, 4, 5, 6])
        b = rng.choice([-8, -5, 5, 7, 9])
    if ui_type == "应用题":
        k = abs(k) or 2
        b = abs(b)
    linear = f"y={k}x{b:+d}"
    if ui_type == "应用题":
        answer = f"y={k}x+{b}" if b >= 0 else f"y={k}x{b}"
        return _build(
            card=card,
            ui_type=ui_type,
            difficulty=difficulty,
            stem=(
                f"某打印店收费：每次基础费 {b} 元，每打印 1 页收费 {k} 元。"
                f"设打印 x 页的费用为 y 元，写出 y 与 x 的关系式（用 y=... 表示）。"
            ),
            answer=answer,
            accepted=(f"y={b}+{k}x",),
            steps=(
                "总费用由基础费与打印页数费用两部分组成。",
                f"每页 {k} 元，打印 x 页的费用为 {k}x 元，再加基础费 {b} 元，得 {answer}。",
            ),
            distractors=[],
            rng=rng,
            template_id="hs-analytic-001",
        )
    if ui_type == "计算":
        answer = str(k + b)
        return _build(
            card=card,
            ui_type=ui_type,
            difficulty=difficulty,
            stem=(
                f"已知直线 {linear}，求该直线的斜率与 y 轴截距之和。"
            ),
            answer=answer,
            steps=(
                f"由斜截式 y=kx+b 可知斜率 k={k}，y 轴截距 b={b}。",
                f"两者之和为 {k}+({b})={answer}。",
            ),
            distractors=_number_distractors(int(answer), rng),
            rng=rng,
            template_id="hs-analytic-001",
        )
    answer = str(k)
    return _build(
        card=card,
        ui_type=ui_type,
        difficulty=difficulty,
        stem=f"直线 {linear} 的斜率是（ ）。",
        answer=answer,
        steps=(
            "把直线写成斜截式 y=kx+b。",
            f"x 的系数即为斜率，所以 k={k}。",
        ),
        distractors=_number_distractors(k, rng),
        rng=rng,
        template_id="hs-analytic-001",
    )


def _circle_question(card, ui_type, difficulty, rng):
    if difficulty == "基础":
        a, b, r = rng.randint(-3, 3), rng.randint(-3, 3), rng.randint(1, 5)
    elif difficulty == "进阶":
        a, b, r = rng.randint(-6, 6), rng.randint(-6, 6), rng.randint(2, 8)
    else:
        a, b, r = rng.randint(-8, 8), rng.randint(-8, 8), rng.randint(4, 12)

    def shift(var: str, value: int) -> str:
        """把平移量写成带括号的因式；负值用加号表示。"""
        sign = "+" if value < 0 else "-"
        return f"({var}{sign}{abs(value)})"

    equation = f"{shift('x', a)}²+{shift('y', b)}²={r * r}"
    if ui_type == "应用题":
        answer = str(2 * r)
        return _build(
            card=card,
            ui_type=ui_type,
            difficulty=difficulty,
            stem=(
                f"一个圆形花坛的圆心在 ({a},{b})，半径为 {r} 米，"
                "它的直径是多少米？"
            ),
            answer=answer,
            steps=(
                "圆的直径等于半径的 2 倍。",
                f"直径为 2×{r}={answer} 米。",
            ),
            distractors=_number_distractors(2 * r, rng),
            rng=rng,
            template_id="hs-analytic-002",
        )
    if ui_type == "计算":
        answer = f"({a},{b})"
        return _build(
            card=card,
            ui_type=ui_type,
            difficulty=difficulty,
            stem=f"圆 {equation} 的圆心坐标是（ ）。",
            answer=answer,
            accepted=(f"{a},{b}",),
            steps=(
                "圆的标准方程为 (x−a)²+(y−b)²=r²，圆心为 (a,b)。",
                f"对照 {equation} 得圆心坐标 ({a},{b})。",
            ),
            distractors=[],
            rng=rng,
            template_id="hs-analytic-002",
        )
    answer = str(r)
    return _build(
        card=card,
        ui_type=ui_type,
        difficulty=difficulty,
        stem=f"圆 {equation} 的半径是（ ）。",
        answer=answer,
        steps=(
            "圆的标准方程中右侧常数等于半径的平方。",
            f"r²={r * r}，所以 r={r}。",
        ),
        distractors=_number_distractors(r, rng),
        rng=rng,
        template_id="hs-analytic-002",
    )


def _set_question(card, ui_type, difficulty, rng):
    if difficulty == "基础":
        n = rng.randint(2, 4)
    elif difficulty == "进阶":
        n = rng.randint(4, 6)
    else:
        n = rng.randint(5, 7)
    answer = str(2**n)
    stem = (
        f"集合 A={{1,2,…,{n}}} 的子集个数是（ ）。"
        if ui_type != "应用题"
        else (
            f"某班有 {n} 名同学报名数学兴趣小组，每人有“参加/不参加”两种状态，"
            "共有多少种不同的报名结果？"
        )
    )
    return _build(
        card=card,
        ui_type=ui_type,
        difficulty=difficulty,
        stem=stem,
        answer=answer,
        steps=(
            f"A 中共有 {n} 个元素，每个元素都有“选入子集”和“不选入子集”两种选择。",
            f"由乘法计数原理，子集个数为 2^{n}={answer}。",
        ),
        distractors=_number_distractors(2**n, rng),
        rng=rng,
        template_id="hs-set-001",
    )


def _function_question(card, ui_type, difficulty, rng):
    if difficulty == "基础":
        a, b, x0 = rng.randint(1, 4), rng.randint(1, 6), rng.randint(1, 4)
    elif difficulty == "进阶":
        a, b, x0 = rng.choice([-3, -2, 2, 3]), rng.randint(-5, 5), rng.randint(-3, 5)
    else:
        a, b, x0 = rng.choice([-5, -3, 3, 5]), rng.randint(-8, 8), rng.randint(-4, 6)
    if ui_type == "应用题":
        a = abs(a) or 2
        b = abs(b)
        x0 = abs(x0) or 1
    answer = str(a * x0 + b)
    stem = (
        f"已知函数 f(x)={a}x{b:+d}，则 f({x0})=（ ）。"
        if ui_type != "应用题"
        else (
            f"某商店收费规则：基础费 {b} 元，每件商品 {a} 元。"
            f"购买 {x0} 件商品需要多少元？"
        )
    )
    return _build(
        card=card,
        ui_type=ui_type,
        difficulty=difficulty,
        stem=stem,
        answer=answer,
        steps=(
            f"把 x={x0} 代入对应关系：{a}×({x0})+({b})。",
            f"先算乘法 {a}×({x0})={a * x0}，再加 {b}，得 {answer}。",
        ),
        distractors=_number_distractors(int(answer), rng),
        rng=rng,
        template_id="hs-function-intro-001",
    )


def _trig_question(card, ui_type, difficulty, rng):
    sin_num, sin_den, cos_num, cos_den = rng.choice(_TRIPLES)
    # 应用题题干限定直角三角形中的锐角，余弦必为正，不能套用第二象限符号
    negative = difficulty == "挑战" and ui_type != "应用题"
    if negative:
        signed_cos = -cos_num
        quadrant = "第二象限"
    else:
        signed_cos = cos_num
        quadrant = "第一象限"
    answer_fraction = Fraction(signed_cos, cos_den)
    answer = _fraction_text(answer_fraction)
    stem = (
        f"已知 sin x={sin_num}/{sin_den}，且 x 在{quadrant}，求 cos x（用分数表示）。"
        if ui_type != "应用题"
        else (
            f"在直角三角形中，已知 sin α={sin_num}/{sin_den} 且 α 为锐角，"
            "求 cos α（用分数表示）。"
        )
    )
    steps = (
        f"由 sin²x+cos²x=1 得 cos²x=1−({sin_num}/{sin_den})²={cos_num**2}/{cos_den**2}。",
        f"按{quadrant}确定符号后，cos x={answer}。",
    )
    return _build(
        card=card,
        ui_type=ui_type,
        difficulty=difficulty,
        stem=stem,
        answer=answer,
        steps=steps,
        distractors=_fraction_distractors(answer, signed_cos, cos_den),
        rng=rng,
        template_id="hs-trig-002",
    )


def _ineq_question(card, ui_type, difficulty, rng):
    if difficulty == "基础":
        gap = 2
    elif difficulty == "进阶":
        gap = rng.randint(3, 4)
    else:
        gap = rng.randint(4, 6)
    a = rng.randint(1, 5)
    b = a + gap
    answer = str(b - a - 1)
    stem = f"不等式 (x−{a})(x−{b})<0 的解集中包含的整数个数是（ ）。"
    if ui_type == "应用题":
        stem = (
            f"某活动要求参与者的编号 x 满足 (x−{a})(x−{b})<0，"
            "符合条件的整数编号共有多少个？"
        )
    return _build(
        card=card,
        ui_type=ui_type,
        difficulty=difficulty,
        stem=stem,
        answer=answer,
        steps=(
            f"方程 (x−{a})(x−{b})=0 的两根为 {a} 和 {b}。",
            f"二次项系数为正，不等式小于 0 的解集为 {a}<x<{b}。",
            f"其中的整数为 {a + 1} 到 {b - 1}，共有 {answer} 个。",
        ),
        distractors=_number_distractors(int(answer), rng),
        rng=rng,
        template_id="hs-ineq-002",
    )


def _sequence_question(card, ui_type, difficulty, rng):
    if difficulty == "基础":
        a1, d, n = rng.randint(1, 5), rng.randint(1, 4), rng.randint(4, 8)
    elif difficulty == "进阶":
        a1, d, n = rng.randint(-4, 6), rng.randint(-3, 5) or 2, rng.randint(6, 12)
    else:
        a1, d, n = rng.randint(-8, 8), rng.choice([-5, -4, 4, 6]), rng.randint(10, 18)
    if ui_type == "应用题":
        a1 = abs(a1) or 3
        d = abs(d) or 2
    answer = str(a1 + (n - 1) * d)
    stem = (
        f"等差数列中 a1={a1}，d={d}，则第 {n} 项 a{n}=（ ）。"
        if ui_type != "应用题"
        else (
            f"某剧场第一排有 {a1} 个座位，之后每排比前一排多 {d} 个座位。"
            f"第 {n} 排有多少个座位？"
        )
    )
    return _build(
        card=card,
        ui_type=ui_type,
        difficulty=difficulty,
        stem=stem,
        answer=answer,
        steps=(
            "等差数列通项公式为 aₙ=a₁+(n−1)d。",
            f"代入 a₁={a1}，d={d}，n={n}：{a1}+({n}−1)×({d})={answer}。",
        ),
        distractors=_number_distractors(int(answer), rng),
        rng=rng,
        template_id="hs-seq-002",
    )


def _probability_question(card, ui_type, difficulty, rng):
    if difficulty == "基础":
        red, white = rng.randint(1, 3), rng.randint(1, 3)
    elif difficulty == "进阶":
        red, white = rng.randint(2, 5), rng.randint(2, 6)
    else:
        red, white = rng.randint(3, 8), rng.randint(3, 9)
    total = red + white
    answer = _fraction_text(Fraction(red, total))
    stem = (
        f"袋中有 {red} 个红球和 {white} 个白球，随机摸出一个球，"
        "摸到红球的概率是（ ）。"
    )
    if ui_type == "应用题":
        stem = (
            f"抽奖箱中有 {red} 张中奖券和 {white} 张不中奖券，"
            "随机抽取一张，抽中中奖券的概率是（ ）。"
        )
    return _build(
        card=card,
        ui_type=ui_type,
        difficulty=difficulty,
        stem=stem,
        answer=answer,
        steps=(
            f"所有等可能结果共有 {red}+{white}={total} 个。",
            f"其中红球（中奖券）有 {red} 个，概率为 {red}/{total}={answer}。",
        ),
        distractors=_fraction_distractors(answer, red, total),
        rng=rng,
        template_id="hs-stats-002",
    )


def _limit_question(card, ui_type, difficulty, rng):
    if difficulty == "基础":
        k, m = rng.randint(1, 4), 1
    elif difficulty == "进阶":
        k, m = rng.randint(2, 7), rng.randint(1, 3)
    else:
        k, m = rng.randint(3, 9), rng.randint(2, 5)
    answer = _fraction_text(Fraction(k, m))
    stem = (
        f"求极限 lim(x→0) sin({k}x)/({m}x) 的值。"
        if ui_type != "应用题"
        else (
            f"在研究小角度变化率时需计算极限 lim(x→0) sin({k}x)/({m}x)，"
            "该极限的值是（ ）。"
        )
    )
    return _build(
        card=card,
        ui_type=ui_type,
        difficulty=difficulty,
        stem=stem,
        answer=answer,
        steps=(
            "利用重要极限 lim(t→0) sin t/t=1。",
            f"sin({k}x)/({m}x)=({k}/{m})·sin({k}x)/({k}x)，极限为 {k}/{m}={answer}。",
        ),
        distractors=_fraction_distractors(answer, k, m),
        rng=rng,
        template_id="ug-calculus-001",
    )


def _matrix_question(card, ui_type, difficulty, rng):
    if difficulty == "基础":
        a, b, c, d = (rng.randint(1, 5) for _ in range(4))
        ask = "trace"
    elif difficulty == "进阶":
        a, b, c, d = (rng.randint(-4, 6) for _ in range(4))
        ask = "det"
    else:
        a, b, c, d = (rng.randint(-6, 8) for _ in range(4))
        ask = "det"
    if ask == "trace":
        answer = str(a + d)
        stem = f"矩阵 A=[[{a},{b}],[{c},{d}]] 的迹（主对角线元素之和）是（ ）。"
        steps = (
            "矩阵的迹等于主对角线元素之和。",
            f"tr(A)={a}+{d}={answer}。",
        )
    else:
        answer = str(a * d - b * c)
        stem = f"矩阵 A=[[{a},{b}],[{c},{d}]] 的行列式是（ ）。"
        steps = (
            "二阶矩阵 [[a,b],[c,d]] 的行列式为 ad−bc。",
            f"代入得 {a}×({d})−({b})×({c})={answer}。",
        )
    if ui_type == "应用题":
        stem = (
            f"某线性变换的矩阵为 [[{a},{b}],[{c},{d}]]，"
            + ("求它的迹。" if ask == "trace" else "用它判断变换是否可逆，先求其行列式。")
        )
    return _build(
        card=card,
        ui_type=ui_type,
        difficulty=difficulty,
        stem=stem,
        answer=answer,
        steps=steps,
        distractors=_number_distractors(int(answer), rng),
        rng=rng,
        template_id="ug-linear-001",
    )


def _linear_space_question(card, ui_type, difficulty, rng):
    if difficulty == "基础":
        n = rng.randint(2, 6)
        answer = str(n)
        stem = f"实数域上 n 维向量空间 R^{n} 的维数是（ ）。"
        steps = (
            f"R^{n} 的一组基含有 {n} 个标准基向量。",
            f"因此维数为 {n}。",
        )
    elif difficulty == "进阶":
        m, n = rng.randint(2, 5), rng.randint(2, 5)
        answer = str(m * n)
        stem = f"所有 {m}×{n} 实矩阵构成的线性空间的维数是（ ）。"
        steps = (
            f"每个 {m}×{n} 矩阵有 {m}×{n} 个独立元素。",
            f"基向量个数为 {m}×{n}={answer}，所以维数为 {answer}。",
        )
    else:
        n = rng.randint(3, 6)
        answer = str(n * (n + 1) // 2)
        stem = f"{n} 阶实对称矩阵构成的线性空间的维数是（ ）。"
        steps = (
            "实对称矩阵由主对角线与上三角元素唯一确定。",
            f"独立元素个数为 {n}+{n}({n}−1)/2={answer}，所以维数为 {answer}。",
        )
    if ui_type == "应用题":
        stem = "在数据分析中需要确定参数空间维数：" + stem
    return _build(
        card=card,
        ui_type=ui_type,
        difficulty=difficulty,
        stem=stem,
        answer=answer,
        steps=steps,
        distractors=_number_distractors(int(answer), rng),
        rng=rng,
        template_id="grad-matrix-001",
    )


def _condition_number_question(card, ui_type, difficulty, rng):
    if difficulty == "基础":
        b, k = rng.randint(1, 4), rng.randint(2, 5)
    elif difficulty == "进阶":
        b, k = rng.randint(2, 6), rng.randint(3, 8)
    else:
        b, k = rng.randint(3, 8), rng.randint(4, 11)
    a = b * k
    answer = _fraction_text(Fraction(a, b))
    stem = (
        f"对角矩阵 A=diag({a},{b})（a>b>0），在 2-范数下的条件数 "
        "cond₂(A)=（ ）。"
    )
    if ui_type == "应用题":
        stem = (
            f"某测量模型的系数矩阵为 diag({a},{b})，其 2-范数条件数是多少"
            "（条件数越大表示误差放大越明显）？"
        )
    return _build(
        card=card,
        ui_type=ui_type,
        difficulty=difficulty,
        stem=stem,
        answer=answer,
        steps=(
            f"对角矩阵的 2-范数为最大对角元 {a}，逆矩阵的 2-范数为 1/{b}。",
            f"条件数 cond₂(A)=‖A‖₂·‖A⁻¹‖₂={a}×(1/{b})={answer}。",
        ),
        distractors=_fraction_distractors(answer, a, b),
        rng=rng,
        template_id="grad-numerical-001",
    )


def _complex_question(card, ui_type, difficulty, rng):
    if difficulty == "基础":
        a, b, c, d = (rng.randint(1, 5) for _ in range(4))
        operation = "add_real"
    elif difficulty == "进阶":
        a, b, c, d = (rng.randint(-4, 6) for _ in range(4))
        operation = "mul_real"
    else:
        a, b, c, d = (rng.randint(-6, 8) for _ in range(4))
        operation = "mul_imag"
    if operation == "add_real":
        answer = str(a + c)
        stem = f"复数 ({a}+{b}i)+({c}+{d}i) 的实部是（ ）。"
        steps = (
            "复数加法时实部与实部相加、虚部与虚部相加。",
            f"实部为 {a}+{c}={answer}。",
        )
    elif operation == "mul_real":
        answer = str(a * c - b * d)
        stem = f"复数 ({a}+{b}i)({c}+{d}i) 的实部是（ ）。"
        steps = (
            "按多项式展开：实数部分为 ac−bd，虚数部分为 (ad+bc)i。",
            f"实部为 {a}×{c}−{b}×{d}={answer}。",
        )
    else:
        answer = str(a * d + b * c)
        stem = f"复数 ({a}+{b}i)({c}+{d}i) 的虚部系数是（ ）。"
        steps = (
            "按多项式展开：实部为 ac−bd，虚部系数为 ad+bc。",
            f"虚部系数为 {a}×{d}+{b}×{c}={answer}。",
        )
    if ui_type == "应用题":
        stem = "在交流电路阻抗计算中，" + stem
    return _build(
        card=card,
        ui_type=ui_type,
        difficulty=difficulty,
        stem=stem,
        answer=answer,
        steps=steps,
        distractors=_number_distractors(int(answer), rng),
        rng=rng,
        template_id="hs-complex-002",
    )


_TEMPLATE_FUNCS: dict[str, Callable[..., GeneratedQuestion]] = {
    "hs-analytic-001": _line_question,
    "hs-analytic-002": _circle_question,
    "hs-set-001": _set_question,
    "hs-function-intro-001": _function_question,
    "hs-trig-002": _trig_question,
    "hs-ineq-002": _ineq_question,
    "hs-seq-002": _sequence_question,
    "hs-stats-002": _probability_question,
    "ug-calculus-001": _limit_question,
    "ug-linear-001": _matrix_question,
    "grad-matrix-001": _linear_space_question,
    "grad-numerical-001": _condition_number_question,
    "hs-complex-002": _complex_question,
}

TEMPLATE_CARD_IDS: tuple[str, ...] = tuple(_TEMPLATE_FUNCS.keys())


def has_template(card_id: str) -> bool:
    """该知识点是否有本地确定性出题模板。"""
    return card_id in _TEMPLATE_FUNCS


def generate_from_template(
    card: KnowledgeCard,
    *,
    ui_type: str,
    difficulty: str,
    index: int = 0,
    seed: str | None = None,
) -> GeneratedQuestion:
    """按知识点模板生成一道题；同参数同种子结果确定。"""
    if ui_type not in UI_TYPES:
        raise ValueError(f"不支持的题型：{ui_type}")
    if difficulty not in DIFFICULTIES:
        raise ValueError(f"不支持的难度：{difficulty}")
    func = _TEMPLATE_FUNCS.get(card.id)
    if func is None:
        raise KeyError(f"知识点 {card.id} 暂无本地模板")
    rng = random.Random(f"{card.id}|{ui_type}|{difficulty}|{index}|{seed or ''}")
    return func(card, ui_type, difficulty, rng)


def template_ids() -> tuple[str, ...]:
    """返回全部模板覆盖的知识点 ID。"""
    return TEMPLATE_CARD_IDS
