"""
TensorFlow / Keras Bidirectional LSTM Classifier for OfficeMate 2.0
CSE472 Deep Learning for NLP - Project 20
Implements a multi-head Bi-LSTM neural network using TensorFlow/Keras for
joint Department (HR/IT/ADMIN) and Intent classification.
"""

import os

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

import json
import numpy as np
import tensorflow as tf
from tensorflow import keras
from tensorflow.keras import layers
from typing import Dict, Any, List

from nlp.bilstm_model import Vocabulary

MODEL_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "models")
KERAS_WEIGHTS_FILE = os.path.join(MODEL_DIR, "bilstm_keras.keras")
KERAS_META_FILE = os.path.join(MODEL_DIR, "bilstm_keras_meta.json")


def build_keras_bilstm(
    vocab_size: int,
    max_len: int = 32,
    embedding_dim: int = 64,
    hidden_dim: int = 64,
    num_depts: int = 3,
    num_intents: int = 8,
    dropout: float = 0.3,
) -> keras.Model:
    """Build a multi-head Bidirectional LSTM model with TensorFlow/Keras."""
    inputs = keras.Input(shape=(max_len,), dtype="int32", name="token_ids")
    x = layers.Embedding(input_dim=vocab_size, output_dim=embedding_dim, name="token_embedding")(inputs)
    x = layers.Dropout(dropout)(x)
    x = layers.Bidirectional(layers.LSTM(hidden_dim, return_sequences=True))(x)
    x = layers.Bidirectional(layers.LSTM(hidden_dim, return_sequences=True))(x)
    x = layers.GlobalMaxPooling1D()(x)
    x = layers.Dense(64, activation="relu")(x)
    x = layers.BatchNormalization()(x)
    x = layers.Dropout(dropout)(x)

    dept_output = layers.Dense(num_depts, activation="softmax", name="dept_output")(x)
    intent_output = layers.Dense(num_intents, activation="softmax", name="intent_output")(x)

    return keras.Model(inputs=inputs, outputs=[dept_output, intent_output], name="officemate_keras_bilstm")


