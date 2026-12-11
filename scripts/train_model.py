"""
Train the BIRD / NO_BIRD classifier.  RUN THIS ON THE LAPTOP, not the Pi.

Setup on the laptop (once):
    python -m venv venv
    venv\\Scripts\\activate            (Windows)   or   source venv/bin/activate   (Mac/Linux)
    pip install tensorflow matplotlib

Folder layout (copy the whole Smart_Bird_Feeding_Station folder to the laptop):
    dataset/BIRD/      <- photos with a bird
    dataset/NO_BIRD/   <- photos of the empty feeder
Aim for 200+ photos in each folder, taken from the Pi camera if possible.

Run from the Smart_Bird_Feeding_Station folder:
    python scripts/train_model.py

Output, in models/:
    bird_model.keras   full model (for retraining on the laptop)
    bird_model.tflite  small model to copy to the Pi
    labels.txt         class names, in output order
    training.png       accuracy/loss curves
"""

from pathlib import Path

import matplotlib.pyplot as plt
import tensorflow as tf
from tensorflow import keras
from tensorflow.keras import layers

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "dataset"
MODELS = ROOT / "models"
IMG_SIZE = (160, 160)   # small enough to run quickly on a Pi 3
BATCH = 32
EPOCHS = 10
SEED = 42

MODELS.mkdir(exist_ok=True)

# 1. Load images (80% train / 20% validation). Class order is alphabetical: BIRD, NO_BIRD.
train_ds, val_ds = keras.utils.image_dataset_from_directory(
    DATASET,
    validation_split=0.2,
    subset="both",
    seed=SEED,
    image_size=IMG_SIZE,
    batch_size=BATCH,
)
class_names = train_ds.class_names
print("Classes:", class_names)

train_ds = train_ds.prefetch(tf.data.AUTOTUNE)
val_ds = val_ds.prefetch(tf.data.AUTOTUNE)

# 2. Build the model: pretrained MobileNetV2 + a small classifier on top.
#    Augmentation and scaling are inside the model, so the Pi only has to
#    feed raw 0-255 RGB pixels.
augment = keras.Sequential([
    layers.RandomFlip("horizontal"),
    layers.RandomRotation(0.1),
    layers.RandomZoom(0.1),
    layers.RandomBrightness(0.2),
])

base = keras.applications.MobileNetV2(
    input_shape=IMG_SIZE + (3,), include_top=False, weights="imagenet"
)
base.trainable = False

inputs = keras.Input(shape=IMG_SIZE + (3,))
x = augment(inputs)
x = layers.Rescaling(1 / 127.5, offset=-1)(x)   # MobileNetV2 expects -1..1
x = base(x, training=False)
x = layers.GlobalAveragePooling2D()(x)
x = layers.Dropout(0.2)(x)
outputs = layers.Dense(len(class_names), activation="softmax")(x)
model = keras.Model(inputs, outputs)

model.compile(
    optimizer=keras.optimizers.Adam(1e-3),
    loss="sparse_categorical_crossentropy",
    metrics=["accuracy"],
)

# 3. Train.
history = model.fit(train_ds, validation_data=val_ds, epochs=EPOCHS)

loss, acc = model.evaluate(val_ds)
print(f"\nValidation accuracy: {acc:.1%}")

# 4. Save the full model, labels and training curves.
model.save(MODELS / "bird_model.keras")
(MODELS / "labels.txt").write_text("\n".join(class_names) + "\n")

plt.figure(figsize=(10, 4))
for i, metric in enumerate(["accuracy", "loss"]):
    plt.subplot(1, 2, i + 1)
    plt.plot(history.history[metric], label="train")
    plt.plot(history.history["val_" + metric], label="validation")
    plt.title(metric)
    plt.xlabel("epoch")
    plt.legend()
plt.tight_layout()
plt.savefig(MODELS / "training.png")

# 5. Convert to TFLite for the Pi (weights quantized: ~4x smaller, faster).
export_dir = MODELS / "saved_model"
model.export(str(export_dir))
converter = tf.lite.TFLiteConverter.from_saved_model(str(export_dir))
converter.optimizations = [tf.lite.Optimize.DEFAULT]
tflite_model = converter.convert()
(MODELS / "bird_model.tflite").write_bytes(tflite_model)

print(f"\nSaved {MODELS / 'bird_model.tflite'} ({len(tflite_model) / 1e6:.1f} MB)")
print("Copy bird_model.tflite and labels.txt into models/ on the Pi.")
