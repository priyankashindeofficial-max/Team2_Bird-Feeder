"""
Run the trained model on the Pi.

    source ~/Smart_Bird_Feeding_Station/venv/bin/activate
    python scripts/predict.py test_images/photo1.jpg [more images...]
    python scripts/predict.py test_images/          (every image in a folder)

Needs models/bird_model.tflite and models/labels.txt (copied from the laptop).
"""

import sys
from pathlib import Path

import numpy as np
from PIL import Image
from ai_edge_litert.interpreter import Interpreter

ROOT = Path(__file__).resolve().parent.parent
MODEL = ROOT / "models" / "bird_model.tflite"
LABELS = ROOT / "models" / "labels.txt"
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".bmp"}


class BirdClassifier:
    def __init__(self, model_path=MODEL, labels_path=LABELS):
        self.labels = Path(labels_path).read_text().split()
        self.interpreter = Interpreter(model_path=str(model_path))
        self.interpreter.allocate_tensors()
        self.input = self.interpreter.get_input_details()[0]
        self.output = self.interpreter.get_output_details()[0]
        _, self.height, self.width, _ = self.input["shape"]

    def predict(self, image):
        """image: a PIL Image or a path. Returns (label, confidence 0-1)."""
        if not isinstance(image, Image.Image):
            image = Image.open(image)
        image = image.convert("RGB").resize((self.width, self.height))
        data = np.asarray(image, dtype=np.float32)[np.newaxis]  # raw 0-255 pixels
        self.interpreter.set_tensor(self.input["index"], data)
        self.interpreter.invoke()
        probs = self.interpreter.get_tensor(self.output["index"])[0]
        best = int(np.argmax(probs))
        return self.labels[best], float(probs[best])


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)

    paths = []
    for arg in sys.argv[1:]:
        p = Path(arg)
        if p.is_dir():
            paths += sorted(f for f in p.iterdir() if f.suffix.lower() in IMAGE_TYPES)
        else:
            paths.append(p)

    classifier = BirdClassifier()
    for path in paths:
        label, confidence = classifier.predict(path)
        print(f"{path.name}: {label} ({confidence:.0%})")


if __name__ == "__main__":
    main()
