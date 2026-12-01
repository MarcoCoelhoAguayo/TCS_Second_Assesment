import shutil

from streamlit.testing.v1 import AppTest

from reviewer import store


def test_intake_ui_saves_then_opens_persistent_claim(tmp_path, monkeypatch):
    source_root = store.ROOT
    shutil.copytree(source_root / "data", tmp_path / "data")
    monkeypatch.setattr(store, "ROOT", tmp_path)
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
    c = store.load_claim(tmp_path, paths[0].stem)
    assert c.vendor == "Bistro test"
    assert str(c.amount) == "14.2"
    assert c.receipt == "missing"
    assert app.sidebar.selectbox[0].value == c.id
    restarted = AppTest.from_file(str(source_root / "streamlit_app.py")).run()
    assert not restarted.exception
    label = next(option for option in restarted.sidebar.selectbox[0].options if c.id in option)
    assert c.employee in label and c.vendor in label
    restarted.sidebar.selectbox[0].select(c.id).run()
    assert not restarted.exception
    assert restarted.sidebar.selectbox[0].value == c.id


def test_other_employee_and_explicit_receipt_declaration(tmp_path, monkeypatch):
    source_root = store.ROOT
    shutil.copytree(source_root / "data", tmp_path / "data")
    monkeypatch.setattr(store, "ROOT", tmp_path)
    app = AppTest.from_file(str(source_root / "streamlit_app.py")).run()
    assert not app.exception
    assert not any(item.label == "Employee name" for item in app.text_input)
    assert not any("A clear recommendation for every claim" in item.value for item in app.markdown)
    next(item for item in app.selectbox if item.label == "Employee").select("Other / directory correction").run()
    assert not app.exception
    next(item for item in app.text_input if item.label == "Employee name").set_value("New Employee")
    next(item for item in app.text_input if item.label == "Vendor").set_value("Taxi vendor")
    app.number_input[0].set_value(42)
    app.text_area[0].set_value("Taxi to the customer site for a business meeting.")
    next(item for item in app.checkbox if item.label == "Receipt provided to Finance").check().run()
    assert not app.exception
    assert list((tmp_path / "inbox").glob("*.json")) == []
    next(button for button in app.button if button.label == "Save claim").click().run()
    assert not app.exception
    paths = list((tmp_path / "inbox").glob("*.json"))
    assert len(paths) == 1
    saved = store.load_claim(tmp_path, paths[0].stem)
    assert saved.employee == "New Employee"
    assert saved.receipt == "attached"
