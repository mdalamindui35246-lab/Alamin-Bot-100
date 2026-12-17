"""প্যাকেজ সম্পূর্ণ কি না: প্রয়োজনীয় ফাইল, মডিউল ও import যাচাই।"""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).parent
REQUIRED = (".env.example", ".gitignore", ".dockerignore", "Dockerfile", "docker-compose.yml",
            "render.yaml", "requirements.txt", "start.sh", "start.bat", "main.py", "config.py", "db.py",
            "product_info.txt", "banned_words.txt", "faq.json", "START_HERE_BN.md", "SETUP.md",
            "README_FREE_BN.md", "START_HERE.txt", "PRESET_ADD_BN.md", "COMBO_COMMANDS_BN.txt")


class PackageTests(unittest.TestCase):
    def test_required_files_exist(self):
        missing = [f for f in REQUIRED if not (ROOT / f).is_file()]
        self.assertEqual(missing, [])

    def test_every_registered_module_exists_with_router(self):
        src = (ROOT / "main.py").read_text(encoding="utf-8")
        names = re.findall(r'"(\w+)"', re.search(r"MODULES = \((.*?)\)", src, re.S).group(1))
        self.assertIn("promo", names)
        for name in names:
            path = ROOT / f"{name}.py"
            self.assertTrue(path.is_file(), name)
            self.assertIn("router = Router()", path.read_text(encoding="utf-8"), name)

    def test_all_local_imports_resolve(self):
        local = {p.stem for p in ROOT.glob("*.py")}
        for path in ROOT.glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                mods = ([a.name for a in node.names] if isinstance(node, ast.Import)
                        else [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
                for mod in mods:
                    top = mod.split(".")[0]
                    if top in {p.stem for p in ROOT.glob("*.py")} or top in local:
                        self.assertIn(top, local, f"{path.name}: {mod}")
        # প্রতিটি from-import করা নাম আসলেই আছে কি
        for path in ROOT.glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom) and node.module in local:
                    target = ast.parse((ROOT / f"{node.module}.py").read_text(encoding="utf-8"))
                    defined = {n.id for t in ast.walk(target) if isinstance(t, (ast.Assign, ast.AnnAssign))
                               for n in ast.walk(t) if isinstance(n, ast.Name)}
                    defined |= {t.name for t in ast.walk(target)
                                if isinstance(t, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
                    defined |= {a.asname or a.name.split(".")[0] for t in ast.walk(target)
                                if isinstance(t, (ast.Import, ast.ImportFrom)) for a in t.names}
                    for alias in node.names:
                        self.assertIn(alias.name, defined, f"{path.name}: {node.module}.{alias.name}")

    def test_requirements_cover_third_party_imports(self):
        reqs = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
        for pkg in ("aiogram", "aiohttp", "python-dotenv", "tzdata"):
            self.assertIn(pkg, reqs)

    def test_env_files_have_new_settings_and_no_secrets(self):
        for name in (".env.example",):
            text = (ROOT / name).read_text(encoding="utf-8")
            for key in ("BOT_TOKEN=", "GROUP_ID=", "PROMO_MINUTES=", "GEMINI_API_KEY="):
                self.assertIn(key, text, f"{name}: {key}")
            self.assertRegex(text, r"(?m)^BOT_TOKEN=$")
            self.assertRegex(text, r"(?m)^GEMINI_API_KEY=$")

    def test_docker_copies_everything(self):
        self.assertIn("COPY . .", (ROOT / "Dockerfile").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
