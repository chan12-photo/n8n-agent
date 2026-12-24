"""Build and check the V4 workflow without n8n or real secrets. Usage: python3 -m unittest test_deploy_confirm.py"""
import importlib
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_offline(folder):
    """Load the deploy modules from a temp folder with fake settings, never the real secrets or the n8n API."""
    (folder / "tools").symlink_to(HERE / "tools")
    (folder / ".env").write_text("N8N_API_KEY=offline-test\n", encoding="utf-8")
    setup = types.ModuleType("setup_tables")
    setup.__file__ = str(folder / "setup_tables.py")
    exec(compile((HERE / "setup_tables.py").read_text(encoding="utf-8"), setup.__file__, "exec"), setup.__dict__)
    setup.existing_tables = lambda: {name: "table-" + name for name in setup.TABLES}

    def no_network(*_args, **_kwargs):
        raise AssertionError("오프라인 테스트에서 n8n API를 호출했다")
    setup.api = no_network
    sys.modules["setup_tables"] = setup
    return setup, importlib.import_module("deploy"), importlib.import_module("deploy_confirm")


class ConfirmWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.setup, cls.deploy, cls.confirm = load_offline(Path(cls.folder.name))
        ids = {"info": "info", "submit": "submit", "check": "check", "count": "count"}
        cls.v4 = cls.confirm.wf_v4(*ids.values(), {"id": "c", "name": "c"})
        cls.workflows = {"v4": cls.v4, "info": cls.deploy.wf_info(), "submit": cls.deploy.wf_submit(),
                         "check": cls.confirm.wf_check(), "count": cls.deploy.wf_count()}

    def test_connections_point_to_existing_nodes(self):
        for wf in self.workflows.values():
            names = [n["name"] for n in wf["nodes"]]
            self.assertEqual(len(names), len(set(names)))
            for source, kinds in wf["connections"].items():
                self.assertIn(source, names)
                for branches in kinds.values():
                    for target in (t for branch in branches for t in branch):
                        self.assertIn(target["node"], names)

    def test_v4_keeps_the_v3_prompt_and_model(self):
        v3 = self.deploy.wf_agent("info", "submit", "count", {"id": "c", "name": "c"}, variant="V3", webhook_path="x")
        for name in ("AI Agent", "OpenAI Chat Model", "Scope Gate", "Output"):
            pick = lambda wf: next(n for n in wf["nodes"] if n["name"] == name)["parameters"]
            self.assertEqual(pick(self.v4), pick(v3), name)

    def test_conversation_flow(self):
        seed = {name: [dict(zip([c for c, _ in spec["columns"]], row)) for row in spec["rows"]]
                for name, spec in self.setup.TABLES.items()}
        path = os.path.join(self.folder.name, "workflows.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"workflows": self.workflows, "tables": self.setup.existing_tables(), "seed": seed}, f, ensure_ascii=False)
        done = subprocess.run(["node", str(HERE / "tools" / "test_confirm_flow.js"), path], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
