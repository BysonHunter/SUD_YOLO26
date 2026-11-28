"""Spatial filtering constrains box centers, including persisted geometry."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from sud_yolo26.detection.postprocess import (
    Detection, KIDNEY_REGIONS_XZ, accepted_detections, inside_region, validated_regions,
)
from sud_yolo26.detection.service import detect_stones


def box(class_id, x0, x1, z0, z1, confidence=.9):
    return Detection(class_id, (x0+x1)/2, 1-(z0+z1)/2, x1-x0, z1-z0, confidence)


class DetectionRegionTests(unittest.TestCase):
    def test_all_four_kidney_classes_accept_full_box_on_boundary(self):
        for cls, side in ((0, 'left'), (3, 'left'), (2, 'right'), (4, 'right')):
            r = KIDNEY_REGIONS_XZ[side]
            d = box(cls, r['x_min'], r['x_max'], r['z_min'], r['z_max'])
            with self.subTest(cls=cls):
                self.assertEqual(accepted_detections([d]), [d])
                fields = d.label().split()
                saved = Detection(int(fields[0]), *map(float, fields[1:]))
                self.assertTrue(inside_region(saved, r))

    def test_each_center_coordinate_outside_is_rejected(self):
        for cls, side in ((0, 'left'), (3, 'left'), (2, 'right'), (4, 'right')):
            r = KIDNEY_REGIONS_XZ[side]
            x, z = (r['x_min']+r['x_max'])/2, (r['z_min']+r['z_max'])/2
            centers = ((r['x_min']-1e-6,z), (r['x_max']+1e-6,z),
                       (x,r['z_min']-1e-6), (x,r['z_max']+1e-6))
            for i, (cx, cz) in enumerate(centers):
                with self.subTest(cls=cls, edge=i):
                    self.assertEqual(accepted_detections([Detection(cls,cx,1-cz,.1,.1,.9)]), [])

    def test_centers_on_each_corner_of_region_are_included(self):
        for cls, side in ((0,'left'), (3,'left'), (2,'right'), (4,'right')):
            r = KIDNEY_REGIONS_XZ[side]
            for x in (r['x_min'],r['x_max']):
                for z in (r['z_min'],r['z_max']):
                    d = Detection(cls,x,1-z,.2,.2,.9)
                    self.assertEqual(accepted_detections([d]), [d])

    def test_yolo_y_is_inverted_to_z(self):
        # Z is 1-y, not the model's top-down coordinate.
        self.assertEqual(accepted_detections([box(2, .25, .35, .83, .84)]), [])
        self.assertEqual(len(accepted_detections([box(2, .25, .35, .3, .4)])), 1)

    def test_kidneys_cannot_use_region_for_the_other_side(self):
        self.assertEqual(accepted_detections([box(0, .25, .35, .4, .5)]), [])
        self.assertEqual(accepted_detections([box(2, .6, .7, .4, .5)]), [])

    def test_stone_centers_must_lie_in_either_region(self):
        for cls in (1, 5):
            for coords, expected in (((.25,.3,.4,.45), 1), ((.6,.65,.4,.45), 1),
                                     ((.46,.5,.4,.45), 0), ((.3,.6,.4,.45), 0),
                                     ((.18,.2,.4,.45), 0), ((.2,.48,.4,.45), 1)):
                with self.subTest(cls=cls, coords=coords):
                    self.assertEqual(len(accepted_detections([box(cls, *coords)])), expected)

    def test_larger_box_with_valid_center_is_kept_despite_outside_edges(self):
        valid = box(0, .6, .7, .4, .5)
        oversized = box(0, .4, .9, .1, .9)
        self.assertEqual(accepted_detections([valid, oversized]), [oversized])

    def test_invalid_detection_geometry_is_not_written(self):
        for d in (Detection(1, .6, .4, -1, .1, .9),
                  Detection(1, float('nan'), .4, .1, .1, .9),
                  Detection(1, .6, .4, .1, .1, float('inf'))):
            self.assertEqual(accepted_detections([d]), [])

    def test_config_bounds_are_validated(self):
        self.assertEqual(validated_regions(), KIDNEY_REGIONS_XZ)
        for invalid in ({}, {'right': {}}, {'right': dict(x_min=0, x_max=2, z_min=0, z_max=1)}):
            with self.assertRaises(ValueError):
                validated_regions(invalid)

    def test_saved_labels_and_prediction_options_use_filter(self):
        # A box may extend beyond the region if its center remains inside.
        # Class 4 has center x=.44535 just outside; rounding would admit it.
        data = np.array([[250,300,350,500,.9,2], [600,300,700,500,.9,0],
                         [260,350,280,370,.8,1], [480,350,500,370,.8,1],
                         [250,300,453.2,500,.99,2],
                         [400.2,300,490.5,500,.99,4]], dtype=np.float32)
        class Data:
            def cpu(self): return self
            def numpy(self): return data
        class Model:
            def predict(self, **kwargs):
                assert 'kidney_regions_xz' not in kwargs
                return [SimpleNamespace(orig_img=np.zeros((1000,1000,3), np.uint8),
                                        boxes=SimpleNamespace(data=Data()))]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cv2.imwrite(str(root/'test_cor_1.png'), np.zeros((1000,1000,3), np.uint8))
            weights = root/'fixture.bin'
            weights.write_bytes(b'test fixture')
            output = detect_stones(root, yolo_weights=weights, model=Model())
            lines = (output/'labels/test_cor_1.txt').read_text().splitlines()
            self.assertEqual([int(line.split()[0]) for line in lines], [1, 0, 2])
            for line in lines:
                fields = line.split()
                d = Detection(int(fields[0]), *map(float, fields[1:]))
                self.assertEqual(accepted_detections([d]), [d])
            meta = json.loads((output/'detection_manifest.json').read_text())
            self.assertEqual(meta['spatial_filter']['kidney_regions_xz'], KIDNEY_REGIONS_XZ)
            self.assertEqual(meta['spatial_filter']['version'], 'box_center_xz_v2')


if __name__ == '__main__':
    unittest.main()
