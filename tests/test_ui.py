import shutil

from streamlit.testing.v1 import AppTest

from reviewer import storage


def test_intake_ui_saves_then_opens_persistent_claim(tmp_path, monkeypatch):
    source_root = storage.ROOT
    shutil.copytree(source_root / "data", tmp_path / "data")
    monkeypatch.setattr(storage, "ROOT", tmp_path)
    app = AppTest.from_file(str(source_root / "streamlit_app.py")).run()
    assert not app.exception
    for item in app.text_input:
        if item.label == "Vendor":
            item.set_value("Bistro test")
    app.number_input[0].set_value(14.2)
    app.text_area[0].set_value("Business lunch alone during a customer visit. No alcohol.")
    next(button for button in app.button if button.label == "Save claim").click().run()
    assert not app.exception
    paths = list((tmp_path / "inbox").glob("*.json"))
    assert len(paths) == 1
    c = storage.load_claim(tmp_path, paths[0].stem)
    assert c.vendor == "Bistro test"
    assert str(c.amount) == "14.2"
    assert app.sidebar.selectbox[0].value == c.id
    restarted = AppTest.from_file(str(source_root / "streamlit_app.py")).run()
    assert not restarted.exception
    assert c.id in restarted.sidebar.selectbox[0].options
