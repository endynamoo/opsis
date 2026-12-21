"""Beat cuts must follow the beats, not the narration's pauses.

Found on the real chapter: shot 1 had three beats but its narration contained one
mid-sentence pause, so `plan` produced two segments and the third clip would never
appear in the film. Shot 5 had three beats and no pauses at all - one 31 s segment
standing in for three. The pause is a hint about where a cut looks natural, not the
authority on how many beats a shot has.
"""
import unittest

from opsis.pipeline import segcut


class PickCutTimesTest(unittest.TestCase):
    def test_enough_pauses_are_used_as_they_are(self):
        cues = [(5.0, 5.4), (9.0, 9.4)]
        self.assertEqual(segcut.pick_cut_times(cues, 30.0, 2), [5.2, 9.2])

    def test_too_few_pauses_still_yields_the_cuts_that_are_wanted(self):
        cuts = segcut.pick_cut_times([(6.0, 6.4)], 30.0, 2)
        self.assertEqual(len(cuts), 2)
        self.assertEqual(cuts, sorted(cuts))
        self.assertIn(6.2, cuts)

    def test_no_pauses_at_all_splits_the_line_evenly(self):
        cuts = segcut.pick_cut_times([], 30.0, 2)
        self.assertEqual(len(cuts), 2)
        self.assertAlmostEqual(cuts[0], 11.0, delta=0.5)
        self.assertAlmostEqual(cuts[1], 19.0, delta=0.5)
        self.assertAlmostEqual(cuts[1] - cuts[0], cuts[0] - 3.0, delta=0.5)

    def test_cuts_stay_inside_the_line(self):
        for cut in segcut.pick_cut_times([], 12.0, 3):
            self.assertGreater(cut, 3.0)
            self.assertLess(cut, 9.0)

    def test_more_pauses_than_beats_are_thinned_evenly(self):
        cues = [(4.0 + i, 5.0 + i) for i in range(10)]
        cuts = segcut.pick_cut_times(cues, 40.0, 3)
        self.assertEqual(len(cuts), 3)
        self.assertEqual(cuts, sorted(cuts))

    def test_no_beats_wants_no_cuts(self):
        self.assertEqual(segcut.pick_cut_times([(5.0, 5.4)], 30.0, 0), [])


class PlanTest(unittest.TestCase):
    def _shot(self, i, beats, dur):
        return {"i": i, "beats": beats, "dur": dur}

    def test_one_segment_per_beat_even_without_pauses(self):
        shots = [self._shot(5, ["a", "b", "c"], 31.1)]
        rows = segcut.plan(shots, "frames", "audio", fps=24)
        self.assertEqual([r[1] for r in rows], [0, 1, 2])

    def test_segments_cover_the_whole_line(self):
        shots = [self._shot(5, ["a", "b", "c"], 30.0)]
        rows = segcut.plan(shots, "frames", "audio", fps=24)
        frames = sum(r[3] for r in rows)
        self.assertAlmostEqual(frames / 24, 30.6, delta=0.15)   # dur + pad

    def test_a_beat_keeps_its_keyframe_path(self):
        import tempfile
        from pathlib import Path

        frames = Path(tempfile.mkdtemp())
        for k in range(2):
            (frames / f"shot07_b{k}.png").write_bytes(b"x")
        shots = [self._shot(7, ["a", "b"], 8.0)]
        rows = segcut.plan(shots, str(frames), "audio", fps=24)
        self.assertTrue(rows[0][2].endswith("shot07_b0.png"))
        self.assertTrue(rows[1][2].endswith("shot07_b1.png"))

    def test_a_shot_with_no_beats_but_with_narration_keeps_its_audio(self):
        shots = [self._shot(2, [], 6.0)]
        rows = segcut.plan(shots, "frames", "audio", fps=24)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], 0)

    def test_the_last_beat_gets_its_own_share_not_two(self):
        """30 s, three beats, pauses at 10 s and 20 s: about 10 / 10 / 10.6 s.

        `plan` used to ask for one cut per beat and drop the last, so the extra
        cut landed mid-line and the final beat took 15.6 s.
        """
        from unittest import mock

        pauses = [(9.8, 10.2), (19.8, 20.2)]
        shots = [self._shot(4, ["a", "b", "c"], 30.0)]
        with mock.patch.object(segcut, "sentence_pauses", return_value=pauses):
            rows = segcut.plan(shots, "frames", "audio", fps=24)
        self.assertEqual([r[3] for r in rows], [240, 240, 254])

    def test_a_single_beat_has_no_cut(self):
        shots = [self._shot(3, ["a"], 7.4)]
        rows = segcut.plan(shots, "frames", "audio", fps=24)
        self.assertEqual([r[3] for r in rows], [192])   # (7.4 + 0.6) * 24

    def test_a_missing_wav_means_no_pauses_without_running_ffmpeg(self):
        from unittest import mock

        with mock.patch.object(segcut, "run") as run:
            self.assertEqual(segcut.sentence_pauses("no/such/shot01.wav"), [])
            self.assertEqual(segcut.wav_duration("no/such/shot01.wav", {}), 0.0)
        run.assert_not_called()

    def test_a_tiny_segment_is_still_emitted_rather_than_dropped(self):
        """A beat whose share is under two frames must not silently disappear."""
        shots = [{"i": 9, "beats": ["a", "b", "c", "d"], "dur": 0.5}]
        rows = segcut.plan(shots, "frames", "audio", fps=24)
        self.assertEqual(len(rows), 4)


if __name__ == "__main__":
    unittest.main()
