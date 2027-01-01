"""Offline regression tests for adapter discovery (no site or third-party imports)."""
import importlib.util
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import host_utils


class HostRegistryTests(unittest.TestCase):
    def test_existing_adapters_are_discovered_and_legacy_exports_work(self):
        loaders, exports = host_utils._discover_adapters()
        expected = {
            "Dragonholic": (".host_dragonholic", "DRAGONHOLIC_UTILS"),
            "Mistmint Haven": (".mistmint_haven", "MISTMINT_UTILS"),
            "Tales in the Valley": (".host_titv", "TALES_IN_THE_VALLEY_UTILS"),
        }
        with patch.dict(host_utils._CACHE, {}, clear=True):
            for name, (module, export) in expected.items():
                self.assertEqual(loaders[name.casefold()], (name, module, export))
                self.assertEqual(exports[export], name)
                utils = {"split_title": lambda title: (title, "", "")}
                with patch.object(host_utils, "import_module", return_value=SimpleNamespace(**{export: utils})) as loader:
                    self.assertIs(host_utils.get_host_utils(name.upper()), utils)
                    self.assertIs(getattr(host_utils, export), utils)
                    loader.assert_called_once_with(module, "host_utils")
        self.assertNotIn("novelupdates", loaders)
        self.assertFalse(any(item[1] == ".host_nu_comments" for item in loaders.values()))
        self.assertFalse(any(item[1] == ".token_renewal" for item in loaders.values()))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "registry_fixture"
        self.root.mkdir()
        shutil.copyfile(host_utils.__file__, self.root / "__init__.py")
        self.addCleanup(self.purge_modules)

    @staticmethod
    def purge_modules():
        for name in list(sys.modules):
            if name == "registry_fixture" or name.startswith("registry_fixture."):
                sys.modules.pop(name)

    def write(self, relative, content):
        target = self.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    def registry(self):
        spec = importlib.util.spec_from_file_location(
            "registry_fixture", self.root / "__init__.py",
            submodule_search_locations=[str(self.root)],
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module

    def test_new_module_and_package_are_lazy_and_cached(self):
        self.write("host_example.py", 'HOST_ADAPTER = ("Example", "HOST_UTILS")\nHOST_UTILS = {"free": True}\n')
        self.write("example_pkg/__init__.py", 'HOST_ADAPTER = ("Other Site", "HOST_UTILS")\nHOST_UTILS = {"comments": True}\n')
        self.write("helper.py", 'raise RuntimeError("Never import a helper")\n')
        registry = self.registry()
        self.assertFalse(any(name.startswith("registry_fixture.") for name in sys.modules))
        self.assertEqual(set(registry._discover_adapters()[0]), {"example", "other site"})
        self.assertFalse(any(name.startswith("registry_fixture.") for name in sys.modules))
        utils = registry.get_host_utils(" EXAMPLE ")
        self.assertEqual(utils, {"free": True})
        self.assertIs(registry.get_host_utils("example"), utils)
        self.assertNotIn("registry_fixture.example_pkg", sys.modules)
        self.assertEqual(registry.get_host_utils("Other Site"), {"comments": True})
        self.assertNotIn("registry_fixture.helper", sys.modules)
        with self.assertRaisesRegex(KeyError, "Unknown or unimplemented host"):
            registry.get_host_utils("Missing")

    def test_duplicate_host_names_fail_clearly(self):
        self.write("first.py", 'HOST_ADAPTER = ("Example", "HOST_UTILS")\n')
        self.write("second.py", 'HOST_ADAPTER = ("example", "HOST_UTILS")\n')
        with self.assertRaisesRegex(ValueError, "Duplicate host adapter"):
            self.registry().get_host_utils("Example")

    def test_invalid_declaration_and_missing_dictionary(self):
        self.write("bad.py", 'HOST_ADAPTER = "Example"\n')
        with self.assertRaisesRegex(ValueError, "Invalid HOST_ADAPTER"):
            self.registry().get_host_utils("Example")
        self.purge_modules()
        self.write("bad.py", 'HOST_ADAPTER = ("Example", "HOST_UTILS")\n')
        with self.assertRaisesRegex(TypeError, "must export a dictionary"):
            self.registry().get_host_utils("Example")


if __name__ == "__main__":
    unittest.main()
