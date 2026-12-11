# Bird detection model

## Current model

| Property | Value |
|---|---|
| File | `models/team2_birdfeeder.eim` |
| Source | Edge Impulse project *Team2_Bird Feeder*, deployment version 2 |
| Format | Edge Impulse Linux executable (`.eim`) for **aarch64** (64-bit Pi OS) |
| Type | Image classification |
| Input | 96×96 pixel RGB image |
| Labels | 108: `Bird` + 107 × `no_bird_XXX` (see below) |
| Speed on Pi 3 | about 60 ms per frame (with under-voltage throttling) |

The dashboard runs it with the `edge_impulse_linux` Python package:

```python
from edge_impulse_linux.image import ImageImpulseRunner

runner = ImageImpulseRunner("models/team2_birdfeeder.eim")
runner.init()
features, _ = runner.get_features_from_image_auto_studio_settings(rgb_image)
result = runner.classify(features)
bird_score = result["result"]["classification"]["Bird"]
```

`rgb_image` must be in **RGB** order. Picamera2 and OpenCV give **BGR**, so the
dashboard converts with `cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)` first.

## Known problem: one label per no-bird image

When the data was uploaded to Edge Impulse, each no-bird image got its own
label taken from its file name (`no_bird_001.jpg` → label `no_bird_001`). The
model therefore learned 107 separate "no bird" classes instead of one.

What the dashboard does about it: it uses only the `Bird` score and calculates
**no bird = 1 − bird score**. The other labels are ignored.

### How to fix it in Edge Impulse

1. Open the project → **Data acquisition**.
2. Filter for samples whose label starts with `no_bird`, select all of them.
3. **Edit labels** → set the label to `no_bird`.
4. **Impulse design** → **Image** → *Save parameters* → *Generate features*.
5. **Transfer learning** → *Start training*. Check the confusion matrix has
   exactly two classes: `Bird` and `no_bird`.
6. **Deployment** → *Linux (AARCH64)* → *Build*.

## Updating the model on the Pi

```bash
# copy the new file onto the Pi (from the laptop), then on the Pi:
cp ~/team2_bird-feeder-linux-aarch64-*.eim ~/Smart_Bird_Feeding_Station/models/team2_birdfeeder.eim
chmod +x ~/Smart_Bird_Feeding_Station/models/team2_birdfeeder.eim
```

Restart the dashboard. The model name and version appear in the page header.
If the new model calls its bird class something other than `Bird`, change the
`scores.get("Bird", 0.0)` line in `dashboard/app.py`.

## Alternative: our own TFLite model

`scripts/train_model.py` trains a MobileNetV2 bird/no-bird classifier with
TensorFlow on a laptop, using photos in `dataset/BIRD` and `dataset/NO_BIRD`.
`scripts/predict.py` runs the resulting `models/bird_model.tflite` on the Pi.
The dashboard does not use this model.
