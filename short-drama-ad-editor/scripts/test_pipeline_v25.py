"""v2.5 no-media regression. Never invokes generation or a real media subprocess."""
import copy
import importlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cta_localization as loc


class LocalizationTests(unittest.TestCase):
    def test_default_english_with_bilingual_title(self):
        self.assertEqual(loc.resolve_language("C:/dramas/Billionaire Heiress亿万女继承人")["code"], "en")

    def test_folder_language_variants(self):
        cases = {"剧名[泰语]": "th", "剧名-印尼语": "id", "剧名[th]": "th",
                 "剧名[id-ID]": "id", "剧名_English": "en", "剧名【越南语】": "vi",
                 "C:/泰语/剧名": "th", "C:/印尼语/剧名": "id"}
        for folder, code in cases.items():
            with self.subTest(folder=folder):
                self.assertEqual(loc.resolve_language(folder)["code"], code)

    def test_do_not_match_id_in_title(self):
        self.assertEqual(loc.resolve_language("The Hidden Bride")["code"], "en")

    def test_conflicts_block(self):
        with self.assertRaises(ValueError):
            loc.resolve_language("剧名[泰语][印尼语]")

    def test_unknown_explicit_tag_blocks(self):
        for folder in ["剧名[fr]", "剧名[法语]", "剧名[language=xx]", "C:/法语/剧名"]:
            with self.subTest(folder=folder), self.assertRaises(ValueError):
                loc.resolve_language(folder)

    def test_explicit_override(self):
        self.assertEqual(loc.resolve_language("剧名[泰语]", "id")["code"], "id")

    def test_cta_languages_are_consistent(self):
        for code in loc.PROFILES:
            cta = loc.build_cta_config("剧名", code)
            self.assertEqual(cta["language"], code)
            self.assertIn(cta["emphasis"], cta["lines"])
            self.assertEqual(cta["voice_locale"], cta["locale"])
            self.assertEqual(cta["start_seconds"], 0.5)
            self.assertEqual(cta["voice_status"], "pending")

    def test_voiceover_missing_or_wrong_language_blocks(self):
        cta = loc.build_cta_config("剧名[泰语]")
        with self.assertRaises(ValueError):
            loc.validate_voiceover(cta, None, "th")
        with patch.object(Path, "is_file", return_value=True):
            with self.assertRaises(ValueError):
                loc.validate_voiceover(cta, "pretend_voice", "en")
            with self.assertRaises(ValueError):
                loc.validate_voiceover(cta, "pretend_voice", None)
            loc.validate_voiceover(cta, "pretend_voice", "th-TH")

    def test_no_text_filter_is_valid(self):
        vf = loc.cta_video_filter(loc.build_cta_config("剧名"), add_text=False)
        self.assertFalse(vf.startswith(","))
        self.assertIn("720:1280", vf)
        self.assertNotIn("drawtext", vf)

    def test_layout_localized_and_safe(self):
        class Font:
            def getlength(self, text):
                return len(text) * 18
        with patch.object(loc, "_font", return_value=Path("C:/Windows/Fonts/tahoma.ttf")), patch("PIL.ImageFont.truetype", return_value=Font()):
            for code in ["en", "th", "id"]:
                vf = loc.cta_video_filter(loc.build_cta_config("剧名", code), cta_y=1050)
                self.assertIn("fontcolor=yellow", vf)
                self.assertIn("text_shaping=1", vf)
                self.assertIn("gte(t,0.5)", vf)
                self.assertNotIn("y=1050", vf)
                if code != "en":
                    self.assertNotIn("Watch the next episodes", vf)


class PipelineGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pipeline = importlib.import_module("pipeline_orchestrator")
        cls.fixture = tempfile.TemporaryDirectory()
        cls.source = Path(cls.fixture.name) / "剧名"
        cls.source.mkdir()
        cls.media = cls.source / "001.mp4"
        cls.media.write_bytes(b"synthetic-source")

    @classmethod
    def tearDownClass(cls):
        cls.fixture.cleanup()

    def state(self):
        source = self.source
        output = Path(self.fixture.name) / "delivery"
        return {"project": {"project_id": self.pipeline.project_identity(source), "drama_name": source.name,
                            "date": "2026.12.01", "abbr": "SYY", "edit_dir": str(source / "edit"),
                            "source_dir": str(source), "output_dir": str(output),
                            "export_dir": str(output / (source.name + "-导出"))},
                "sources": [{"name": self.media.name, "path": str(self.media),
                             "sha256": self.pipeline.sha256_file(self.media)}],
                "artifacts": {}, "tracks": {"C_covers": "done", "D_render": "done", "E_deliver": "done"}}

    def paths(self, covers=True):
        state = self.state()
        paths = []
        for i in range(1, 201):
            style = "dynamic" if i % 2 else ("pause" if i % 4 == 2 else "spinner")
            paths.append(Path(self.pipeline.standard_name(state, i, style)))
        if covers:
            paths.extend(Path(self.pipeline.standard_name(state, i, "cover")) for i in range(201, 211))
        return paths

    def test_pipeline_unmarked_folder_defaults_english(self):
        state = self.state()
        self.assertEqual(self.pipeline.ensure_cta(state)["language"], "en")
        self.assertEqual(state["cta"]["detected_from"], "default_english")

    def test_pipeline_conflicting_tag_blocks(self):
        state = self.state()
        state["project"]["source_dir"] = "C:/mock/剧名[泰语][印尼语]"
        with self.assertRaises(ValueError):
            self.pipeline.ensure_cta(state)

    def test_210_gate_checks_every_file(self):
        valid = {"width": 720, "height": 1280, "fps": 30, "duration": 10, "has_audio": True}
        with patch.object(self.pipeline, "validate_video", return_value=(valid, [])) as validator:
            report = self.pipeline.audit_paths(self.paths())
            self.assertEqual(validator.call_count, 210)
            self.assertTrue(report["complete_delivery"])
            self.assertEqual(report["distribution"], {"dynamic": 100, "pause": 50, "spinner": 50, "cover": 10})

    def test_200_is_not_complete_delivery(self):
        valid = {"duration": 10}
        with patch.object(self.pipeline, "validate_video", return_value=(valid, [])):
            report = self.pipeline.audit_paths(self.paths(False), 200)
            self.assertFalse(report["complete_delivery"])
            report = self.pipeline.audit_paths(self.paths(False))
            self.assertTrue(report["issues"])

    def test_unsampled_corruption_is_caught(self):
        def check(path, **kwargs):
            return {"duration": 10}, (["corrupt"] if "-149.mp4" in path.name else [])
        with patch.object(self.pipeline, "validate_video", side_effect=check):
            report = self.pipeline.audit_paths(self.paths())
            self.assertFalse(report["complete_delivery"])
            self.assertTrue(any("149" in error for error in report["issues"]))

    def test_duplicate_cover_index_blocks(self):
        paths = self.paths()
        paths[-1] = paths[-2]
        with patch.object(self.pipeline, "validate_video", return_value=({"duration": 10}, [])):
            self.assertTrue(self.pipeline.audit_paths(paths)["issues"])

    def test_spec_only_is_not_done(self):
        state = self.state()
        with self.assertRaises(ValueError):
            self.pipeline.completed_covers(state)

    def test_finalize_dry_run_missing_covers_never_copies(self):
        state = self.state()
        import copy
        original = copy.deepcopy(state)
        with patch.object(self.pipeline, "require_voice"), patch.object(self.pipeline, "final_highlights", return_value=[]), patch.object(self.pipeline, "copy_verified") as copier, patch.object(self.pipeline, "save_state") as saver:
            with self.assertRaises(ValueError):
                self.pipeline.finalize_delivery(state, dry_run=True)
            copier.assert_not_called()
            saver.assert_not_called()
        self.assertEqual(original, state)

    def test_200_slots_type_distribution(self):
        state = self.state()
        slots = [{"rank": i, "style": "dynamic" if i % 2 else ("pause" if i % 4 == 2 else "spinner"), "clip_id": str(i)} for i in range(1, 201)]
        state["artifacts"]["ranked_slots"] = {"project_id": state["project"]["project_id"], "slots": slots}
        self.assertEqual(len(self.pipeline.load_ranked_slots(state)), 200)
        slots[-1]["style"] = "dynamic"
        with self.assertRaises(ValueError):
            self.pipeline.load_ranked_slots(state)

    def test_finalize_210_success_dry_run_is_read_only(self):
        import copy
        state = self.state()
        state["gates"] = {"D_render": {"cta_signature": "mock-signature"}}
        original = copy.deepcopy(state)
        paths = self.paths()
        slots = [{"index": i, "style": "dynamic" if i % 2 else ("pause" if i % 4 == 2 else "spinner")} for i in range(1, 201)]
        with patch.object(self.pipeline, "require_voice"), patch.object(self.pipeline, "final_highlights", return_value=paths[:200]), patch.object(self.pipeline, "completed_covers", return_value=paths[200:]), patch.object(self.pipeline, "load_ranked_slots", return_value=slots), patch.object(self.pipeline, "audit_paths", return_value={"issues": []}), patch.object(self.pipeline, "gate_current", return_value=True), patch.object(self.pipeline, "cta_signature", return_value="mock-signature"), patch.object(self.pipeline, "preflight_copy", return_value={"hashes": "mock"}), patch.object(self.pipeline, "copy_verified") as copier, patch.object(self.pipeline, "save_state") as saver:
            report = self.pipeline.finalize_delivery(state, dry_run=True)
            self.assertEqual(report["count"], 210)
            copier.assert_not_called()
            saver.assert_not_called()
        self.assertEqual(original, state)

    def test_missing_pause_tail_blocks(self):
        state = self.state()
        with self.assertRaises(ValueError):
            self.pipeline.slot_inputs(state, {"index": 2, "style": "pause", "clip_id": "one"})


class CoverCommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cover = importlib.import_module("generate_cover_videos")

    def test_exact_spec_filename_and_language_no_media(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "exact_test_spec.json"
            spec = self.cover.generate_spec("剧名[泰语]", str(output))
            self.assertTrue(output.is_file())
            self.assertEqual(spec["status"], "spec_ready")
            self.assertEqual(spec["cta"]["language"], "th")
            self.assertEqual([v["global_index"] for v in spec["cover_videos"]], list(range(201, 211)))
            self.assertTrue(all(v["final_output"] is None for v in spec["cover_videos"]))
            self.assertEqual(list(Path(directory).glob("*.mp4")), [])

    def test_missing_covers_block_before_probe_or_render(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "spec.json"
            self.cover.generate_spec("剧名[印尼语]", str(output))
            with patch.object(self.cover.subprocess, "run") as runner, self.assertRaises(ValueError):
                self.cover.apply_cta_to_video(str(output), "missing_voice", str(Path(directory) / "outputs"), "2026.12.01", voiceover_language="id")
            runner.assert_not_called()
            self.assertFalse((Path(directory) / "outputs").exists())

    def test_no_source_audio_no_invalid_reference(self):
        cta = loc.build_cta_config("剧名", "id")
        with patch.object(self.cover, "cta_video_filter", return_value="scale=720:1280,fps=30"):
            command = self.cover._build_ffmpeg_cta("input", "voice", "output", add_text=False, cta=cta, has_source_audio=False, voiceover_duration=3)
        graph = command[command.index("-filter_complex") + 1]
        self.assertNotIn("[0:a", graph)
        self.assertNotIn("[0:v:0],", graph)
        self.assertIn("adelay=500", graph)
        self.assertIn("-n", command)

    def test_source_audio_duck_and_sync(self):
        cta = loc.build_cta_config("剧名", "th")
        with patch.object(self.cover, "cta_video_filter", return_value="scale=720:1280,fps=30"):
            command = self.cover._build_ffmpeg_cta("input", "voice", "output", cta=cta, has_source_audio=True, voiceover_duration=3)
        graph = command[command.index("-filter_complex") + 1]
        self.assertIn("volume=0.25", graph)
        self.assertIn("amix=inputs=2", graph)
        self.assertIn("afade", graph)
        self.assertIn("adelay=500", graph)

    def test_long_voice_is_not_truncated(self):
        with self.assertRaises(ValueError):
            self.cover._build_ffmpeg_cta("input", "voice", "output", cta=loc.build_cta_config("drama"), has_source_audio=False, voiceover_duration=9.6)


class ProjectIsolationTests(unittest.TestCase):
    """Two synthetic dramas only; no media generation or old project paths."""

    @classmethod
    def setUpClass(cls):
        cls.pipeline = importlib.import_module("pipeline_orchestrator")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.export = self.root / "delivery"
        self.states = []
        for name in ("Alpha[泰语]", "Beta[印尼语]"):
            source = self.root / "inputs" / name
            source.mkdir(parents=True)
            media = source / "001.mp4"
            media.write_bytes(name.encode("utf-8"))
            state = {"project": {"project_id": self.pipeline.project_identity(source),
                       "drama_name": name, "source_dir": str(source), "edit_dir": str(source / "edit"),
                       "output_dir": str(self.export), "export_dir": str(self.export / (name + "-导出"))},
                     "sources": [{"name": "001.mp4", "path": str(media),
                                  "sha256": self.pipeline.sha256_file(media)}],
                     "artifacts": {}, "tracks": {}}
            self.states.append(state)

    def test_separate_project_preflight_then_parallel(self):
        self.assertEqual(self.pipeline.validate_batch_bindings(self.states), 2)
        for state in self.states:
            source = state["sources"][0]["path"]
            self.assertEqual(self.pipeline.validate_parallel_batch(
                state, [{"source": source, "clip_id": "001", "start": 0, "end": 4}],
                Path(state["project"]["edit_dir"]) / "render"), 1)
        self.assertNotEqual(self.states[0]["project"]["project_id"], self.states[1]["project"]["project_id"])

    def test_cross_drama_source_rejected_before_render(self):
        other = self.states[1]["sources"][0]["path"]
        with patch.object(self.pipeline, "parallel_items") as workers, self.assertRaisesRegex(ValueError, "不属于本剧"):
            self.pipeline.render_highlight_batch(
                [{"source": other, "clip_id": "001", "start": 0, "end": 4}],
                Path(self.states[0]["project"]["edit_dir"]) / "render", state=self.states[0])
            workers.assert_not_called()
        workers.assert_not_called()

    def test_swapped_export_or_duplicate_drama_blocks_batch(self):
        broken = copy.deepcopy(self.states[1])
        broken["project"]["export_dir"] = self.states[0]["project"]["export_dir"]
        with self.assertRaises(ValueError):
            self.pipeline.validate_batch_bindings([self.states[0], broken])
        with self.assertRaises(ValueError):
            self.pipeline.validate_batch_bindings([self.states[0], self.states[0]])

    def test_swapped_state_or_modified_source_blocks(self):
        with self.assertRaisesRegex(ValueError, "状态目录"):
            self.pipeline.validate_project_binding(self.states[0], self.states[1]["project"]["edit_dir"])
        Path(self.states[0]["sources"][0]["path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "内容变化"):
            self.pipeline.validate_batch_bindings(self.states)

    def test_cross_drama_cover_and_plan_block(self):
        state = self.states[0]
        foreign = self.states[1]
        edit = Path(state["project"]["edit_dir"])
        edit.mkdir()
        plan = {"project_id": foreign["project"]["project_id"], "slots": []}
        state["artifacts"]["ranked_slots"] = plan
        with self.assertRaisesRegex(ValueError, "另一部剧"):
            self.pipeline.load_ranked_slots(state)
        (edit / "cover_video_spec.json").write_text(
            __import__("json").dumps({"project_id": foreign["project"]["project_id"],
                                       "drama_name": foreign["project"]["drama_name"]}), encoding="utf-8")
        state["artifacts"]["cover_spec"] = str(edit / "cover_video_spec.json")
        with self.assertRaisesRegex(ValueError, "身份不一致"):
            self.pipeline.completed_covers(state)
    def test_two_drama_cli_preflight_end_to_end_no_media(self):
        import subprocess
        import sys
        for state in self.states:
            source = state["project"]["source_dir"]
            with patch.object(self.pipeline, "probe_video", return_value={"duration": 4}), \
                 patch.object(self.pipeline, "require_voice", side_effect=ValueError("no voice in dry fixture")):
                self.pipeline.init_config(source, str(self.export), "2026.12.01")
        edits = [s["project"]["edit_dir"] for s in self.states]
        command = [sys.executable, str(Path(self.pipeline.__file__)), "preflight-batch", "--edits", *edits]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = __import__("json").loads(result.stdout)
        self.assertEqual(len(report["dramas"]), 2)
        self.assertNotEqual(report["dramas"][0]["project_id"], report["dramas"][1]["project_id"])
        self.assertFalse(self.export.exists())
        # Swap an on-disk export binding; the batch must fail before any media operation.
        state_file = Path(edits[1]) / "pipeline_state.json"
        data = __import__("json").loads(state_file.read_text(encoding="utf-8"))
        data["project"]["export_dir"] = self.states[0]["project"]["export_dir"]
        state_file.write_text(__import__("json").dumps(data, ensure_ascii=False), encoding="utf-8")
        rejected = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("阻断", rejected.stderr)
        self.assertFalse(self.export.exists())


class AutoHighlightPlanTests(unittest.TestCase):
    """十五条占位源片和词时间戳；不探测、解码或渲染媒体。"""

    def setUp(self):
        self.pipeline = importlib.import_module("pipeline_orchestrator")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        source = root / "本剧"
        source.mkdir()
        edit = source / "edit"
        (edit / "transcripts_verified").mkdir(parents=True)
        export = root / "export"
        self.state = {"project": {"project_id": self.pipeline.project_identity(source),
                      "drama_name": source.name, "source_dir": str(source), "edit_dir": str(edit),
                      "output_dir": str(export), "export_dir": str(export / "本剧-导出")},
                      "sources": [], "artifacts": {}, "tracks": {}}
        for index in range(1, 16):
            media = source / f"{index:03d}.mp4"
            media.write_bytes(f"fixture-{index}".encode())
            self.state["sources"].append({"name": media.name, "path": str(media),
                  "sha256": self.pipeline.sha256_file(media), "duration": 100.0})
            self.set_words(index, 14)

    def set_words(self, source_index, count):
        transcript = Path(self.state["project"]["edit_dir"]) / "transcripts_verified" / f"{source_index:03d}.json"
        words = [{"word": "测试", "start": i * 4 + 0.1, "end": i * 4 + 3.2} for i in range(count)]
        source_sha = self.state["sources"][source_index - 1]["sha256"]
        transcript.write_text(json.dumps({"source_sha256": source_sha, "words": words}, ensure_ascii=False), encoding="utf-8")

    def test_unbound_transcript_cannot_be_used_for_formal_auto_plan(self):
        transcript = Path(self.state["project"]["edit_dir"]) / "transcripts_verified" / "001.json"
        data = json.loads(transcript.read_text(encoding="utf-8"))
        del data["source_sha256"]
        transcript.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "缺少匹配的源片SHA256"):
            self.pipeline.create_auto_highlight_plan(self.state)
        self.assertFalse((transcript.parent.parent / "auto_highlight_plan.json").exists())
        data["source_sha256"] = "0" * 64
        transcript.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "缺少匹配的源片SHA256"):
            self.pipeline.create_auto_highlight_plan(self.state)

    def test_200_distinct_non_overlapping_and_review_disclaimer(self):
        plan = self.pipeline.build_auto_highlight_plan(self.state)
        self.assertEqual(plan["distinct_time_ranges"], 200)
        self.assertEqual(len({s["clip_id"] for s in plan["slots"]}), 200)
        self.assertIn("未人工核审", plan["content_review"])
        by_source = {}
        for item in plan["highlights"]:
            by_source.setdefault(item["source"], []).append((item["start"], item["end"]))
            self.assertGreaterEqual(item["start"], 0)
            self.assertTrue(3 <= item["end"] - item["start"] < 8)
        for ranges in by_source.values():
            for (_, end), (start, _) in zip(sorted(ranges), sorted(ranges)[1:]):
                self.assertLessEqual(end, start)

    def test_100_distinct_reused_only_dynamic_plus_one_freeze(self):
        for index in range(1, 16):
            self.set_words(index, 7 if index <= 10 else 6)
        plan = self.pipeline.build_auto_highlight_plan(self.state)
        self.assertEqual(plan["distinct_time_ranges"], 100)
        uses = {}
        for slot in plan["slots"]:
            uses.setdefault(slot["clip_id"], []).append(slot["style"])
        self.assertEqual(len(uses), 100)
        self.assertTrue(all(len(styles) == 2 and "dynamic" in styles and
                            len(set(styles) & {"pause", "spinner"}) == 1 for styles in uses.values()))

    def test_less_than_100_blocks_without_creating_plan(self):
        for index in range(1, 16):
            self.set_words(index, 6)
        with self.assertRaisesRegex(ValueError, "不足100"):
            self.pipeline.create_auto_highlight_plan(self.state)
        self.assertFalse((Path(self.state["project"]["edit_dir"]) / "auto_highlight_plan.json").exists())

    def test_identity_and_source_hash_block_before_writing(self):
        foreign = copy.deepcopy(self.state)
        foreign["project"]["project_id"] = "foreign"
        with self.assertRaises(ValueError):
            self.pipeline.create_auto_highlight_plan(foreign)
        Path(self.state["sources"][1]["path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "内容变化"):
            self.pipeline.create_auto_highlight_plan(self.state)

    def test_transcript_tampering_and_word_boundaries_block(self):
        transcript = Path(self.state["project"]["edit_dir"]) / "transcripts_verified" / "001.json"
        transcript.write_text(json.dumps({"source_sha256": self.state["sources"][0]["sha256"], "words": [{"word": "bad", "start": 2, "end": 1}]}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "词界不能证明对白完整"):
            self.pipeline.create_auto_highlight_plan(self.state)
        self.assertFalse((Path(self.state["project"]["edit_dir"]) / "auto_highlight_plan.json").exists())

    def test_existing_plan_never_overwritten(self):
        path = Path(self.state["project"]["edit_dir"]) / "auto_highlight_plan.json"
        path.write_bytes(b"existing-plan")
        with self.assertRaisesRegex(ValueError, "禁止自动覆盖"):
            self.pipeline.create_auto_highlight_plan(self.state)
        self.assertEqual(path.read_bytes(), b"existing-plan")

    def test_plan_invalidated_before_worker_submission(self):
        plan = self.pipeline.build_auto_highlight_plan(self.state)
        plan["slots"][0]["clip_id"] = "auto_002"
        with patch.object(self.pipeline, "parallel_items") as workers:
            with self.assertRaisesRegex(ValueError, "映射不一致"):
                self.pipeline.validate_auto_plan(self.state, plan)
            workers.assert_not_called()
        plan = self.pipeline.build_auto_highlight_plan(self.state)
        self.set_words(1, 13)
        with self.assertRaisesRegex(ValueError, "不一致"):
            self.pipeline.validate_auto_plan(self.state, plan)


    def test_plan_written_only_to_own_edit_and_revalidated(self):
        path, plan = self.pipeline.create_auto_highlight_plan(self.state)
        self.assertEqual(path.parent, Path(self.state["project"]["edit_dir"]))
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), plan)
        self.assertEqual(len(self.pipeline.load_ranked_slots(self.state)), 200)
        with self.assertRaisesRegex(ValueError, "禁止自动覆盖"):
            self.pipeline.create_auto_highlight_plan(self.state)
        plan["highlights"][0]["start"] += 0.01
        path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "映射不一致"):
            self.pipeline.load_ranked_slots(self.state)

    def test_bad_clip_rejected_before_any_worker(self):
        items = [{"source": self.state["sources"][0]["path"], "clip_id": "../escape", "start": 0, "end": 4}]
        render = Path(self.state["project"]["edit_dir"]) / "render"
        with patch.object(self.pipeline, "parallel_items") as workers:
            with self.assertRaisesRegex(ValueError, "clip_id"):
                self.pipeline.render_highlight_batch(items, render, state=self.state)
            workers.assert_not_called()
        self.assertFalse(render.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
