"""The Claude adapter's view of the file system: transcripts, scratch sessions and the rules override.

An unset or empty `CLAUDE_HOME` means the default `~/.claude` for transcripts. For the rules it means no
override: `rules_override()` returns `None` and the core uses the skill bundled with the plugin.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract_kit as kit  # noqa: E402

SCRATCH_PROJECTS = (
    "-private-tmp-abc123", "-tmp-demo", "-private-var-folders-x1", "-work-demo--cache-skill-eval", "--cache-first",
)
ORDINARY_PROJECTS = (
    "-work-demo", "-work-demo-tmp-tools", "-work-demo-cache-notes", "-work-demo--cachex", "-work-demo-mycache-tools",
    "-tmpfoo", "-private-tmpx-y", "-private-vars-x", "private-tmp-x", "-home-tmp",
)


class ScratchSessionTest(kit.ContractCase):
    def transcript(self, project):
        path = os.path.join("/work/projects", project, "sess-1.jsonl")
        return self.core_attr("Transcript")(path=path, session_id="sess-1", project=project)

    def test_a_project_directory_with_a_scratch_prefix_or_a_cache_marker_is_scratch(self):
        adapter = self.claude()

        for project in SCRATCH_PROJECTS:
            with self.subTest(project=project):
                self.assertIs(adapter.is_scratch(self.transcript(project)), True)

    def test_lookalike_project_directories_are_not_scratch(self):
        adapter = self.claude()

        for project in ORDINARY_PROJECTS:
            with self.subTest(project=project):
                self.assertIs(adapter.is_scratch(self.transcript(project)), False)


class TranscriptDiscoveryTest(kit.ContractCase):
    def build_tree(self):
        projects = os.path.join(self.claude_home, "projects")
        for relative in ("-work-alpha/s2.jsonl", "-work-alpha/s1.jsonl", "-work-alpha/a.b.jsonl",
                         "-work-beta/s3.jsonl", "-tmp-scratch/s9.jsonl"):
            kit.write_text(os.path.join(projects, relative), "{}\n")
        # Everything below must be left out.
        kit.write_text(os.path.join(projects, "-work-alpha", "notes.txt"), "not a transcript\n")
        kit.write_text(os.path.join(projects, "-work-alpha", "nested", "deep.jsonl"), "{}\n")
        os.makedirs(os.path.join(projects, "-work-alpha", "folder.jsonl"))
        kit.write_text(os.path.join(projects, "loose.jsonl"), "{}\n")
        elsewhere = os.path.join(self.root, "elsewhere")
        kit.write_text(os.path.join(elsewhere, "real.jsonl"), "{}\n")
        os.symlink(os.path.join(elsewhere, "real.jsonl"), os.path.join(projects, "-work-alpha", "link.jsonl"))
        os.symlink(elsewhere, os.path.join(projects, "-work-linked"))
        return projects

    def test_transcripts_are_the_regular_jsonl_files_one_level_inside_real_project_directories_sorted(self):
        projects = self.build_tree()

        found = self.claude().transcripts()

        self.assertEqual([(t.project, t.session_id) for t in found], [
            ("-tmp-scratch", "s9"), ("-work-alpha", "a.b"), ("-work-alpha", "s1"), ("-work-alpha", "s2"),
            ("-work-beta", "s3"),
        ])
        for transcript in found:
            self.assertEqual(transcript.path, os.path.join(projects, transcript.project, transcript.session_id + ".jsonl"))

    def test_scratch_transcripts_are_included_because_the_reach_bound_counts_them(self):
        self.build_tree()

        projects = [transcript.project for transcript in self.claude().transcripts()]

        self.assertIn("-tmp-scratch", projects)

    def test_transcripts_are_core_transcripts(self):
        self.build_tree()

        found = self.claude().transcripts()

        self.assertTrue(found)
        for transcript in found:
            self.assertIsInstance(transcript, self.core_attr("Transcript"))

    def test_a_missing_projects_directory_gives_no_transcripts(self):
        self.use_env(CLAUDE_HOME=os.path.join(self.root, "no-such-home"))

        self.assertEqual(self.claude().transcripts(), [])

    def test_without_claude_home_the_transcripts_are_read_from_the_default_location_under_home(self):
        kit.write_text(os.path.join(self.home, ".claude", "projects", "-work-home", "s1.jsonl"), "{}\n")
        for value in (None, ""):
            with self.subTest(claude_home=value):
                self.use_env(CLAUDE_HOME=value)

                found = self.claude().transcripts()

                self.assertEqual([(t.project, t.session_id) for t in found], [("-work-home", "s1")])


class TranscriptLookupTest(kit.ContractCase):
    def test_the_session_id_is_the_file_name_without_its_last_extension_and_the_project_is_the_parent_directory(self):
        adapter = self.claude()
        cases = (
            ("/work/projects/-work-demo/sess-1.jsonl", "sess-1", "-work-demo"),
            ("/work/projects/-tmp-demo/a.b.jsonl", "a.b", "-tmp-demo"),
        )
        for path, session_id, project in cases:
            with self.subTest(path=path):
                found = adapter.transcript(path)

                self.assertEqual((found.path, found.session_id, found.project), (path, session_id, project))

    def test_the_lookup_is_by_name_only_so_the_file_does_not_have_to_exist(self):
        found = self.claude().transcript(os.path.join(self.root, "gone", "-private-tmp-x", "sess-1.jsonl"))

        self.assertEqual((found.session_id, found.project), ("sess-1", "-private-tmp-x"))

    def test_a_relative_path_names_its_project_after_the_working_directory(self):
        directory = self.make_dir("-work-relative")
        previous = os.getcwd()
        self.addCleanup(os.chdir, previous)
        os.chdir(directory)

        found = self.claude().transcript("sess-rel.jsonl")

        self.assertEqual((found.session_id, found.project), ("sess-rel", "-work-relative"))

    def test_the_lookup_gives_a_core_transcript(self):
        found = self.claude().transcript("/work/projects/-work-demo/sess-1.jsonl")

        self.assertIsInstance(found, self.core_attr("Transcript"))


class RulesOverrideTest(kit.ContractCase):
    def test_a_non_empty_claude_home_names_the_weekly_report_skill_directory_inside_it(self):
        self.use_env(CLAUDE_HOME=self.claude_home)

        self.assertEqual(self.claude().rules_override(), os.path.join(self.claude_home, "skills", "weekly-report"))

    def test_the_directory_is_named_even_when_it_holds_no_skill(self):
        missing = os.path.join(self.root, "no-such-home")
        self.use_env(CLAUDE_HOME=missing)

        self.assertEqual(self.claude().rules_override(), os.path.join(missing, "skills", "weekly-report"))

    def test_an_unset_or_empty_claude_home_gives_no_override_even_when_the_default_directory_holds_a_skill(self):
        kit.write_text(os.path.join(self.home, ".claude", "skills", "weekly-report", "SKILL.md"), "rules\n")
        for value in (None, ""):
            with self.subTest(claude_home=value):
                self.use_env(CLAUDE_HOME=value)

                self.assertIsNone(self.claude().rules_override())

    def test_the_claude_home_is_expanded_and_normalized_the_way_the_frozen_cli_does(self):
        # As abspath(expanduser(value)); the home directory comes from HOME.
        expected_custom = os.path.join(self.home, "custom-claude", "skills", "weekly-report")
        expected_plain = os.path.join(self.claude_home, "skills", "weekly-report")
        cases = (
            ("tilde", "~/custom-claude", expected_custom),
            ("trailing separator", self.claude_home + os.sep, expected_plain),
            ("dot segments", os.path.join(self.claude_home, "inner", "..", "."), expected_plain),
        )
        for label, value, expected in cases:
            with self.subTest(case=label):
                self.use_env(CLAUDE_HOME=value)

                self.assertEqual(self.claude().rules_override(), expected)


if __name__ == "__main__":
    unittest.main()
