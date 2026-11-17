"""The TI2V-5B graph: wiring, defaults, and the node list it depends on."""
import unittest

from opsis.pipeline import ti2v


class GraphTest(unittest.TestCase):
    def setUp(self):
        self.graph = ti2v.build(ti2v.Ti2vConfig(), image="frame.png",
                                prompt="he lifts the disc", seed=7, prefix="p")

    def test_one_transformer_and_one_sampler(self):
        samplers = [n for n in self.graph.values() if n["class_type"] == "KSampler"]
        self.assertEqual(len(samplers), 1)
        loaders = [n for n in self.graph.values()
                   if n["class_type"] in ("UnetLoaderGGUF", "UNETLoader")]
        self.assertEqual(len(loaders), 1)

    def test_the_image_to_video_node_feeds_the_sampler(self):
        node = self.graph["8"]
        self.assertEqual(node["class_type"], "WanImageToVideo")
        self.assertEqual(node["inputs"]["start_image"], ["7", 0])
        self.assertEqual(node["inputs"]["length"], 97)
        sampler = self.graph["9"]["inputs"]
        self.assertEqual(sampler["positive"], ["8", 0])
        self.assertEqual(sampler["negative"], ["8", 1])
        self.assertEqual(sampler["latent_image"], ["8", 2])

    def test_text_encoder_is_loaded_for_wan(self):
        clip = self.graph["3"]
        self.assertEqual(clip["inputs"]["type"], "wan")
        self.assertIn("umt5", clip["inputs"]["clip_name"])

    def test_the_text_encoder_is_a_quantised_gguf_by_default(self):
        """The fp8 safetensors is 6.27 GB resident; the Q4 GGUF is 3.4 GB."""
        clip = self.graph["3"]
        self.assertEqual(clip["class_type"], "CLIPLoaderGGUF")
        self.assertTrue(clip["inputs"]["clip_name"].endswith(".gguf"))

    def test_a_safetensors_encoder_can_be_asked_for(self):
        config = ti2v.Ti2vConfig(
            text_encoder="umt5_xxl_fp8_e4m3fn_scaled.safetensors",
            text_loader="CLIPLoader")
        graph = ti2v.build(config, image="i.png", prompt="p", seed=1, prefix="x")
        self.assertEqual(graph["3"]["class_type"], "CLIPLoader")

    def test_sampler_defaults_are_the_5b_ones(self):
        sampler = self.graph["9"]["inputs"]
        self.assertEqual(sampler["steps"], 20)
        self.assertEqual(sampler["cfg"], 5.0)
        self.assertEqual(sampler["sampler_name"], "uni_pc")
        self.assertEqual(sampler["scheduler"], "simple")
        self.assertEqual(sampler["seed"], 7)

    def test_shift_patch_is_applied_to_the_model(self):
        self.assertEqual(self.graph["2"]["class_type"], "ModelSamplingSD3")
        self.assertEqual(self.graph["2"]["inputs"]["shift"], 8.0)
        self.assertEqual(self.graph["9"]["inputs"]["model"], ["2", 0])

    def test_writer_matches_the_a14b_path(self):
        writer = self.graph["11"]
        self.assertEqual(writer["class_type"], "VHS_VideoCombine")
        self.assertEqual(writer["inputs"]["filename_prefix"], "p")
        self.assertEqual(writer["inputs"]["images"], ["10", 0])
        # Comfy rejects the graph without these, so they are part of the contract
        self.assertIs(writer["inputs"]["pingpong"], False)
        self.assertIs(writer["inputs"]["save_output"], True)

    def test_negative_forbids_extra_limbs(self):
        self.assertIn("disembodied hand", self.graph["6"]["inputs"]["text"])

    def test_required_nodes_name_what_must_be_installed(self):
        nodes = ti2v.required_nodes()
        for expected in ("UnetLoaderGGUF", "CLIPLoaderGGUF", "WanImageToVideo",
                         "VHS_VideoCombine"):
            self.assertIn(expected, nodes)


class FramesTest(unittest.TestCase):
    def test_frames_are_4n_plus_1(self):
        for seconds in (2.0, 3.1, 6.0, 30.0):
            self.assertEqual(ti2v.frames_for(seconds) % 4, 1)

    def test_frames_respect_the_cap(self):
        self.assertLessEqual(ti2v.frames_for(30.0), 97)


if __name__ == "__main__":
    unittest.main()
