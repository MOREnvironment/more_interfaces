"""The ``limits`` section of the definition file (deployment parameters of the contract's server) is read by the contract, not by the generator: the
generator accepts it and writes the same types with or without it."""
import pytest
import yaml
from conftest import definition_path

LIMITS = [{"name": "max_age", "default": 2.0, "unit": "s", "text": "t"}]


def _write(tmp_path, name, d):
    path = tmp_path / name
    path.write_text(yaml.safe_dump(d, default_flow_style=False, allow_unicode=False), encoding="ascii")
    return path


def _generated(generator, path):
    d, _ = generator.read_definition(path)
    return generator.generate(d, "test")


def test_the_limits_section_is_accepted_and_changes_no_generated_file(generator, tmp_path):
    d = yaml.safe_load(definition_path().read_text(encoding="utf-8"))
    d.pop("limits", None)
    plain = _generated(generator, _write(tmp_path, "plain.yaml", d))
    d["limits"] = LIMITS
    assert _generated(generator, _write(tmp_path, "with.yaml", d)) == plain


def test_an_unknown_top_level_key_is_still_refused(generator, tmp_path):
    d = yaml.safe_load(definition_path().read_text(encoding="utf-8"))
    d["colour"] = "red"
    with pytest.raises(generator.DefinitionError, match="unknown key"):
        generator.read_definition(_write(tmp_path, "bad.yaml", d))
