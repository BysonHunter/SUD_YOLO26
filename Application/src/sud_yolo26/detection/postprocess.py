"""Explicit compatibility rules, independent of Ultralytics and Qt."""
from dataclasses import dataclass
from math import isfinite

CLASS_NAMES = ('left_kidney', 'stone', 'right_kidney', 'left_kidney_pieloectasy',
               'right_kidney_pieloectasy', 'staghorn_stones')

# Coronal image coordinates: X rightwards, Z upwards (Z = 1 - YOLO y).
KIDNEY_REGIONS_XZ = {
    'right': dict(x_min=0.2109375, x_max=0.44531255, z_min=0.304348, z_max=0.8105265),
    'left': dict(x_min=0.5505955, x_max=0.7738095, z_min=0.3012425, z_max=0.80817),
}


def validated_regions(regions=None):
    regions = KIDNEY_REGIONS_XZ if regions is None else regions
    result = {}
    for side in ('right', 'left'):
        try:
            region = {key: float(regions[side][key])
                      for key in ('x_min', 'x_max', 'z_min', 'z_max')}
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f'Invalid kidney_regions_xz: {side}') from exc
        if (not all(isfinite(value) for value in region.values())
                or not 0 <= region['x_min'] < region['x_max'] <= 1
                or not 0 <= region['z_min'] < region['z_max'] <= 1):
            raise ValueError(f'Invalid kidney_regions_xz bounds: {side}')
        result[side] = region
    return result


@dataclass(frozen=True)
class Detection:
    class_id: int
    x: float
    y: float
    width: float
    height: float
    confidence: float

    def label(self):
        # Preserve accepted boundary positions when encoding normalized geometry.
        return f'{self.class_id} {self.x:.12f} {self.y:.12f} {self.width:.12f} {self.height:.12f} {self.confidence:.7f}'


def inside_region(detection, region):
    """Inclusive containment of the box center in normalized X-Z coordinates."""
    d = detection
    if (not all(isfinite(v) for v in (d.x, d.y, d.width, d.height, d.confidence))
            or d.width <= 0 or d.height <= 0):
        return False
    x, z = d.x, 1 - d.y
    eps = 1e-12
    return (region['x_min'] - eps <= x <= region['x_max'] + eps
            and region['z_min'] - eps <= z <= region['z_max'] + eps)


def accepted_detections(detections, stone_confidence=0.6, kidney_regions=None):
    regions = validated_regions(kidney_regions)
    stones, kidneys = [], {}
    for d in sorted(detections, key=lambda value: value.confidence):
        sides = {0: ('left',), 3: ('left',), 2: ('right',), 4: ('right',),
                 1: ('right', 'left'), 5: ('right', 'left')}.get(d.class_id, ())
        if not any(inside_region(d, regions[side]) for side in sides):
            continue
        if d.class_id in (1, 5):
            threshold=(stone_confidence.get(d.class_id,stone_confidence.get(str(d.class_id),0.6))
                       if isinstance(stone_confidence,dict) else stone_confidence)
            if d.confidence >= float(threshold):
                stones.append(d)
            continue
        previous = kidneys.get(d.class_id)
        if previous is None or d.width*d.height > previous.width*previous.height:
            kidneys[d.class_id] = d
    return stones + [kidneys[k] for k in (0, 2, 3, 4) if k in kidneys]
