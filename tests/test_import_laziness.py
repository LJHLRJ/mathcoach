"""启动导入懒加载：重依赖只在真正使用时加载，不拖慢应用启动。"""
import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
DEFERRED_TOP_LEVEL_MODULES = frozenset(
    {
        "mathcoach.analytics",
        "mathcoach.board",
        "mathcoach.exam",
        "mathcoach.export.package",
        "mathcoach.insights",
        "mathcoach.mastery",
        "mathcoach.memory.dashboard",
        "mathcoach.memory.path",
        "mathcoach.memory.report",
        "mathcoach.memory.review_package",
        "mathcoach.memory.scheduler",
        "mathcoach.paths",
        "mathcoach.planner",
        "mathcoach.recall",
        "mathcoach.report",
        "mathcoach.scenario",
        "mathcoach.steps",
        "mathcoach.tutor.catalog",
        "mathcoach.tutor.mastery_store",
        "mathcoach.ui.ai_practice_page",
        "mathcoach.ui.exam_page",
        "mathcoach.ui.grade_page",
        "mathcoach.ui.milestones",
        "mathcoach.ui.settings",
        "mathcoach.ui.study_runtime",
        "mathcoach.voice",
        "mathcoach.worksheet",
    }
)


def _probe(code: str) -> str:
    """在隔离子进程中执行导入探测，避免受当前测试进程已加载模块影响。"""
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=True,
    )
    return completed.stdout.strip().splitlines()[-1]


def test_llm_import_does_not_load_openai_sdk() -> None:
    """仅导入 llm 层时不应加载 openai SDK。"""
    code = "import sys; import mathcoach.llm; print('openai' in sys.modules)"

    assert _probe(code) == "False"


def test_board_import_is_lazy_for_plotly_and_still_renders_figure() -> None:
    """导入 board 包不加载 Plotly；真正构建板书帧时才加载并能返回图形。"""
    code = (
        "import sys; import mathcoach.board; "
        "lazy = 'plotly' not in sys.modules; "
        "from mathcoach.board import CATALOG, build_frame_figure, frame_for; "
        "frame = frame_for(CATALOG, 'hs-trig-004-e1', 1); "
        "figure = build_frame_figure(frame); "
        "print(lazy, len(figure.data) > 0)"
    )

    assert _probe(code) == "True True"


def test_scenario_import_is_lazy_for_plotly_and_still_renders_figure() -> None:
    """导入 scenario 包不加载 Plotly；真正构建情境图时才加载并能返回图形。"""
    code = (
        "import sys; import mathcoach.scenario; "
        "lazy = 'plotly' not in sys.modules; "
        "from mathcoach.scenario import CATALOG, build_scenario_figure, scenario_for; "
        "spec = scenario_for(CATALOG, 'hs-func-004'); "
        "figure = build_scenario_figure(spec, {'x0': 1.0}); "
        "print(lazy, figure is not None)"
    )

    assert _probe(code) == "True True"


def test_app_top_level_imports_defer_page_scoped_modules() -> None:
    """app.py 顶层不导入按页面或模式使用的模块，只在渲染函数内按需导入。"""
    tree = ast.parse(APP_PATH.read_text(encoding="utf-8"))
    top_modules = {
        node.module
        for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.module
    }
    nested_modules = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }

    assert not (top_modules & DEFERRED_TOP_LEVEL_MODULES)
    assert DEFERRED_TOP_LEVEL_MODULES <= nested_modules


def test_settings_import_does_not_load_analytics_package() -> None:
    """仅导入设置页模块不应触发学情分析包加载。"""
    code = (
        "import sys; import mathcoach.ui.settings; "
        "print('mathcoach.analytics' in sys.modules)"
    )

    assert _probe(code) == "False"


def test_settings_import_does_not_load_steps_package() -> None:
    """仅导入设置页模块不应触发步骤包（含步骤目录加载）。"""
    code = (
        "import sys; import mathcoach.ui.settings; "
        "print('mathcoach.steps' in sys.modules)"
    )

    assert _probe(code) == "False"


def test_first_run_import_defers_settings_page_and_ui_components() -> None:
    """导入首次启动模块不加载设置页、界面组件与仓储实现。"""
    code = (
        "import sys; import mathcoach.ui.first_run; "
        "lazy = all(m not in sys.modules for m in ("
        "'mathcoach.ui.settings', 'mathcoach.ui.settings_runtime', "
        "'mathcoach.ui.motion', 'mathcoach.ui.sound', "
        "'mathcoach.ui.theme', 'mathcoach.llm', "
        "'mathcoach.memory.repository')); print(lazy)"
    )

    assert _probe(code) == "True"


