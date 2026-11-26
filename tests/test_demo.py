"""Streamlit interaction checks without a separate browser dependency."""
from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_demo_replay_and_all_exceptions():
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run()
    assert not app.exception
    assert app.metric[2].value == "+20 EA"
    app.toggle[0].set_value(True).run()
    assert app.metric[2].value == "-30 EA"
    app.button[0].click().run()
    assert app.metric[2].value == "+0 EA"
    app.button[1].click().run()
    assert app.metric[2].value == "-30 EA"
    app.selectbox[0].select("Expedite · PO-2026-000002").run()
    app.button[0].click().run()
    assert app.metric[2].value == "-10 EA"
    for name in app.selectbox[-1].options:
        app.selectbox[-1].select(name).run()
        assert not app.exception and app.success[0].value == "PASS"
