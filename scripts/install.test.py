"""Behavioral tests for scripts/install.sh on temporary target paths."""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
INSTALLER = REPO_ROOT / "scripts" / "install.sh"


def _run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    if env:
        merged.update(env)
    return subprocess.run(
        ["bash", str(INSTALLER), *args],
        capture_output=True,
        text=True,
        env=merged,
        check=False,
    )


class InstallScriptTests(unittest.TestCase):
    def test_help_and_dry_run(self) -> None:
        p = _run("--help")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("--target", p.stdout)

        with tempfile.TemporaryDirectory(prefix="dl-install-dry-") as tmp:
            dest = Path(tmp) / "custom" / "dream-loop"
            d = _run("--target", "dir", "--dir", str(dest), "--dry-run")
            self.assertEqual(d.returncode, 0, d.stderr)
            self.assertIn("[dry-run]", d.stdout)
            self.assertFalse(dest.exists())

    def test_symlink_refuse_overwrite_then_force(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dl-install-sym-") as tmp:
            hermes_home = Path(tmp) / "hermes-profile"
            expected = hermes_home / "skills" / "creative" / "dream-loop"
            p = _run("--target", "hermes", "--mode", "symlink", env={"HERMES_HOME": str(hermes_home)})
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertTrue(expected.is_symlink())
            self.assertEqual(expected.resolve(), REPO_ROOT.resolve())
            self.assertTrue((expected / "SKILL.md").is_file())

            # Refuses without --force.
            p_refuse = _run("--target", "hermes", env={"HERMES_HOME": str(hermes_home)})
            self.assertEqual(p_refuse.returncode, 1)
            self.assertIn("--force", p_refuse.stderr)

            # Replaces cleanly with --force.
            p_force = _run("--target", "hermes", "--force", env={"HERMES_HOME": str(hermes_home)})
            self.assertEqual(p_force.returncode, 0, p_force.stderr)
            self.assertTrue(expected.is_symlink())

    def test_hermes_target_skips_when_skill_already_resolves_elsewhere(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dl-install-existing-") as tmp:
            hermes_home = Path(tmp) / "hh"
            other = hermes_home / "skills" / "other-category" / "dream-loop"
            other.mkdir(parents=True)
            (other / "SKILL.md").write_text("---\nname: dream-loop\n---\n")
            p = _run("--target", "hermes", env={"HERMES_HOME": str(hermes_home)})
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("already resolves", p.stdout)
            self.assertFalse((hermes_home / "skills" / "creative" / "dream-loop").exists())
            # --force still installs
            f = _run("--target", "hermes", "--force", env={"HERMES_HOME": str(hermes_home)})
            self.assertEqual(f.returncode, 0, f.stderr)
            self.assertTrue((hermes_home / "skills" / "creative" / "dream-loop").is_symlink())

    def test_copy_excludes_git_and_preserves_pack(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dl-install-copy-") as tmp:
            dest = Path(tmp) / "copied-skill"
            p = _run("--target", "dir", "--dir", str(dest), "--mode", "copy")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertFalse(dest.is_symlink())
            self.assertTrue((dest / "SKILL.md").is_file())
            self.assertTrue((dest / "references" / "domains" / "video-fframes.md").is_file())
            self.assertTrue((dest / "scripts" / "blowout_gate.py").is_file())
            self.assertFalse((dest / ".git").exists())

    def test_antigravity_gemini_codex_and_agents_targets(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dl-install-targets-") as tmp:
            fake_home = Path(tmp) / "home"
            fake_home.mkdir()

            p_ag = _run("--target", "antigravity", "--mode", "symlink", env={"HOME": str(fake_home)})
            self.assertEqual(p_ag.returncode, 0, p_ag.stderr)
            ag_dest = fake_home / ".gemini" / "config" / "skills" / "dream-loop"
            self.assertTrue(ag_dest.is_symlink())
            self.assertEqual(ag_dest.resolve(), REPO_ROOT.resolve())
            self.assertFalse((fake_home / ".gemini" / "skills" / "dream-loop").exists())

            p_gem = _run("--target", "gemini", "--mode", "symlink", "--force", env={"HOME": str(fake_home)})
            self.assertEqual(p_gem.returncode, 0, p_gem.stderr)
            self.assertTrue(ag_dest.is_symlink())
            self.assertEqual(ag_dest.resolve(), REPO_ROOT.resolve())

            p_codex = _run("--target", "codex", "--mode", "symlink", env={"HOME": str(fake_home)})
            self.assertEqual(p_codex.returncode, 0, p_codex.stderr)
            codex_dest = fake_home / ".codex" / "skills" / "dream-loop"
            self.assertTrue(codex_dest.is_symlink())
            self.assertEqual(codex_dest.resolve(), REPO_ROOT.resolve())

            p_agents = _run("--target", "agents", "--mode", "symlink", env={"HOME": str(fake_home)})
            self.assertEqual(p_agents.returncode, 0, p_agents.stderr)
            agents_dest = fake_home / ".agents" / "skills" / "dream-loop"
            self.assertTrue(agents_dest.is_symlink())
            self.assertEqual(agents_dest.resolve(), REPO_ROOT.resolve())


if __name__ == "__main__":
    unittest.main()