def test_settings_page_module_defers_page_only_submodules() -> None:
    """导入设置页模块不加载声音、动效、主题与导出等页面专属子模块。"""
    code = (
        "import sys; import mathcoach.ui.settings; "
        "lazy = all(m not in sys.modules for m in ("
        "'mathcoach.ui.motion', 'mathcoach.ui.sound', "
        "'mathcoach.ui.theme', 'mathcoach.ui.theme_background', "
        "'mathcoach.ui.milestones', 'mathcoach.ui.knowledge_browser', "
        "'mathcoach.ui.optimization', 'mathcoach.llm', "
        "'mathcoach.memory.settings_repo', 'mathcoach.domain.fsrs', "
        "'mathcoach.analytics', 'mathcoach.backup', "
        "'mathcoach.security')); print(lazy)"
    )

    assert _probe(code) == "True"


def test_steps_package_exports_are_lazy_and_catalog_loads_on_demand() -> None:
    """导入 steps 包不立刻加载步骤目录；访问模型与存储仍保持轻量。"""
    code = (
        "import sys; import mathcoach.steps; "
        "lazy = 'mathcoach.steps.catalog' not in sys.modules; "
        "from mathcoach.steps import StepVerdict; "
        "from mathcoach.steps.store import StepStore; "
        "store_lazy = 'mathcoach.steps.catalog' not in sys.modules; "
        "from mathcoach.steps import STEP_SPECS; "
        "catalog_loaded = 'mathcoach.steps.catalog' in sys.modules; "
        "print(lazy, store_lazy, catalog_loaded, isinstance(STEP_SPECS, dict), "
        "StepVerdict.CORRECT.value)"
    )

    assert _probe(code) == "True True True True correct"


def test_memory_package_exports_are_lazy_and_page_modules_load_on_demand() -> None:
    """导入 memory 包不立刻加载页面聚合子模块；访问导出名时才按需加载。"""
    code = (
        "import sys; import mathcoach.memory; "
        "lazy = all(m not in sys.modules for m in ("
        "'mathcoach.memory.dashboard', 'mathcoach.memory.path', "
        "'mathcoach.memory.recheck', 'mathcoach.memory.report', "
        "'mathcoach.memory.repository', 'mathcoach.memory.review_package', "
        "'mathcoach.memory.scheduler')); "
        "from mathcoach.memory import Repository; "
        "repo_only = ('mathcoach.memory.dashboard' not in sys.modules "
        "and 'mathcoach.memory.path' not in sys.modules "
        "and 'mathcoach.memory.review_package' not in sys.modules); "
        "from mathcoach.memory import build_dashboard; "
        "dashboard_loaded = 'mathcoach.memory.dashboard' in sys.modules; "
        "print(lazy, repo_only, dashboard_loaded, callable(build_dashboard))"
    )

    assert _probe(code) == "True True True True"


def test_symbolic_validation_is_lazy_for_multiprocessing() -> None:
    """导入符号验证并做静态白名单检查不加载 multiprocessing。"""
    code = (
        "import sys; from mathcoach.verify.symbolic import validate_expression; "
        "lazy = 'multiprocessing' not in sys.modules; "
        "print(lazy, validate_expression('x + 1', {'x'}))"
    )

    assert _probe(code) == "True None"


def test_mastery_package_exports_are_lazy_and_speed_loads_on_demand() -> None:
    """导入 mastery 包不立刻加载 KC 视图与修复模块；按需访问时才加载。"""
    code = (
        "import sys; import mathcoach.mastery; "
        "lazy = all(m not in sys.modules for m in ("
        "'mathcoach.mastery.kc_view', 'mathcoach.mastery.repair', "
        "'mathcoach.mastery.speed', 'mathcoach.tutor.kc_graph')); "
        "from mathcoach.mastery import observation_weight; "
        "speed_only = ('mathcoach.mastery.speed' in sys.modules "
        "and 'mathcoach.mastery.kc_view' not in sys.modules "
        "and 'mathcoach.mastery.repair' not in sys.modules); "
        "from mathcoach.mastery import build_repair_plan; "
        "repair_loaded = 'mathcoach.mastery.repair' in sys.modules; "
        "print(lazy, speed_only, repair_loaded, callable(build_repair_plan))"
    )

    assert _probe(code) == "True True True True"


