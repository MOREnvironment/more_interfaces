"""The generator reads the vehicle API definition file and nothing else; the committed types are what it writes from that file."""
import ast
import hashlib
import subprocess
import sys

from conftest import ROOT, definition_path, generated_interface_paths

FORBIDDEN = ("more_generic_models", "more_vehicle_contract", "more_transformations")


def _first_line_dropped(text):
    return text.split("\n", 1)[1]


def test_types_from_the_exported_definition_are_byte_identical(generator, definition, tmp_path):
    """Every .msg, .srv and .action generated from the file equals the committed one except the first comment line, and the list of files is the same."""
    parsed, _ = generator.read_definition(definition)
    commit, _digest = generator.read_stamp()
    files = generator.generate(parsed, generator.source_text(commit))
    committed = {str(p.relative_to(ROOT)) for p in generated_interface_paths()} | {"cmake/interface_files.cmake"}
    assert set(files) == committed, (sorted(set(files) - committed), sorted(committed - set(files)))
    differing = [p for p, text in sorted(files.items()) if _first_line_dropped((ROOT / p).read_text()) != _first_line_dropped(text)]
    assert not differing, differing


def test_the_stamp_names_the_commit_and_the_hash_of_the_definition_file(generator, definition):
    commit, digest = generator.read_stamp()
    assert len(commit) == 40 and set(commit) <= set("0123456789abcdef")
    assert digest == hashlib.sha256(definition_path().read_bytes()).hexdigest(), "GENERATED_FROM names another definition file"
    for p in generated_interface_paths():
        assert commit[:8] in p.read_text().splitlines()[0], p


def test_the_generator_imports_nothing_from_the_simulation_library_or_the_contract(definition):
    tree = ast.parse((ROOT / "tools" / "generate_interfaces.py").read_text())
    named = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            named |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            named.add((node.module or "").split(".")[0])
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "import_module":
            raise AssertionError("the generator imports modules by name")
    assert not named & set(FORBIDDEN), named
    # and at run time: a full generation loads none of them
    code = ("import importlib.util, sys; s = importlib.util.spec_from_file_location('g', sys.argv[1]); m = importlib.util.module_from_spec(s); "
            "s.loader.exec_module(m); d, _ = m.read_definition(sys.argv[2]); m.generate(d, 'x'); "
            f"bad = [n for n in sys.modules if n.split('.')[0] in {FORBIDDEN!r}]; sys.exit(1 if bad else 0)")
    done = subprocess.run([sys.executable, "-I", "-c", code, str(ROOT / "tools" / "generate_interfaces.py"), str(definition)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_check_passes_on_the_committed_files(definition):
    done = subprocess.run([sys.executable, str(ROOT / "tools" / "generate_interfaces.py"), "--definition", str(definition), "--check"], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_every_order_and_report_has_a_message_and_the_unions_name_them(generator, definition):
    d, _ = generator.read_definition(definition)
    names = {p.stem for p in (ROOT / "msg").glob("*.msg")}
    assert {m["name"] for m in d["messages"]} | {u["name"] for u in d["unions"]} <= names
    for u in d["unions"]:
        text = (ROOT / "msg" / f"{u['name']}.msg").read_text()
        for member in u["members"]:
            assert f"{member}[<=1] {generator.snake(member)}" in text
            assert member in {m["name"] for m in d["messages"]}


def test_the_generator_refuses_a_definition_that_contradicts_itself(generator, definition, tmp_path):
    import copy

    import pytest
    import yaml
    base, _ = generator.read_definition(definition)

    def duplicate_field(d):
        d["messages"][0]["fields"].append(dict(d["messages"][0]["fields"][0]))

    def unknown_member(d):
        d["unions"][0]["members"].append("NoSuchMessage")

    def absence_key(d):
        f = next(f for m in d["messages"] for f in m["fields"] if "absence" in f)
        f["absence"]["guess"] = 1

    def twice(d):
        d["services"].append(dict(d["services"][0]))

    def twice_action(d):
        action = {"name": "Twice", "doc": [], "goal": [], "result": [], "feedback": []}
        d["actions"] += [action, dict(action)]

    def placed_after_nothing(d):
        next(m for m in d["messages"] if m.get("envelope"))["envelope"][0]["after"] = "nothing"

    for change in (duplicate_field, unknown_member, absence_key, twice, twice_action, placed_after_nothing):
        d = copy.deepcopy(base)
        change(d)
        path = tmp_path / f"{change.__name__}.yaml"
        path.write_text(yaml.safe_dump(d))
        with pytest.raises(generator.DefinitionError):
            generator.read_definition(path)


def test_a_message_field_missing_from_the_file_changes_the_output(generator, definition):
    d, _ = generator.read_definition(definition)
    before = generator.generate(d, "x")
    d["messages"][0]["fields"] = d["messages"][0]["fields"][:-1]
    assert generator.generate(d, "x") != before


def test_the_generator_refuses_a_spare_place_or_a_mapping_the_definition_does_not_support(generator, definition, tmp_path):
    import copy

    import pytest
    import yaml
    base, _ = generator.read_definition(definition)

    def spare_place_names_no_message(d):
        next(u for u in d["unions"] if u.get("extension"))["extension"] = "NoSuchMessage"

    def spare_member_is_no_message(d):
        next(u for u in d["unions"] if u.get("extension"))["extension_members"] = ["NoSuchMessage"]

    def unknown_mapping_word(d):
        next(f for m in d["messages"] for f in m["fields"] if f.get("mapping"))["mapping"] = "nonsense"

    for change in (spare_place_names_no_message, spare_member_is_no_message, unknown_mapping_word):
        d = copy.deepcopy(base)
        change(d)
        path = tmp_path / f"{change.__name__}.yaml"
        path.write_text(yaml.safe_dump(d))
        with pytest.raises(generator.DefinitionError):
            generator.read_definition(path)
