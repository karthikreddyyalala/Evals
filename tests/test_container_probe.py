"""Container release guardrail verification is fail-closed."""
import unittest

from scripts.container_probe import validate_runtime


class ContainerProbeTests(unittest.TestCase):
    def facts(self):
        return dict(uid=10001, gid=10001, isolated=True, cwd="/data",
                    root_readonly=True, data_readonly=True, interfaces=["lo"],
                    no_new_privileges=True, effective_caps=0, permitted_caps=0,
                    bounding_caps=0, module_installed=True, version="0.3.0rc1")

    def test_expected_runtime_passes(self):
        validate_runtime(self.facts())

    def test_each_guardrail_is_required(self):
        for key, bad in (
            ("uid", 0), ("gid", 0), ("isolated", False), ("cwd", "/"),
            ("root_readonly", False), ("data_readonly", False),
            ("interfaces", ["lo", "eth0"]), ("no_new_privileges", False),
            ("effective_caps", 1), ("permitted_caps", 1), ("bounding_caps", 1),
            ("module_installed", False), ("version", ""),
        ):
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                validate_runtime({**self.facts(), key: bad})


if __name__ == "__main__":
    unittest.main()