def test_settings_import_does_not_load_page_only_ui_modules() -> None:
    """仅导入设置页模块不加载年级页与专注音频等页面专用模块。"""
    code = (
        "import sys; import mathcoach.ui.settings; "
        "print('mathcoach.ui.grade_page' not in sys.modules "
        "and 'mathcoach.ui.focus_audio' not in sys.modules)"
    )

    assert _probe(code) == "True"


def test_knowledge_browser_defers_learning_and_study_modules() -> None:
    """导入知识点浏览不加载学习页面与学习存储；渲染时才按需导入。"""
    code = (
        "import sys; import mathcoach.ui.knowledge_browser; "
        "lazy = all(m not in sys.modules for m in ("
        "'mathcoach.ui.learning_page', 'mathcoach.learning', "
        "'mathcoach.study', 'mathcoach.ui.study_runtime', "
        "'mathcoach.recall')); "
        "print(lazy)"
    )

    assert _probe(code) == "True"


def test_tutor_package_exports_are_lazy_and_catalog_loads_on_demand() -> None:
    """导入 tutor 包不立刻加载 KC 目录与教学管线；访问导出名时才按需加载。"""
    code = (
        "import sys; import mathcoach.tutor; "
        "lazy = all(m not in sys.modules for m in ("
        "'mathcoach.tutor.attempts', 'mathcoach.tutor.catalog', "
        "'mathcoach.tutor.gate', 'mathcoach.tutor.generation', "
        "'mathcoach.tutor.lesson', 'mathcoach.tutor.mastery_store', "
        "'mathcoach.tutor.models', 'mathcoach.tutor.pipeline')); "
        "from mathcoach.tutor import KC_BY_ID; "
        "catalog_only = ('mathcoach.tutor.catalog' in sys.modules "
        "and 'mathcoach.tutor.gate' not in sys.modules "
        "and 'mathcoach.tutor.pipeline' not in sys.modules); "
        "print(lazy, catalog_only, bool(KC_BY_ID))"
    )

    assert _probe(code) == "True True True"


def test_dialog_package_exports_are_lazy_and_catalog_loads_on_demand() -> None:
    """导入 dialog 包不立刻解析追问目录；访问存储与构建器时才按需加载。"""
    code = (
        "import sys; import mathcoach.tutor.dialog; "
        "lazy = all(m not in sys.modules for m in ("
        "'mathcoach.tutor.dialog.builder', 'mathcoach.tutor.dialog.catalog', "
        "'mathcoach.tutor.dialog.judge', 'mathcoach.tutor.dialog.wording', "
        "'mathcoach.tutor.catalog')); "
        "from mathcoach.tutor.dialog import DialogStore; "
        "store_only = ('mathcoach.tutor.dialog.store' in sys.modules "
        "and 'mathcoach.tutor.dialog.catalog' not in sys.modules); "
        "from mathcoach.tutor.dialog import build_follow_up; "
        "catalog_loaded = 'mathcoach.tutor.dialog.catalog' in sys.modules; "
        "print(lazy, store_only, catalog_loaded, callable(build_follow_up))"
    )

    assert _probe(code) == "True True True True"


def test_engine_import_defers_dialog_catalog_and_builder() -> None:
    """导入会话引擎不加载追问目录、构建器与 KC 目录。"""
    code = (
        "import sys; import mathcoach.session.engine; "
        "print('mathcoach.tutor.dialog.catalog' not in sys.modules "
        "and 'mathcoach.tutor.dialog.builder' not in sys.modules "
        "and 'mathcoach.tutor.catalog' not in sys.modules)"
    )

    assert _probe(code) == "True"


def test_optimization_package_and_ui_defer_engine_until_used() -> None:
    """导入优化界面与启动接入不加载执行引擎、平台服务与动作模块。"""
    code = (
        "import sys; import mathcoach.ui.optimization; "
        "import mathcoach.optimization.startup; "
        "lazy = all(m not in sys.modules for m in ("
        "'mathcoach.optimization.engine', "
        "'mathcoach.optimization.platform_service', "
        "'mathcoach.optimization.preview', "
        "'mathcoach.optimization.rollback', "
        "'mathcoach.optimization.self_heal', "
        "'mathcoach.optimization.prewarm', "
        "'mathcoach.optimization.audit')); "
        "from mathcoach.optimization import run_actions, ACTION_ORDER; "
        "engine_loaded = 'mathcoach.optimization.engine' in sys.modules; "
        "print(lazy, engine_loaded, callable(run_actions), len(ACTION_ORDER) > 0)"
    )

    assert _probe(code) == "True True True True"
