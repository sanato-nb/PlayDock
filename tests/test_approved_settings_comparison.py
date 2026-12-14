"""The UI evidence tools may normalize only explicitly approved menu additions."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from capture_ui_reference import approved_settings_suffix

ROOT = Path(__file__).resolve().parents[1]


def menu_row(text="", *, separator=False, checked=False, enabled=True):
    return dict(text=text, enabled=enabled, separator=separator, checked=checked, children=[])


def test_approved_suffix_support_and_tray():
    old = [menu_row("DB 상태 확인")]
    support = menu_row("개발자 후원 버튼 표시", checked=True)
    separator = menu_row(separator=True)
    tray = menu_row("닫을 때 백그라운드 실행")
    assert approved_settings_suffix(old + [separator, support], background=False) == 2
    assert approved_settings_suffix(old + [separator, tray, support], background=True) == 3


@pytest.mark.parametrize("tray", [
    menu_row("다른 메뉴"),
    menu_row("닫을 때 백그라운드 실행", checked=True),
    menu_row("닫을 때 백그라운드 실행", enabled=False),
])
def test_unapproved_menu_suffix_rejected(tray):
    with pytest.raises(AssertionError):
        approved_settings_suffix([menu_row(separator=True), tray,
                                  menu_row("개발자 후원 버튼 표시", checked=True)], background=True)


def test_stage9_compare_preserves_menu_and_digest_contract(tmp_path):
    base = dict(python="3.12", qt="6", os="Windows", count=100,
                platform="offscreen", scale="1", commit="base",
                event_loop_closed=True, startup_window_ms=5, import_ms=2,
                rss_after_window_mb=50, detail_operation_counts={},
                settings_menu=["폴더 설정", "데이터 관리", "라이브러리 속성", "DB 상태 확인"],
                support_button=None,
                measurements={"scan":dict(digest="same", median_ms=10,
                                          cpu_ms=[2], rss_mb=[50])})
    current = dict(base, commit="current", support_button="개발자 후원",
                   settings_menu=base["settings_menu"] + ["닫을 때 백그라운드 실행", "개발자 후원 버튼 표시"])
    before, after, out = [tmp_path / f"{n}.json" for n in ("before","after","comparison")]
    before.write_text(json.dumps(base), encoding="utf-8")
    cmd = [sys.executable, str(ROOT / "scripts/stage9_compare.py"), str(before), str(after), str(out)]
    def run(value):
        after.write_text(json.dumps(value), encoding="utf-8")
        return subprocess.run(cmd, capture_output=True, text=True)
    result = run(current)
    assert result.returncode == 0, result.stderr
    assert json.loads(out.read_text(encoding="utf-8"))["same_operation_results"]
    assert run(dict(current, settings_menu=current["settings_menu"]+["예상 밖 메뉴"])).returncode != 0
    assert run(dict(current, measurements={"scan":dict(current["measurements"]["scan"], digest="different")})).returncode != 0