class KerasBiLSTMPipeline:
    """Training, persistence, and inference wrapper for the TensorFlow/Keras Bi-LSTM."""

    def __init__(self):
        self.vocab = Vocabulary()
        self.dept_map = {"HR": 0, "IT": 1, "ADMIN": 2}
        self.inv_dept_map = {0: "HR", 1: "IT", 2: "ADMIN"}
        self.intent_map: Dict[str, int] = {}
        self.inv_intent_map: Dict[int, str] = {}
        self.model: keras.Model | None = None
        self.max_len = 32

    def _encode_split(self, data: List[Dict[str, Any]]):
        x = np.array([self.vocab.encode(d["text"], self.max_len) for d in data], dtype=np.int32)
        y_dept = np.array([self.dept_map[d["dept"]] for d in data], dtype=np.int32)
        y_intent = np.array([self.intent_map[d["intent"]] for d in data], dtype=np.int32)
        return x, y_dept, y_intent

    def train_model(self, train_data, val_data, epochs: int = 25, batch_size: int = 16, lr: float = 0.003):
        keras.utils.set_random_seed(42)

        intents = sorted({d["intent"] for d in train_data})
        self.intent_map = {intent: i for i, intent in enumerate(intents)}
        self.inv_intent_map = {i: intent for i, intent in enumerate(intents)}

        self.vocab = Vocabulary()
        self.vocab.build_vocab([d["text"] for d in train_data])

        x_train, y_train_dept, y_train_intent = self._encode_split(train_data)
        x_val, y_val_dept, y_val_intent = self._encode_split(val_data)

        self.model = build_keras_bilstm(
            vocab_size=len(self.vocab.word2idx),
            max_len=self.max_len,
            embedding_dim=64,
            hidden_dim=64,
            num_depts=len(self.dept_map),
            num_intents=len(self.intent_map),
            dropout=0.3,
        )

        self.model.compile(
            optimizer=keras.optimizers.AdamW(learning_rate=lr, weight_decay=1e-4),
            loss={
                "dept_output": "sparse_categorical_crossentropy",
                "intent_output": "sparse_categorical_crossentropy",
            },
            loss_weights={"dept_output": 1.0, "intent_output": 0.5},
            metrics={"dept_output": ["accuracy"]},
        )

        os.makedirs(MODEL_DIR, exist_ok=True)
        checkpoint_cb = keras.callbacks.ModelCheckpoint(
            filepath=KERAS_WEIGHTS_FILE,
            monitor="val_loss",
            save_best_only=True,
            verbose=0,
        )

        fit_hist = self.model.fit(
            x_train,
            {"dept_output": y_train_dept, "intent_output": y_train_intent},
            validation_data=(x_val, {"dept_output": y_val_dept, "intent_output": y_val_intent}),
            epochs=epochs,
            batch_size=batch_size,
            callbacks=[checkpoint_cb],
            verbose=0,
        )

        # Reload best checkpoint and persist metadata
        if os.path.exists(KERAS_WEIGHTS_FILE):
            self.model = keras.models.load_model(KERAS_WEIGHTS_FILE)
        self._save_meta()

        return {
            "train_loss": [round(float(v), 4) for v in fit_hist.history.get("loss", [])],
            "val_loss": [round(float(v), 4) for v in fit_hist.history.get("val_loss", [])],
            "val_acc": [round(float(v), 4) for v in fit_hist.history.get("val_dept_output_accuracy", [])],
        }

    def predict(self, text: str) -> Dict[str, Any]:
        if self.model is None:
            self.load()

        encoded = np.array([self.vocab.encode(text, self.max_len)], dtype=np.int32)
        d_probs_batch, i_probs_batch = self.model(encoded, training=False)
        d_probs = d_probs_batch.numpy()[0]
        i_probs = i_probs_batch.numpy()[0]

        dept_idx = int(np.argmax(d_probs))
        dept = self.inv_dept_map[dept_idx]
        dept_conf = float(d_probs[dept_idx])

        intent_idx = int(np.argmax(i_probs))
        intent = self.inv_intent_map.get(intent_idx, "general_inquiry")
        intent_conf = float(i_probs[intent_idx])

        dept_prob_dict = {self.inv_dept_map[i]: float(prob) for i, prob in enumerate(d_probs)}

        return {
            "department": dept,
            "department_confidence": dept_conf,
            "department_probabilities": dept_prob_dict,
            "intent": intent,
            "intent_confidence": intent_conf,
            "model": "Bidirectional LSTM (TensorFlow/Keras)",
        }

    def _save_meta(self):
        os.makedirs(MODEL_DIR, exist_ok=True)
        meta = {
            "vocab": self.vocab.to_dict(),
            "dept_map": self.dept_map,
            "inv_dept_map": {str(k): v for k, v in self.inv_dept_map.items()},
            "intent_map": self.intent_map,
            "inv_intent_map": {str(k): v for k, v in self.inv_intent_map.items()},
            "max_len": self.max_len,
        }
        with open(KERAS_META_FILE, "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2)

    def save(self):
        os.makedirs(MODEL_DIR, exist_ok=True)
        if self.model is not None:
            self.model.save(KERAS_WEIGHTS_FILE)
        self._save_meta()

    def load(self):
        if not (os.path.exists(KERAS_WEIGHTS_FILE) and os.path.exists(KERAS_META_FILE)):
            from nlp.dataset import get_train_val_test_splits

            train, val, _ = get_train_val_test_splits()
            self.train_model(train, val, epochs=20)
            return

        with open(KERAS_META_FILE, "r", encoding="utf-8") as f:
            meta = json.load(f)

        self.vocab = Vocabulary.from_dict(meta["vocab"])
        self.dept_map = meta["dept_map"]
        self.inv_dept_map = {int(k): v for k, v in meta["inv_dept_map"].items()}
        self.intent_map = meta["intent_map"]
        self.inv_intent_map = {int(k): v for k, v in meta["inv_intent_map"].items()}
        self.max_len = meta["max_len"]
        self.model = keras.models.load_model(KERAS_WEIGHTS_FILE)


if __name__ == "__main__":
    from nlp.dataset import get_train_val_test_splits

    train, val, test = get_train_val_test_splits()
    pipe = KerasBiLSTMPipeline()
    hist = pipe.train_model(train, val, epochs=20)
    print("TensorFlow/Keras Bi-LSTM Trained Successfully! Final Val Acc:", hist["val_acc"][-1])
    test_q = "Need to submit doctor certificate for 3 days sick leave."
    out = pipe.predict(test_q)
    print(f"Sample prediction: '{test_q}' -> Dept: {out['department']} ({out['department_confidence']:.2%}) | Intent: {out['intent']}")
